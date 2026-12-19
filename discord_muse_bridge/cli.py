from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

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
    return 2


if __name__ == "__main__":
    sys.exit(main())
