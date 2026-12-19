from discord_muse_bridge.control import handle_control_command, parse_control_command
from discord_muse_bridge.queue import BridgeQueue


def _queue_with_message(tmp_path):
    queue = BridgeQueue(tmp_path / "bridge.sqlite3")
    queue.enqueue(
        discord_message_id="123456789012345678",
        author_id="111111111111111111",
        channel_id="222222222222222222",
        content="bikin laporan",
    )
    return queue


def test_unknown_slash_text_goes_to_claude():
    assert parse_control_command("/remind besok jam 9") is None
    assert parse_control_command("halo bro") is None
    assert parse_control_command("!status") == ("status", [])
    assert parse_control_command("/pause") == ("pause", [])


def test_pause_resume_and_hook_count(tmp_path):
    queue = _queue_with_message(tmp_path)
    assert queue.hook_pending_count(quiet_seconds=0) == 1
    assert "pause" in handle_control_command(queue, "!pause")
    assert queue.is_paused()
    assert queue.pending_count() == 1
    assert queue.hook_pending_count() == 0
    assert "aktif" in handle_control_command(queue, "!resume")
    assert queue.hook_pending_count(quiet_seconds=0) == 1


def test_status_queue_history_and_cancel(tmp_path):
    queue = _queue_with_message(tmp_path)
    assert "Pending: 1" in handle_control_command(queue, "!status")
    assert "bikin laporan" in handle_control_command(queue, "!queue")
    assert "123456789012345678" in handle_control_command(queue, "!history")
    assert "Dibatalkan" in handle_control_command(queue, "!cancel")
    assert queue.pending_count() == 0
    assert "Tidak ada" in handle_control_command(queue, "!cancel")


def test_claimed_message_cannot_be_cancelled(tmp_path):
    queue = _queue_with_message(tmp_path)
    assert queue.claim_next() is not None
    assert "Tidak ada" in handle_control_command(queue, "!cancel")


def test_retry_failed_work(tmp_path):
    queue = _queue_with_message(tmp_path)
    queue.fail("123456789012345678", "worker error")
    assert "dicoba lagi" in handle_control_command(
        queue, "!retry 123456789012345678"
    )
    assert queue.pending_count() == 1
