from __future__ import annotations

import argparse
import fcntl
import json
import mimetypes
import os
import re
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response  # noqa: E402

from .control import handle_control_command
from .features import FeatureStore
from .queue import BridgeQueue
from .util import chunk_text, normalize_link_task, resolve_inside, safe_filename

API_BASE = "https://discord.com/api/v10"
CREDENTIAL_NAME = "custom.discord-bot"
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any) -> None:
        raise RuntimeError("redirect refused, verify the endpoint")


class DiscordRest:
    """Discord REST client whose bot token stays in Muse's Secure Vault.

    The stored credential value is the full Authorization header value
    ("Bot <token>"). Only a surrogate reaches this process; Muse swaps in
    the real value on approved requests to discord.com.
    """

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirect())

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        raw_body: bytes | None = None,
        content_type: str | None = None,
    ) -> Any:
        body = raw_body
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            content_type = "application/json"
        request = urllib.request.Request(
            f"{API_BASE}{path}", data=body, method=method
        )
        request.add_header("User-Agent", "DiscordMuseBridge/1.0")
        if content_type:
            request.add_header("Content-Type", content_type)
        add_surrogate_to_request(
            request, CREDENTIAL_NAME, allowed_hosts=["discord.com"]
        )
        with self._opener.open(request, timeout=30) as response:
            if response.status == 204:
                return None
            return read_json_response(response)

    def me(self) -> dict[str, Any]:
        return self.request("GET", "/users/@me")

    def create_dm(self, user_id: str) -> dict[str, Any]:
        return self.request(
            "POST", "/users/@me/channels", {"recipient_id": str(user_id)}
        )

    def guild_channels(self, guild_id: str) -> list[dict[str, Any]]:
        result = self.request("GET", f"/guilds/{guild_id}/channels")
        return list(result or [])

    def typing(self, channel_id: str) -> None:
        self.request("POST", f"/channels/{channel_id}/typing")

    def messages(
        self, channel_id: str, *, after: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        query = f"?limit={limit}"
        if after:
            query += f"&after={after}"
        result = self.request("GET", f"/channels/{channel_id}/messages{query}")
        return list(result or [])

    def send_text(self, channel_id: str, content: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/channels/{channel_id}/messages",
            {"content": content, "allowed_mentions": {"parse": []}},
        )

    def send_file(
        self, channel_id: str, path: Path, content: str = ""
    ) -> dict[str, Any]:
        boundary = f"----discord-muse-{uuid.uuid4().hex}"
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        payload_json = json.dumps(
            {"content": content, "allowed_mentions": {"parse": []}}
        )
        body = b"".join(
            [
                f"--{boundary}\r\n".encode(),
                b'Content-Disposition: form-data; name="payload_json"\r\n',
                b"Content-Type: application/json\r\n\r\n",
                payload_json.encode(),
                b"\r\n",
                f"--{boundary}\r\n".encode(),
                (
                    'Content-Disposition: form-data; name="files[0]"; '
                    f'filename="{path.name}"\r\n'
                ).encode(),
                f"Content-Type: {mime}\r\n\r\n".encode(),
                path.read_bytes(),
                b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
        )
        return self.request(
            "POST",
            f"/channels/{channel_id}/messages",
            raw_body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )


def _download_attachment(url: str, destination: Path) -> bool:
    request = urllib.request.Request(
        url, headers={"User-Agent": "DiscordMuseBridge/1.0"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return True


class RestPoller:
    def __init__(
        self,
        *,
        data_dir: Path,
        allowed_user_id: str,
        guild_id: str | None = None,
        bot_id: str | None = None,
        agent_name: str = "Onti Mus",
        mention_only_channels: bool = True,
        rest: DiscordRest | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.allowed_user_id = str(allowed_user_id)
        self.guild_id = str(guild_id) if guild_id else None
        self.bot_id = str(bot_id) if bot_id else None
        self.agent_name = agent_name
        self.mention_only_channels = mention_only_channels
        self.queue = BridgeQueue(data_dir / "bridge.sqlite3")
        self.rest = rest or DiscordRest()

    def dm_channel_id(self) -> str:
        channel_id = self.queue.get_meta("dm_channel_id")
        if channel_id:
            return channel_id
        channel = self.rest.create_dm(self.allowed_user_id)
        channel_id = str(channel["id"])
        self.queue.set_meta("dm_channel_id", channel_id)
        return channel_id

    def channel_ids(self) -> list[str]:
        """DM plus every text channel in the configured private guild."""
        channels = [self.dm_channel_id()]
        if self.guild_id:
            try:
                for channel in self.rest.guild_channels(self.guild_id):
                    # 0=text, 5=announcement. Voice/category/forum excluded.
                    if channel.get("type") in (0, 5):
                        channel_id = str(channel["id"])
                        if channel_id not in channels:
                            channels.append(channel_id)
            except Exception:
                # Keep DM working if guild listing temporarily fails.
                pass
        return channels

    def _is_addressed(self, message: dict[str, Any], content: str) -> bool:
        """True only when this agent is tagged by Discord mention or @name."""
        if self.bot_id and re.search(rf"<@!?{re.escape(self.bot_id)}>", content):
            return True
        # Do not trust the mentions array alone: Discord adds the replied-to
        # author there, which would wake this agent for a message explicitly
        # tagging only the other agent.
        names = {self.agent_name, self.agent_name.split()[0]}
        return any(
            re.search(rf"@{re.escape(name)}\b", content, re.IGNORECASE)
            for name in names
            if name
        )

    def _strip_address(self, content: str) -> str:
        if self.bot_id:
            content = re.sub(rf"<@!?{re.escape(self.bot_id)}>\s*", "", content)
        for name in sorted(
            {self.agent_name, self.agent_name.split()[0]}, key=len, reverse=True
        ):
            content = re.sub(
                rf"@{re.escape(name)}\b\s*", "", content, flags=re.IGNORECASE
            )
        return content.strip()

    def _process_message(self, channel_id: str, message: dict[str, Any]) -> int:
        message_id = str(message["id"])
        author = message.get("author") or {}
        if author.get("bot") or str(author.get("id")) != self.allowed_user_id:
            return 0
        content = str(message.get("content") or "")
        is_dm = channel_id == self.queue.get_meta("dm_channel_id")
        if self.mention_only_channels and not is_dm:
            # Two agents share the channel: untagged chat must not wake
            # either agent or consume Muse tokens. DM stays normal chat.
            if not self._is_addressed(message, content):
                return 0
            content = self._strip_address(content)
            if not content and not message.get("attachments"):
                content = "halo"
        attachments = []
        for attachment in message.get("attachments") or []:
            item = {
                "id": str(attachment.get("id", "")),
                "filename": safe_filename(
                    str(attachment.get("filename") or "attachment")
                ),
                "url": str(attachment.get("url") or ""),
                "size": attachment.get("size"),
                "content_type": attachment.get("content_type"),
            }
            if item["url"]:
                local = (
                    self.data_dir / "inbox_files" / message_id / item["filename"]
                )
                try:
                    if _download_attachment(item["url"], local):
                        item["local_path"] = str(local)
                except Exception:
                    pass
            attachments.append(item)

        control_reply = handle_control_command(self.queue, content, str(channel_id))
        task_text, link_error = normalize_link_task(content)
        if not control_reply and not link_error:
            settings = FeatureStore(self.queue).get_settings(str(channel_id))
            if settings:
                rendered = "; ".join(f"{k}={v}" for k, v in settings.items())
                task_text += f"\n\n[Setting channel ini, ikuti: {rendered}]"
        if not control_reply and not link_error and self.queue.merge_pending(
            author_id=self.allowed_user_id,
            channel_id=channel_id,
            content=task_text,
            attachments=attachments,
        ):
            try:
                self.rest.typing(channel_id)
            except Exception:
                pass
            return 1
        if not self.queue.enqueue(
            discord_message_id=message_id,
            author_id=self.allowed_user_id,
            channel_id=channel_id,
            content=task_text,
            attachments=attachments,
            reply_channel_id=channel_id,
        ):
            return 0
        reply = control_reply or link_error
        if reply:
            self.queue.complete(message_id, reply)
        else:
            # Normal chat needs no command prefix. Show typing while the
            # Muse worker picks it up from the queue.
            try:
                self.rest.typing(channel_id)
            except Exception:
                pass
        return 1

    def poll_once(self) -> dict[str, int]:
        seen = 0
        enqueued = 0
        for channel_id in self.channel_ids():
            cursor_key = f"channel_last_seen_{channel_id}"
            # Migrate the original DM cursor.
            if channel_id == self.queue.get_meta("dm_channel_id"):
                legacy = self.queue.get_meta("dm_last_seen_id")
                if legacy and not self.queue.get_meta(cursor_key):
                    self.queue.set_meta(cursor_key, legacy)
            last_seen = self.queue.get_meta(cursor_key)
            try:
                messages = self.rest.messages(
                    channel_id, after=last_seen, limit=50
                )
            except Exception:
                continue
            messages.sort(key=lambda item: int(item["id"]))
            seen += len(messages)
            if last_seen is None:
                # First sight of a channel: do not replay old history.
                if messages:
                    self.queue.set_meta(cursor_key, str(messages[-1]["id"]))
                else:
                    self.queue.set_meta(cursor_key, "0")
                continue
            for message in messages:
                self.queue.set_meta(cursor_key, str(message["id"]))
                if channel_id == self.queue.get_meta("dm_channel_id"):
                    self.queue.set_meta("dm_last_seen_id", str(message["id"]))
                enqueued += self._process_message(channel_id, message)
        return {"seen": seen, "enqueued": enqueued, "sent": self.send_outbox()}

    def send_due_reminders(self) -> int:
        store = FeatureStore(self.queue)
        sent = 0
        for reminder in store.due_reminders():
            try:
                self.rest.send_text(
                    reminder["channel_id"], f"⏰ Pengingat: {reminder['text']}")
                with store._connect() as conn:
                    conn.execute(
                        "UPDATE reminders SET status='sent' WHERE id=?",
                        (reminder["id"],))
                sent += 1
            except Exception:
                break
        return sent

    def send_outbox(self) -> int:
        sent = self.send_due_reminders()
        for message in self.queue.claim_outbox():
            channel_id = message.reply_channel_id or message.channel_id
            try:
                chunks = chunk_text(message.reply_text or "")
                files = []
                for name in message.reply_files or []:
                    files.append(
                        resolve_inside(self.data_dir / "outbox_files", name)
                    )
                if files:
                    first_text = chunks[0] if chunks else ""
                    self.rest.send_file(channel_id, files[0], first_text)
                    chunks = chunks[1:]
                    for extra in files[1:]:
                        self.rest.send_file(channel_id, extra)
                for chunk in chunks:
                    self.rest.send_text(channel_id, chunk)
                self.queue.mark_sent(message.discord_message_id)
                sent += 1
            except Exception as exc:  # keep polling other replies
                self.queue.mark_send_failed(
                    message.discord_message_id, f"{type(exc).__name__}: {exc}"
                )
        return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Poll Discord DM and private guild channels via REST")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument(
        "--allowed-user-id",
        default=os.environ.get("DISCORD_ALLOWED_USER_ID", ""),
    )
    parser.add_argument(
        "--guild-id", default=os.environ.get("DISCORD_GUILD_ID", "")
    )
    parser.add_argument(
        "--bot-id", default=os.environ.get("DISCORD_BOT_ID", "")
    )
    parser.add_argument(
        "--agent-name", default=os.environ.get("DISCORD_AGENT_NAME", "Onti Mus")
    )
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--me", action="store_true", help="verify bot identity")
    args = parser.parse_args(argv)
    if not args.allowed_user_id:
        parser.error("--allowed-user-id is required")
    poller = RestPoller(
        data_dir=args.data_dir,
        allowed_user_id=args.allowed_user_id,
        guild_id=args.guild_id or None,
        bot_id=args.bot_id or None,
        agent_name=args.agent_name,
    )
    if args.me:
        print(json.dumps(poller.rest.me()))
        return 0
    lock_handle = None
    if not args.once:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        lock_handle = open(args.data_dir / "rest-poll.lock", "w")
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"already_running": True}), flush=True)
            return 0
    last_log = 0.0
    while True:
        result = poller.poll_once()
        now = time.monotonic()
        # Log activity immediately, otherwise one heartbeat per minute so
        # the watchdog can tell the poller is alive without flooding disk.
        if args.once or any(result.values()) or now - last_log >= 60:
            print(json.dumps(result), flush=True)
            last_log = now
        if args.once:
            return 0
        time.sleep(max(1.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
