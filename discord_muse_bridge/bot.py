from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from pathlib import Path

import discord
from discord.ext import tasks

from .control import handle_control_command
from .group import build_group_read_task, format_group_transcript, parse_group_command
from .queue import BridgeQueue
from .util import (
    chunk_text,
    extract_links,
    is_allowed_dm,
    is_snowflake,
    normalize_link_task,
    resolve_inside,
    safe_filename,
)

log = logging.getLogger("discord_muse_bridge")


class Config:
    def __init__(self) -> None:
        self.token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
        self.allowed_user_id = os.environ.get("DISCORD_ALLOWED_USER_ID", "").strip()
        self.data_dir = Path(os.environ.get("BRIDGE_DATA_DIR", "data")).resolve()
        self.max_attachment_mb = float(os.environ.get("MAX_ATTACHMENT_MB", "20"))
        self.ack_mode = os.environ.get("ACK_MODE", "reaction").strip().lower()
        self.max_messages_per_minute = int(
            os.environ.get("MAX_MESSAGES_PER_MINUTE", "20")
        )
        # Optional private two-agent group channel. Empty channel ID keeps
        # the bridge DM-only. Each Muse runs its own bridge instance with its
        # own bot token; peer_bot_id is the other agent's bot.
        self.agent_name = os.environ.get("DISCORD_AGENT_NAME", "Onti").strip() or "Onti"
        self.peer_agent_name = (
            os.environ.get("DISCORD_PEER_AGENT_NAME", "Agen lain").strip()
            or "Agen lain"
        )
        self.group_channel_id = os.environ.get(
            "DISCORD_GROUP_CHANNEL_ID", ""
        ).strip()
        self.peer_bot_id = os.environ.get("DISCORD_PEER_BOT_ID", "").strip()
        if not self.token:
            raise SystemExit("DISCORD_BOT_TOKEN is required")
        if not is_snowflake(self.allowed_user_id):
            raise SystemExit(
                "DISCORD_ALLOWED_USER_ID must be your numeric Discord user ID"
            )
        if self.ack_mode not in {"reaction", "message", "none"}:
            raise SystemExit("ACK_MODE must be reaction, message, or none")
        if bool(self.group_channel_id) != bool(self.peer_bot_id):
            raise SystemExit(
                "DISCORD_GROUP_CHANNEL_ID and DISCORD_PEER_BOT_ID must be set together"
            )
        if self.group_channel_id and not (
            is_snowflake(self.group_channel_id) and is_snowflake(self.peer_bot_id)
        ):
            raise SystemExit(
                "DISCORD_GROUP_CHANNEL_ID and DISCORD_PEER_BOT_ID must be numeric IDs"
            )

    @property
    def group_enabled(self) -> bool:
        return bool(self.group_channel_id and self.peer_bot_id)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "bridge.sqlite3"

    @property
    def inbox_files_dir(self) -> Path:
        return self.data_dir / "inbox_files"

    @property
    def outbox_files_dir(self) -> Path:
        return self.data_dir / "outbox_files"


class BridgeBot(discord.Client):
    def __init__(self, config: Config):
        intents = discord.Intents.none()
        intents.direct_messages = True
        if config.group_enabled:
            intents.guilds = True
            intents.guild_messages = True
            # Reading peer-agent history in a server channel needs the
            # privileged Message Content intent enabled in the Developer
            # Portal. It is only used after the owner commands a read.
            intents.message_content = True
        # DM content is delivered to the bot without the privileged
        # Message Content intent. If Discord ever returns empty DM content
        # for your app, enable that intent in the Developer Portal and set
        # DISCORD_MESSAGE_CONTENT_INTENT=1.
        if os.environ.get("DISCORD_MESSAGE_CONTENT_INTENT") == "1":
            intents.message_content = True
        super().__init__(intents=intents)
        self.config = config
        self.queue = BridgeQueue(config.db_path)
        self._recent: deque[float] = deque()

    async def setup_hook(self) -> None:
        self.config.inbox_files_dir.mkdir(parents=True, exist_ok=True)
        self.config.outbox_files_dir.mkdir(parents=True, exist_ok=True)
        self.send_outbox.start()

    async def on_ready(self) -> None:
        log.info("Bridge online as %s; DM allowlist is one user", self.user)

    def _rate_limited(self) -> bool:
        now = time.monotonic()
        while self._recent and now - self._recent[0] > 60:
            self._recent.popleft()
        if len(self._recent) >= self.config.max_messages_per_minute:
            return True
        self._recent.append(now)
        return False

    async def _ack(self, message: discord.Message) -> None:
        if self.queue.is_paused():
            await message.channel.send(
                "Bridge lagi pause, pesan lo masuk antrean. Kirim `!resume` buat lanjut."
            )
        elif self.config.ack_mode == "reaction":
            try:
                await message.add_reaction("👀")
            except discord.HTTPException:
                pass
        elif self.config.ack_mode == "message":
            await message.channel.send("Diterima. Gue kerjain dulu ya, Bro.")

    async def _handle_group_message(self, message: discord.Message) -> None:
        """Private two-agent channel: owner-commanded reads only.

        Peer-agent messages are never ingested or answered in realtime. They
        are fetched from channel history only when the human owner explicitly
        commands this agent with !baca/!sync.
        """
        if not self.config.group_enabled:
            return
        if str(message.channel.id) != self.config.group_channel_id:
            return
        if message.author.bot or str(message.author.id) != self.config.allowed_user_id:
            return
        if self.user is None:
            return
        command = parse_group_command(
            message.content or "",
            self_bot_id=str(self.user.id),
            agent_name=self.config.agent_name,
            mentioned_ids=[str(user.id) for user in message.mentions],
        )
        if command is None:
            return
        if self._rate_limited():
            await message.channel.send(
                "Terlalu banyak perintah dalam semenit. Tunggu sebentar ya, Bro."
            )
            return

        if command.action == "status":
            counts = self.queue.counts()
            cursor = self.queue.get_meta(
                f"group_cursor:{self.config.group_channel_id}"
            )
            await message.channel.send(
                f"**Group {self.config.agent_name} + {self.config.peer_agent_name}**\n"
                f"Mode baca: hanya saat Bro perintah (`!baca @{self.config.agent_name}`), "
                "tidak realtime.\n"
                f"Pending: {counts['pending']} · Dikerjakan: {counts['claimed']} · "
                f"Cursor baca terakhir: `{cursor or 'belum ada'}`"
            )
            return

        if command.action == "task":
            task_content, link_error = normalize_link_task(command.instruction)
            if link_error is not None:
                await message.channel.send(link_error)
                return
            links = extract_links(task_content)
            if any(link["has_embedded_credentials"] for link in links):
                await message.channel.send(
                    "Link itu mengandung username/password di URL, jadi tidak gue masukkan antrean."
                )
                return
            inserted = self.queue.enqueue(
                discord_message_id=str(message.id),
                author_id=str(message.author.id),
                channel_id=str(message.channel.id),
                reply_channel_id=str(message.channel.id),
                content=task_content,
                links=links,
            )
            if inserted:
                await self._ack(message)
            return

        # Owner-commanded group read.
        cursor_key = f"group_cursor:{self.config.group_channel_id}"
        cursor = None if command.ignore_cursor else self.queue.get_meta(cursor_key)
        try:
            if cursor:
                history = [
                    item
                    async for item in message.channel.history(
                        limit=command.limit,
                        after=discord.Object(id=int(cursor)),
                        before=message,
                        oldest_first=True,
                    )
                ]
            else:
                history = [
                    item
                    async for item in message.channel.history(
                        limit=command.limit,
                        before=message,
                    )
                ]
                history.reverse()
        except discord.HTTPException:
            log.exception("Failed to fetch group history")
            await message.channel.send(
                "Gue belum bisa membaca history group ini. Cek permission View Channel, "
                "Read Message History, dan Message Content Intent bot ini ya, Bro."
            )
            return

        records = [
            {
                "id": str(item.id),
                "author_id": str(item.author.id),
                "content": item.content or "",
                "attachments": [
                    {"filename": attachment.filename, "url": attachment.url}
                    for attachment in item.attachments
                ],
            }
            for item in history
        ]
        transcript = format_group_transcript(
            records,
            owner_id=self.config.allowed_user_id,
            self_bot_id=str(self.user.id),
            peer_bot_id=self.config.peer_bot_id,
            agent_name=self.config.agent_name,
            peer_name=self.config.peer_agent_name,
        )
        if not transcript:
            if history:
                self.queue.set_meta(cursor_key, str(history[-1].id))
            await message.channel.send(
                f"{self.config.agent_name}: belum ada chat baru yang perlu gue baca, Bro."
            )
            return

        task_content = build_group_read_task(
            instruction=command.instruction,
            transcript=transcript,
            agent_name=self.config.agent_name,
            peer_name=self.config.peer_agent_name,
        )
        inserted = self.queue.enqueue(
            discord_message_id=str(message.id),
            author_id=str(message.author.id),
            channel_id=str(message.channel.id),
            reply_channel_id=str(message.channel.id),
            content=task_content,
            links=extract_links(transcript),
        )
        if inserted and history:
            self.queue.set_meta(cursor_key, str(history[-1].id))
            await self._ack(message)

    async def on_message(self, message: discord.Message) -> None:
        if message.guild is not None:
            await self._handle_group_message(message)
            return
        if not is_allowed_dm(
            author_id=message.author.id,
            allowed_user_id=self.config.allowed_user_id,
            is_bot=message.author.bot,
            guild_id=message.guild.id if message.guild else None,
        ):
            return
        if self._rate_limited():
            await message.channel.send(
                "Terlalu banyak pesan dalam semenit. Tunggu sebentar ya, Bro."
            )
            return

        # Bridge control commands are handled locally and never become Muse
        # tasks. They control the queue only; they cannot approve Muse
        # actions, payments, sign-ins, or permission prompts.
        if not message.attachments:
            control_reply = handle_control_command(self.queue, message.content or "", str(message.channel.id))
            if control_reply is not None:
                for chunk in chunk_text(control_reply):
                    await message.channel.send(chunk)
                return

        # Discord is only the chat transport. Links are recorded for the Muse
        # worker, which is the side that may read or browse them.
        task_content, link_error = normalize_link_task(message.content or "")
        if link_error is not None:
            await message.channel.send(link_error)
            return
        links = extract_links(task_content)
        if any(link["has_embedded_credentials"] for link in links):
            await message.channel.send(
                "Link itu mengandung username/password di URL, jadi tidak gue "
                "masukkan antrean. Kirim link bersih tanpa kredensial ya, Bro."
            )
            return

        attachments: list[dict] = []
        max_bytes = int(self.config.max_attachment_mb * 1024 * 1024)
        for attachment in message.attachments:
            item = {
                "id": str(attachment.id),
                "filename": attachment.filename,
                "content_type": attachment.content_type,
                "size": attachment.size,
                "url": attachment.url,
                "local_path": None,
            }
            if attachment.size <= max_bytes:
                folder = self.config.inbox_files_dir / str(message.id)
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / safe_filename(attachment.filename)
                try:
                    await attachment.save(target)
                    item["local_path"] = str(target)
                except Exception:
                    log.exception("Failed to download attachment %s", attachment.id)
            attachments.append(item)

        inserted = self.queue.enqueue(
            discord_message_id=str(message.id),
            author_id=str(message.author.id),
            channel_id=str(message.channel.id),
            content=task_content,
            attachments=attachments,
            links=links,
        )
        if inserted:
            await self._ack(message)

    @tasks.loop(seconds=2)
    async def send_outbox(self) -> None:
        for item in self.queue.claim_outbox(limit=5):
            try:
                if item.reply_channel_id:
                    # Replies may only go back to the configured private group
                    # channel, never to an arbitrary channel from queue data.
                    if item.reply_channel_id != self.config.group_channel_id:
                        raise ValueError("reply channel is not the configured group")
                    channel = self.get_channel(int(item.reply_channel_id))
                    if channel is None:
                        channel = await self.fetch_channel(int(item.reply_channel_id))
                else:
                    user = self.get_user(int(self.config.allowed_user_id))
                    if user is None:
                        user = await self.fetch_user(int(self.config.allowed_user_id))
                    channel = user.dm_channel or await user.create_dm()

                files: list[discord.File] = []
                for raw_path in item.reply_files or []:
                    path = resolve_inside(self.config.outbox_files_dir, raw_path)
                    if not path.is_file():
                        raise FileNotFoundError(f"reply file missing: {raw_path}")
                    files.append(discord.File(path, filename=path.name))

                chunks = chunk_text(item.reply_text or "")
                if not chunks and files:
                    await channel.send(files=files)
                else:
                    for index, chunk in enumerate(chunks):
                        if index == len(chunks) - 1 and files:
                            await channel.send(chunk, files=files)
                        else:
                            await channel.send(chunk)
                self.queue.mark_sent(item.discord_message_id)
            except Exception as exc:  # keep the loop alive; retry is bounded
                log.exception("Failed to send reply for %s", item.discord_message_id)
                self.queue.mark_send_failed(item.discord_message_id, str(exc))

    @send_outbox.before_loop
    async def before_send_outbox(self) -> None:
        await self.wait_until_ready()


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = Config()
    bot = BridgeBot(config)
    bot.run(config.token, log_handler=None)


if __name__ == "__main__":
    main()
