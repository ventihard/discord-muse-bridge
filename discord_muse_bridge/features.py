"""Local feature package inspired by muse2gate and cszach/muse-discord.

Deliberately excluded: auto-approve/YOLO, Muse session cookies, public
console exposure, telemetry, and public-community interaction. Everything
here is local state in the bridge SQLite database or files under the data
directory. Plugin manifests are data only; no plugin code is executed.
"""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .queue import BridgeQueue


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class FeatureStore:
    """Relay, handoff, settings, reminder, watch, and plugin state."""

    def __init__(self, queue: BridgeQueue):
        self.queue = queue
        self.db_path = queue.db_path
        self.data_dir = self.db_path.parent
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS relays (
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL,
                    agents_json TEXT NOT NULL, mode TEXT NOT NULL,
                    rounds INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'active',
                    summary TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS relay_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, relay_id TEXT NOT NULL,
                    round_no INTEGER NOT NULL, agent TEXT NOT NULL,
                    content TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS handoffs (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, caption TEXT NOT NULL DEFAULT '',
                    hashtags_json TEXT NOT NULL DEFAULT '[]', cover TEXT,
                    video_path TEXT NOT NULL, platforms_json TEXT NOT NULL DEFAULT '[]',
                    schedule TEXT, status TEXT NOT NULL DEFAULT 'pending',
                    created_by TEXT NOT NULL DEFAULT 'agent2', result TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channel_settings (
                    channel_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                    PRIMARY KEY(channel_id, key)
                );
                CREATE TABLE IF NOT EXISTS settings_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id TEXT NOT NULL,
                    key TEXT NOT NULL, old_value TEXT, new_value TEXT,
                    created_at TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, text TEXT NOT NULL,
                    due_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS watches (
                    id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, keyword TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL
                );
                """
            )

    # -- Multi-agent relay -------------------------------------------------
    def create_relay(self, topic: str, agents: list[str], mode: str = "sequential", rounds: int = 1) -> dict[str, Any]:
        agents = [a.strip().lstrip("@") for a in agents if a.strip()]
        if len(agents) < 2:
            raise ValueError("relay needs at least two agents")
        if mode not in {"sequential", "parallel"}:
            raise ValueError("mode must be sequential or parallel")
        rounds = max(1, min(int(rounds), 10))
        relay_id = _id("relay")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO relays(id,topic,agents_json,mode,rounds,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (relay_id, topic, json.dumps(agents), mode, rounds, _now(), _now()),
            )
        return self.get_relay(relay_id)  # type: ignore[return-value]

    def get_relay(self, relay_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM relays WHERE id=?", (relay_id,)).fetchone()
            if not row:
                return None
            turns = conn.execute(
                "SELECT round_no,agent,content,created_at FROM relay_turns WHERE relay_id=? ORDER BY id",
                (relay_id,),
            ).fetchall()
        return {
            "id": row["id"], "topic": row["topic"], "agents": json.loads(row["agents_json"]),
            "mode": row["mode"], "rounds": row["rounds"], "status": row["status"],
            "summary": row["summary"], "created_at": row["created_at"],
            "turns": [dict(t) for t in turns],
        }

    def list_relays(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM relays ORDER BY created_at DESC LIMIT ?", (limit,))]
        return [self.get_relay(i) for i in ids]  # type: ignore[misc]

    def add_relay_turn(self, relay_id: str, agent: str, content: str, round_no: int = 1) -> dict[str, Any]:
        relay = self.get_relay(relay_id)
        if not relay:
            raise KeyError(relay_id)
        if relay["status"] != "active":
            raise ValueError("relay is not active")
        agent = agent.strip().lstrip("@")
        if agent not in relay["agents"]:
            raise ValueError(f"agent not in relay: {agent}")
        if not 1 <= int(round_no) <= relay["rounds"]:
            raise ValueError("round out of range")
        if relay["mode"] == "sequential":
            expected = relay["agents"][len(relay["turns"]) % len(relay["agents"])]
            if agent != expected:
                raise ValueError(f"sequential relay expects {expected} next")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO relay_turns(relay_id,round_no,agent,content,created_at) VALUES(?,?,?,?,?)",
                (relay_id, int(round_no), agent, content, _now()),
            )
            conn.execute("UPDATE relays SET updated_at=? WHERE id=?", (_now(), relay_id))
        return self.get_relay(relay_id)  # type: ignore[return-value]

    def summarize_relay(self, relay_id: str, summary: str | None = None) -> dict[str, Any]:
        relay = self.get_relay(relay_id)
        if not relay:
            raise KeyError(relay_id)
        if summary is None:
            lines = [f"Moderator summary: {relay['topic']}"]
            for turn in relay["turns"]:
                lines.append(f"- R{turn['round_no']} {turn['agent']}: {turn['content']}")
            summary = "\n".join(lines)
        with self._connect() as conn:
            conn.execute(
                "UPDATE relays SET status='done',summary=?,updated_at=? WHERE id=?",
                (summary, _now(), relay_id),
            )
        return self.get_relay(relay_id)  # type: ignore[return-value]

    # -- Video handoffs ----------------------------------------------------
    def create_handoff(self, *, title: str, video_path: str, caption: str = "",
                       hashtags: list[str] | None = None, cover: str | None = None,
                       platforms: list[str] | None = None, schedule: str | None = None,
                       created_by: str = "agent2") -> dict[str, Any]:
        if not title.strip() or not video_path.strip():
            raise ValueError("title and video_path are required")
        hid = _id("handoff")
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO handoffs(id,title,caption,hashtags_json,cover,video_path,
                   platforms_json,schedule,created_by,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (hid, title, caption, json.dumps(hashtags or []), cover, video_path,
                 json.dumps(platforms or []), schedule, created_by, _now(), _now()),
            )
        return self.get_handoff(hid)  # type: ignore[return-value]

    def get_handoff(self, hid: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM handoffs WHERE id=?", (hid,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["hashtags"] = json.loads(data.pop("hashtags_json"))
        data["platforms"] = json.loads(data.pop("platforms_json"))
        return data

    def list_handoffs(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        query = "SELECT id FROM handoffs"
        params: list[Any] = []
        if status:
            query += " WHERE status=?"
            params.append(status)
        query += " ORDER BY created_at ASC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            ids = [r["id"] for r in conn.execute(query, params)]
        return [self.get_handoff(i) for i in ids]  # type: ignore[misc]

    def _set_handoff(self, hid: str, status: str, result: str | None = None,
                     from_statuses: tuple[str, ...] = ("pending", "claimed")) -> dict[str, Any]:
        marks = ",".join("?" * len(from_statuses))
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE handoffs SET status=?,result=?,updated_at=? WHERE id=? AND status IN ({marks})",
                (status, result, _now(), hid, *from_statuses),
            )
            if cur.rowcount != 1:
                raise KeyError(f"handoff not transitionable: {hid}")
        return self.get_handoff(hid)  # type: ignore[return-value]

    def claim_handoff(self, hid: str | None = None) -> dict[str, Any] | None:
        if hid is None:
            pending = self.list_handoffs("pending", limit=1)
            if not pending:
                return None
            hid = pending[0]["id"]
        return self._set_handoff(hid, "claimed", from_statuses=("pending",))

    def complete_handoff(self, hid: str, result: str = "") -> dict[str, Any]:
        return self._set_handoff(hid, "done", result)

    def fail_handoff(self, hid: str, result: str = "") -> dict[str, Any]:
        return self._set_handoff(hid, "failed", result)

    # -- Per-channel settings with undo ------------------------------------
    def set_setting(self, channel_id: str, key: str, value: str) -> dict[str, Any]:
        key = key.strip().lower()
        if not re.fullmatch(r"[a-z0-9_.-]{1,64}", key):
            raise ValueError("invalid setting key")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT value FROM channel_settings WHERE channel_id=? AND key=?",
                (str(channel_id), key)).fetchone()
            old = row["value"] if row else None
            conn.execute(
                "INSERT INTO channel_settings(channel_id,key,value) VALUES(?,?,?) "
                "ON CONFLICT(channel_id,key) DO UPDATE SET value=excluded.value",
                (str(channel_id), key, value))
            conn.execute(
                "INSERT INTO settings_history(channel_id,key,old_value,new_value,created_at) VALUES(?,?,?,?,?)",
                (str(channel_id), key, old, value, _now()))
        return {"channel_id": str(channel_id), "key": key, "old_value": old, "value": value}

    def get_settings(self, channel_id: str) -> dict[str, str]:
        with self._connect() as conn:
            return {r["key"]: r["value"] for r in conn.execute(
                "SELECT key,value FROM channel_settings WHERE channel_id=? ORDER BY key",
                (str(channel_id),))}

    def undo_setting(self, channel_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM settings_history WHERE channel_id=? AND undone=0 ORDER BY id DESC LIMIT 1",
                (str(channel_id),)).fetchone()
            if not row:
                return None
            if row["old_value"] is None:
                conn.execute("DELETE FROM channel_settings WHERE channel_id=? AND key=?",
                             (str(channel_id), row["key"]))
            else:
                conn.execute(
                    "INSERT INTO channel_settings(channel_id,key,value) VALUES(?,?,?) "
                    "ON CONFLICT(channel_id,key) DO UPDATE SET value=excluded.value",
                    (str(channel_id), row["key"], row["old_value"]))
            conn.execute("UPDATE settings_history SET undone=1 WHERE id=?", (row["id"],))
        return {"channel_id": str(channel_id), "key": row["key"], "value": row["old_value"]}

    # -- Reminders and watches ---------------------------------------------
    def create_reminder(self, channel_id: str, minutes: float, text: str) -> dict[str, Any]:
        if minutes <= 0 or not text.strip():
            raise ValueError("minutes must be positive and text required")
        rid = _id("remind")
        due = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO reminders(id,channel_id,text,due_at,created_at) VALUES(?,?,?,?,?)",
                (rid, str(channel_id), text, due, _now()))
        return {"id": rid, "channel_id": str(channel_id), "text": text, "due_at": due, "status": "pending"}

    def due_reminders(self, now: datetime | None = None, *, mark_sent: bool = False) -> list[dict[str, Any]]:
        cutoff = (now or datetime.now(timezone.utc)).isoformat()
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM reminders WHERE status='pending' AND due_at<=? ORDER BY due_at",
                (cutoff,))]
            if mark_sent and rows:
                conn.executemany("UPDATE reminders SET status='sent' WHERE id=?",
                                 [(r["id"],) for r in rows])
        return rows

    def list_reminders(self, channel_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if channel_id:
                rows = conn.execute(
                    "SELECT * FROM reminders WHERE channel_id=? ORDER BY due_at", (str(channel_id),))
            else:
                rows = conn.execute("SELECT * FROM reminders ORDER BY due_at")
            return [dict(r) for r in rows]

    def create_watch(self, channel_id: str, keyword: str) -> dict[str, Any]:
        if not keyword.strip():
            raise ValueError("keyword required")
        wid = _id("watch")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO watches(id,channel_id,keyword,created_at) VALUES(?,?,?,?)",
                (wid, str(channel_id), keyword.strip(), _now()))
        return {"id": wid, "channel_id": str(channel_id), "keyword": keyword.strip(), "status": "active"}

    def list_watches(self, channel_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if channel_id:
                rows = conn.execute(
                    "SELECT * FROM watches WHERE channel_id=? AND status='active' ORDER BY created_at",
                    (str(channel_id),))
            else:
                rows = conn.execute(
                    "SELECT * FROM watches WHERE status='active' ORDER BY created_at")
            return [dict(r) for r in rows]

    def match_watches(self, channel_id: str, text: str) -> list[dict[str, Any]]:
        lowered = text.lower()
        return [w for w in self.list_watches(channel_id) if w["keyword"].lower() in lowered]

    # -- Plugin registry (manifests only, never executes code) -------------
    def _plugin_dir(self) -> Path:
        path = self.data_dir / "plugins"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def list_plugins(self) -> list[dict[str, Any]]:
        disabled = set(json.loads(self.queue.get_meta("disabled_plugins") or "[]"))
        plugins = []
        for path in sorted(self._plugin_dir().glob("*.json")):
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            name = str(manifest.get("name") or path.stem)
            plugins.append({
                "name": name, "version": str(manifest.get("version", "")),
                "description": str(manifest.get("description", "")),
                "enabled": name not in disabled, "manifest": path.name,
            })
        return plugins

    def set_plugin_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        known = {p["name"] for p in self.list_plugins()}
        if name not in known:
            raise KeyError(f"unknown plugin: {name}")
        disabled = set(json.loads(self.queue.get_meta("disabled_plugins") or "[]"))
        disabled.discard(name) if enabled else disabled.add(name)
        self.queue.set_meta("disabled_plugins", json.dumps(sorted(disabled)))
        return {"name": name, "enabled": enabled}


# -- Local status console ----------------------------------------------------
def _mask(value: Any) -> str:
    text = str(value)
    return text[:2] + "…" if len(text) > 8 else text


def render_console(queue: BridgeQueue, store: FeatureStore | None = None) -> Path:
    store = store or FeatureStore(queue)
    counts = queue.counts()
    handoffs = store.list_handoffs(limit=20)
    reminders = store.list_reminders()
    watches = store.list_watches()
    relays = store.list_relays(limit=10)
    with store._connect() as conn:
        settings = [dict(r) for r in conn.execute(
            "SELECT channel_id,key,value FROM channel_settings ORDER BY channel_id,key")]
    def esc(v: Any) -> str:
        return html.escape(str(v))
    sections = [
        "<h1>Discord Muse Bridge — local console</h1>",
        "<p>Local file only. No secrets, tokens, or message bodies.</p>",
        "<h2>Queue</h2><ul>" + "".join(
            f"<li>{esc(k)}: {esc(v)}</li>" for k, v in counts.items()) + "</ul>",
        "<h2>Handoffs</h2><ul>" + ("".join(
            f"<li>{esc(_mask(h['id']))} {esc(h['title'])} [{esc(h['status'])}] "
            f"{esc(', '.join(h['platforms']))}</li>" for h in handoffs) or "<li>None</li>") + "</ul>",
        "<h2>Relays</h2><ul>" + ("".join(
            f"<li>{esc(_mask(r['id']))} {esc(r['topic'])} [{esc(r['status'])}]</li>"
            for r in relays) or "<li>None</li>") + "</ul>",
        "<h2>Reminders</h2><ul>" + ("".join(
            f"<li>{esc(r['due_at'])} {esc(r['text'])}</li>" for r in reminders)
            or "<li>None</li>") + "</ul>",
        "<h2>Watches</h2><ul>" + ("".join(
            f"<li>{esc(w['keyword'])}</li>" for w in watches) or "<li>None</li>") + "</ul>",
        "<h2>Channel settings</h2><ul>" + ("".join(
            f"<li>{esc(_mask(s['channel_id']))} {esc(s['key'])}={esc(s['value'])}</li>"
            for s in settings) or "<li>None</li>") + "</ul>",
    ]
    out = store.data_dir / "console.html"
    out.write_text(
        "<!doctype html><meta charset='utf-8'><title>Bridge console</title>"
        "<style>body{font-family:system-ui;margin:2rem;max-width:60rem}</style>"
        + "\n".join(sections), encoding="utf-8")
    return out


# -- Backup / rollback listing ------------------------------------------------
_SECRET_NAMES = re.compile(r"(^\.env|token|secret|credential|\.log$)", re.I)


def create_backup(data_dir: Path, out: Path | None = None) -> Path:
    data_dir = Path(data_dir)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = out or (data_dir / "backups" / f"bridge-backup-{stamp}.zip")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(data_dir.rglob("*")):
            if not path.is_file() or path.resolve() == out.resolve():
                continue
            rel = path.relative_to(data_dir)
            if "backups" in rel.parts or _SECRET_NAMES.search(path.name):
                continue
            if path.suffix in {".env"} or path.name.endswith(("-wal", "-shm")):
                continue
            zf.write(path, rel)
    return out


def list_backups(data_dir: Path) -> list[str]:
    backup_dir = Path(data_dir) / "backups"
    if not backup_dir.exists():
        return []
    return [str(p) for p in sorted(backup_dir.glob("*.zip"))]


def restore_backup(data_dir: Path, backup: Path) -> list[str]:
    """Restore a backup zip into data_dir, rejecting traversal and secrets."""
    data_dir = Path(data_dir).resolve()
    restored: list[str] = []
    with zipfile.ZipFile(backup) as zf:
        for info in zf.infolist():
            target = (data_dir / info.filename).resolve()
            if data_dir not in target.parents and target != data_dir:
                raise ValueError(f"unsafe path in backup: {info.filename}")
            if _SECRET_NAMES.search(Path(info.filename).name):
                continue
            if info.is_dir():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))
            restored.append(info.filename)
    return restored


# -- Update check --------------------------------------------------------------
def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", v)) or (0,)


def check_update(current: str, latest: str) -> dict[str, Any]:
    return {
        "current": current, "latest": latest,
        "update_available": _version_tuple(latest) > _version_tuple(current),
    }


def local_version() -> str:
    version_file = Path(__file__).resolve().parent.parent / "VERSION"
    if version_file.exists():
        return version_file.read_text(encoding="utf-8").strip()
    return os.environ.get("BRIDGE_VERSION", "0.1.0")
