import json
import os
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

import pytest

from discord_muse_bridge.control import handle_control_command
from discord_muse_bridge.features import (
    FeatureStore, check_update, create_backup, list_backups, render_console,
    restore_backup,
)
from discord_muse_bridge.local_api import serve
from discord_muse_bridge.queue import BridgeQueue


def store(tmp_path):
    return FeatureStore(BridgeQueue(tmp_path / "bridge.sqlite3"))


def test_relay_sequential_rounds_and_summary(tmp_path):
    s = store(tmp_path)
    relay = s.create_relay("QC video", ["Onti", "Agen2"], "sequential", 2)
    with pytest.raises(ValueError):
        s.add_relay_turn(relay["id"], "Agen2", "duluan")
    s.add_relay_turn(relay["id"], "Onti", "cek caption", 1)
    s.add_relay_turn(relay["id"], "Agen2", "caption aman", 1)
    done = s.summarize_relay(relay["id"])
    assert done["status"] == "done"
    assert "caption aman" in done["summary"]
    assert s.list_relays()[0]["id"] == relay["id"]


def test_relay_parallel_and_control(tmp_path):
    q = BridgeQueue(tmp_path / "bridge.sqlite3")
    out = handle_control_command(
        q, "!relay parallel 1 @Onti @Agen2 bahas video", "chan1")
    assert "Relay" in out and "parallel" in out
    assert "bahas video" in handle_control_command(q, "!relays", "chan1")


def test_handoff_lifecycle(tmp_path):
    s = store(tmp_path)
    h = s.create_handoff(title="Video", video_path="v.mp4", caption="cap",
                         hashtags=["#x"], platforms=["tiktok", "instagram"],
                         schedule="2026-12-20T19:00:00+07:00")
    assert s.claim_handoff()["id"] == h["id"]
    assert s.complete_handoff(h["id"], "posted")["status"] == "done"
    h2 = s.create_handoff(title="V2", video_path="v2.mp4")
    assert s.fail_handoff(h2["id"], "bad")["status"] == "failed"


def test_local_api_localhost_and_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_API_KEY", "test-key")
    server = serve(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/health") as r:
            assert json.load(r)["ok"]
        req = urllib.request.Request(
            base + "/handoffs", method="POST",
            data=json.dumps({"title": "T", "video_path": "v.mp4"}).encode(),
            headers={"Authorization": "Bearer test-key",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 201
        req = urllib.request.Request(base + "/handoffs")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 401
    finally:
        server.shutdown()
    with pytest.raises(ValueError):
        serve(tmp_path, host="0.0.0.0")


def test_settings_undo(tmp_path):
    q = BridgeQueue(tmp_path / "bridge.sqlite3")
    assert "tone" in handle_control_command(q, "!settings tone santai", "c1")
    handle_control_command(q, "!settings tone formal", "c1")
    assert "formal" in handle_control_command(q, "!settings show", "c1")
    assert "santai" in handle_control_command(q, "!undo", "c1")
    s = FeatureStore(q)
    assert s.get_settings("c1") == {"tone": "santai"}
    s.undo_setting("c1")
    assert s.get_settings("c1") == {}


def test_reminders_and_watches(tmp_path):
    q = BridgeQueue(tmp_path / "bridge.sqlite3")
    assert "Pengingat" in handle_control_command(q, "!remind 30 cek video", "c1")
    assert "Watch aktif" in handle_control_command(q, "!watch video siap", "c1")
    assert "video siap" in handle_control_command(q, "!watches", "c1")
    s = FeatureStore(q)
    future = datetime.now(timezone.utc) + timedelta(minutes=31)
    assert len(s.due_reminders(future)) == 1
    assert s.match_watches("c1", "Video Siap upload")[0]["keyword"] == "video siap"


def test_console_masked_no_secrets(tmp_path):
    q = BridgeQueue(tmp_path / "bridge.sqlite3")
    s = FeatureStore(q)
    s.create_handoff(title="Judul", video_path="v.mp4", platforms=["tiktok"])
    out = render_console(q, s)
    text = out.read_text()
    assert "Judul" in text and "BRIDGE_API_KEY" not in text
    assert out.name == "console.html"


def test_plugins_manifest_only(tmp_path):
    s = store(tmp_path)
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "upload.json").write_text(json.dumps(
        {"name": "upload", "version": "1.0", "description": "auto upload"}))
    assert s.list_plugins()[0]["enabled"] is True
    assert s.set_plugin_enabled("upload", False)["enabled"] is False
    assert s.list_plugins()[0]["enabled"] is False


def test_backup_excludes_secrets_and_restore(tmp_path):
    (tmp_path / "bridge.sqlite3").write_bytes(b"db")
    (tmp_path / "bridge.env").write_text("TOKEN=secret")
    (tmp_path / "rest-poll.log").write_text("log")
    backup = create_backup(tmp_path)
    assert list_backups(tmp_path)
    import zipfile
    names = zipfile.ZipFile(backup).namelist()
    assert "bridge.sqlite3" in names
    assert not any("env" in n or n.endswith(".log") for n in names)
    target = tmp_path / "restore"
    target.mkdir()
    assert restore_backup(target, backup) == ["bridge.sqlite3"]


def test_update_check():
    assert check_update("0.2.0", "0.3.0")["update_available"] is True
    assert check_update("0.2.0", "0.2.0")["update_available"] is False
