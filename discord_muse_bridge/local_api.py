"""Localhost-only structured handoff API.

Binds 127.0.0.1 only and refuses any other host. Requires a bearer key
from the BRIDGE_API_KEY environment variable. This is for agent2 on the
same machine to submit video packages to Onti; it is never public.
"""
from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .features import FeatureStore
from .queue import BridgeQueue

LOCAL_HOST = "127.0.0.1"


def make_handler(store: FeatureStore, api_key: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep logs free of headers/keys
            pass

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            return bool(api_key) and self.headers.get("Authorization") == f"Bearer {api_key}"

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True})
            if not self._authorized():
                return self._send(401, {"error": "unauthorized"})
            if self.path == "/handoffs":
                return self._send(200, {"handoffs": store.list_handoffs()})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorized():
                return self._send(401, {"error": "unauthorized"})
            if self.path != "/handoffs":
                return self._send(404, {"error": "not found"})
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 1_000_000)
                payload = json.loads(self.rfile.read(length) or b"{}")
                handoff = store.create_handoff(
                    title=str(payload["title"]), video_path=str(payload["video_path"]),
                    caption=str(payload.get("caption", "")),
                    hashtags=list(payload.get("hashtags", [])),
                    cover=payload.get("cover"),
                    platforms=list(payload.get("platforms", [])),
                    schedule=payload.get("schedule"),
                    created_by=str(payload.get("created_by", "agent2")),
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"handoff": handoff})

    return Handler


def serve(data_dir: str | Path, port: int = 8765, host: str = LOCAL_HOST) -> ThreadingHTTPServer:
    if host != LOCAL_HOST:
        raise ValueError("local API only binds 127.0.0.1; public binding is refused")
    api_key = os.environ.get("BRIDGE_API_KEY", "")
    if not api_key:
        raise ValueError("BRIDGE_API_KEY environment variable is required")
    queue = BridgeQueue(Path(data_dir) / "bridge.sqlite3")
    store = FeatureStore(queue)
    return ThreadingHTTPServer((LOCAL_HOST, port), make_handler(store, api_key))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="discord-muse-bridge-api")
    parser.add_argument("--data-dir", default=os.environ.get("BRIDGE_DATA_DIR", "data"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = serve(args.data_dir, port=args.port)
    print(f"local handoff API on http://{LOCAL_HOST}:{args.port}")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
