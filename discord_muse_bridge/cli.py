from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .features import (FeatureStore, check_update, create_backup,
                       list_backups, local_version, render_console,
                       restore_backup)
from .queue import BridgeQueue
from .util import resolve_inside


def _queue(data_dir: str | None) -> tuple[BridgeQueue, Path]:
    root = Path(data_dir or os.environ.get("BRIDGE_DATA_DIR", "data")).resolve()
    return BridgeQueue(root / "bridge.sqlite3"), root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="discord-muse-bridge")
    parser.add_argument("--data-dir", help="Bridge data directory")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("pending-count", help="Print number of pending DM messages")
    sub.add_parser(
        "hook-pending-count",
        help="Pending count for the Muse hook; zero while paused",
    )
    sub.add_parser("status", help="Print bridge status as JSON")
    sub.add_parser("pause", help="Pause worker processing")
    sub.add_parser("resume", help="Resume worker processing")

    p_cancel = sub.add_parser("cancel", help="Cancel pending message(s)")
    p_cancel.add_argument("--id", help="Discord message ID; default: newest pending")
    p_cancel.add_argument("--all", action="store_true", help="Cancel all pending")

    p_retry = sub.add_parser("retry", help="Retry failed work or reply send")
    p_retry.add_argument("--id", required=True)

    p_list = sub.add_parser("list", help="List pending messages as JSON")
    p_list.add_argument("--limit", type=int, default=20)

    p_claim = sub.add_parser("claim", help="Claim one pending message")
    p_claim.add_argument("--id", help="Discord message ID; default: oldest pending")

    p_show = sub.add_parser("show", help="Show one message as JSON")
    p_show.add_argument("--id", required=True)

    p_complete = sub.add_parser("complete", help="Store a reply for the bot to send")
    p_complete.add_argument("--id", required=True)
    p_complete.add_argument("--reply-file", help="UTF-8 text file with the reply")
    p_complete.add_argument("--reply", help="Reply text (prefer --reply-file)")
    p_complete.add_argument(
        "--attach",
        action="append",
        default=[],
        help="File under <data-dir>/outbox_files to attach; repeatable",
    )

    p_fail = sub.add_parser("fail", help="Mark a message failed")
    p_fail.add_argument("--id", required=True)
    p_fail.add_argument("--error", required=True)
    p_fail.add_argument("--reply-file", help="Optional user-facing failure reply")

    p_relay = sub.add_parser("relay-create")
    p_relay.add_argument("--topic", required=True)
    p_relay.add_argument("--agents", required=True, help="Comma separated")
    p_relay.add_argument("--mode", default="sequential", choices=["sequential", "parallel"])
    p_relay.add_argument("--rounds", type=int, default=1)
    p_turn = sub.add_parser("relay-turn")
    p_turn.add_argument("--id", required=True); p_turn.add_argument("--agent", required=True)
    p_turn.add_argument("--round", type=int, default=1); p_turn.add_argument("--content", required=True)
    p_sum = sub.add_parser("relay-summary")
    p_sum.add_argument("--id", required=True); p_sum.add_argument("--summary")
    sub.add_parser("relays")
    p_h = sub.add_parser("handoff-create")
    p_h.add_argument("--title", required=True); p_h.add_argument("--video-path", required=True)
    p_h.add_argument("--caption", default=""); p_h.add_argument("--hashtags", default="")
    p_h.add_argument("--cover"); p_h.add_argument("--platforms", default="")
    p_h.add_argument("--schedule"); p_h.add_argument("--created-by", default="agent2")
    sub.add_parser("handoff-list")
    for name in ("handoff-claim", "handoff-complete", "handoff-fail"):
        pp = sub.add_parser(name); pp.add_argument("--id"); pp.add_argument("--result", default="")
    p_set = sub.add_parser("settings-set")
    p_set.add_argument("--channel", required=True); p_set.add_argument("--key", required=True)
    p_set.add_argument("--value", required=True)
    p_show = sub.add_parser("settings-show"); p_show.add_argument("--channel", required=True)
    p_undo = sub.add_parser("settings-undo"); p_undo.add_argument("--channel", required=True)
    p_rem = sub.add_parser("remind")
    p_rem.add_argument("--channel", required=True); p_rem.add_argument("--minutes", type=float, required=True)
    p_rem.add_argument("--text", required=True)
    sub.add_parser("reminders-due")
    p_watch = sub.add_parser("watch")
    p_watch.add_argument("--channel", required=True); p_watch.add_argument("--keyword", required=True)
    sub.add_parser("watches")
    sub.add_parser("console")
    sub.add_parser("plugins")
    p_pl = sub.add_parser("plugin-set")
    p_pl.add_argument("--name", required=True)
    p_pl.add_argument("--enabled", choices=["true", "false"], required=True)
    sub.add_parser("backup")
    sub.add_parser("backups")
    p_restore = sub.add_parser("restore"); p_restore.add_argument("--backup", required=True)
    p_upd = sub.add_parser("update-check")
    p_upd.add_argument("--latest"); p_upd.add_argument("--latest-file")

    args = parser.parse_args(argv)
    queue, root = _queue(args.data_dir)

    if args.command == "pending-count":
        print(queue.pending_count())
        return 0
    if args.command == "hook-pending-count":
        print(queue.hook_pending_count())
        return 0
    if args.command == "status":
        print(json.dumps({"paused": queue.is_paused(), **queue.counts()}, indent=2))
        return 0
    if args.command == "pause":
        queue.set_paused(True)
        print("paused")
        return 0
    if args.command == "resume":
        queue.set_paused(False)
        print("active")
        return 0
    if args.command == "cancel":
        if args.all:
            print(queue.cancel_all_pending())
            return 0
        message = queue.cancel_pending(args.id)
        print(json.dumps(message.as_dict() if message else None, indent=2))
        return 0 if message else 3
    if args.command == "retry":
        message = queue.retry(args.id)
        print(json.dumps(message.as_dict() if message else None, indent=2))
        return 0 if message else 3
    if args.command == "list":
        print(json.dumps([m.as_dict() for m in queue.list_pending(args.limit)], indent=2))
        return 0
    if args.command == "claim":
        message = queue.claim(args.id) if args.id else queue.claim_next()
        print(json.dumps(message.as_dict() if message else None, indent=2))
        return 0 if message else 3
    if args.command == "show":
        message = queue.get(args.id)
        print(json.dumps(message.as_dict() if message else None, indent=2))
        return 0 if message else 3
    if args.command == "complete":
        if args.reply_file:
            reply = Path(args.reply_file).read_text(encoding="utf-8")
        elif args.reply is not None:
            reply = args.reply
        else:
            parser.error("complete requires --reply-file or --reply")
        outbox = root / "outbox_files"
        outbox.mkdir(parents=True, exist_ok=True)
        attachments: list[str] = []
        for raw in args.attach:
            path = resolve_inside(outbox, raw)
            if not path.is_file():
                raise SystemExit(f"attachment not found under outbox_files: {raw}")
            attachments.append(str(path.relative_to(outbox.resolve())))
        message = queue.complete(args.id, reply, attachments)
        print(json.dumps(message.as_dict(), indent=2))
        return 0
    if args.command == "fail":
        reply = (
            Path(args.reply_file).read_text(encoding="utf-8")
            if args.reply_file
            else None
        )
        message = queue.fail(args.id, args.error, reply_text=reply)
        print(json.dumps(message.as_dict(), indent=2))
        return 0
    store = FeatureStore(queue)
    if args.command == "relay-create":
        print(json.dumps(store.create_relay(args.topic, args.agents.split(","), args.mode, args.rounds), indent=2)); return 0
    if args.command == "relay-turn":
        print(json.dumps(store.add_relay_turn(args.id, args.agent, args.content, args.round), indent=2)); return 0
    if args.command == "relay-summary":
        print(json.dumps(store.summarize_relay(args.id, args.summary), indent=2)); return 0
    if args.command == "relays":
        print(json.dumps(store.list_relays(), indent=2)); return 0
    if args.command == "handoff-create":
        print(json.dumps(store.create_handoff(
            title=args.title, video_path=args.video_path, caption=args.caption,
            hashtags=[h for h in args.hashtags.split(",") if h], cover=args.cover,
            platforms=[x for x in args.platforms.split(",") if x],
            schedule=args.schedule, created_by=args.created_by), indent=2)); return 0
    if args.command == "handoff-list":
        print(json.dumps(store.list_handoffs(), indent=2)); return 0
    if args.command == "handoff-claim":
        item = store.claim_handoff(args.id)
        print(json.dumps(item, indent=2)); return 0 if item else 3
    if args.command == "handoff-complete":
        print(json.dumps(store.complete_handoff(args.id, args.result), indent=2)); return 0
    if args.command == "handoff-fail":
        print(json.dumps(store.fail_handoff(args.id, args.result), indent=2)); return 0
    if args.command == "settings-set":
        print(json.dumps(store.set_setting(args.channel, args.key, args.value), indent=2)); return 0
    if args.command == "settings-show":
        print(json.dumps(store.get_settings(args.channel), indent=2)); return 0
    if args.command == "settings-undo":
        print(json.dumps(store.undo_setting(args.channel), indent=2)); return 0
    if args.command == "remind":
        print(json.dumps(store.create_reminder(args.channel, args.minutes, args.text), indent=2)); return 0
    if args.command == "reminders-due":
        print(json.dumps(store.due_reminders(), indent=2)); return 0
    if args.command == "watch":
        print(json.dumps(store.create_watch(args.channel, args.keyword), indent=2)); return 0
    if args.command == "watches":
        print(json.dumps(store.list_watches(), indent=2)); return 0
    if args.command == "console":
        print(render_console(queue, store)); return 0
    if args.command == "plugins":
        print(json.dumps(store.list_plugins(), indent=2)); return 0
    if args.command == "plugin-set":
        print(json.dumps(store.set_plugin_enabled(args.name, args.enabled == "true"), indent=2)); return 0
    if args.command == "backup":
        print(create_backup(root)); return 0
    if args.command == "backups":
        print(json.dumps(list_backups(root), indent=2)); return 0
    if args.command == "restore":
        print(json.dumps(restore_backup(root, Path(args.backup)), indent=2)); return 0
    if args.command == "update-check":
        latest = args.latest or (
            Path(args.latest_file).read_text(encoding="utf-8").strip() if args.latest_file else local_version())
        print(json.dumps(check_update(local_version(), latest), indent=2)); return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
