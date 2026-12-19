from discord_muse_bridge.queue import BridgeQueue


def test_enqueue_claim_complete_outbox(tmp_path):
    queue = BridgeQueue(tmp_path / "bridge.sqlite3")
    assert queue.enqueue(
        discord_message_id="123456789012345678",
        author_id="111111111111111111",
        channel_id="222222222222222222",
        content="halo",
    )
    # Duplicate Discord deliveries must not create duplicate work.
    assert not queue.enqueue(
        discord_message_id="123456789012345678",
        author_id="111111111111111111",
        channel_id="222222222222222222",
        content="halo lagi",
    )
    assert queue.pending_count() == 1

    claimed = queue.claim_next()
    assert claimed is not None
    assert claimed.content == "halo"
    assert queue.pending_count() == 0
    assert queue.claim_next() is None

    queue.complete(claimed.discord_message_id, "halo juga, Bro")
    outbox = queue.list_outbox()
    assert [item.reply_text for item in outbox] == ["halo juga, Bro"]

    queue.mark_sent(claimed.discord_message_id)
    assert queue.list_outbox() == []


def test_send_failure_is_bounded(tmp_path):
    queue = BridgeQueue(tmp_path / "bridge.sqlite3")
    queue.enqueue(
        discord_message_id="123456789012345679",
        author_id="111111111111111111",
        channel_id="222222222222222222",
        content="tes",
    )
    queue.complete("123456789012345679", "balasan")
    for _ in range(5):
        queue.mark_send_failed("123456789012345679", "discord down")
    assert queue.list_outbox(max_attempts=5) == []
