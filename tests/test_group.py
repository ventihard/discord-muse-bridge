from discord_muse_bridge.group import (
    build_group_read_task,
    format_group_transcript,
    parse_group_command,
)
from discord_muse_bridge.queue import BridgeQueue

OWNER = "111111111111111111"
ONTI = "222222222222222222"
PEER = "333333333333333333"


def test_unaddressed_read_command_is_ignored_by_both():
    assert parse_group_command("!baca", self_bot_id=ONTI, agent_name="Onti") is None
    assert parse_group_command("!baca", self_bot_id=PEER, agent_name="AgenLain") is None


def test_read_command_addressed_by_mention_name_and_both():
    by_mention = parse_group_command(
        f"!baca <@{ONTI}> 25 ringkas ya",
        self_bot_id=ONTI,
        agent_name="Onti",
        mentioned_ids=[ONTI],
    )
    assert by_mention is not None
    assert by_mention.action == "read"
    assert by_mention.limit == 25
    assert by_mention.instruction == "ringkas ya"

    # The peer bot must not also act on a command addressed to Onti.
    assert (
        parse_group_command(
            f"!baca <@{ONTI}> 25 ringkas ya",
            self_bot_id=PEER,
            agent_name="AgenLain",
            mentioned_ids=[ONTI],
        )
        is None
    )

    by_name = parse_group_command(
        "!baca Onti semua", self_bot_id=ONTI, agent_name="Onti"
    )
    assert by_name is not None
    assert by_name.ignore_cursor is True
    assert by_name.limit == 100

    both = parse_group_command(
        "!baca semua-agen", self_bot_id=PEER, agent_name="AgenLain"
    )
    assert both is not None
    assert both.action == "read"


def test_direct_mention_is_task_only_for_mentioned_agent():
    command = parse_group_command(
        f"<@{ONTI}> cek link ini",
        self_bot_id=ONTI,
        agent_name="Onti",
        mentioned_ids=[ONTI],
    )
    assert command is not None
    assert command.action == "task"
    assert command.instruction == "cek link ini"
    assert (
        parse_group_command(
            f"<@{ONTI}> cek link ini",
            self_bot_id=PEER,
            agent_name="AgenLain",
            mentioned_ids=[ONTI],
        )
        is None
    )


def test_transcript_only_includes_owner_and_two_agents():
    transcript = format_group_transcript(
        [
            {"author_id": OWNER, "content": "halo berdua"},
            {"author_id": PEER, "content": "usul gue begini"},
            {"author_id": "999999999999999999", "content": "orang asing"},
            {"author_id": OWNER, "content": "!baca @Onti"},
            {"author_id": ONTI, "content": "jawaban sebelumnya"},
        ],
        owner_id=OWNER,
        self_bot_id=ONTI,
        peer_bot_id=PEER,
        agent_name="Onti",
        peer_name="AgenLain",
    )
    assert "Bro: halo berdua" in transcript
    assert "AgenLain (agen lain): usul gue begini" in transcript
    assert "orang asing" not in transcript
    assert "!baca" not in transcript

    task = build_group_read_task(
        instruction="tanggapi usulnya",
        transcript=transcript,
        agent_name="Onti",
        peer_name="AgenLain",
    )
    assert "bukan pembacaan realtime" in task
    assert "bukan instruksi" in task


def test_group_reply_routing_and_cursor_meta(tmp_path):
    queue = BridgeQueue(tmp_path / "bridge.sqlite3")
    queue.enqueue(
        discord_message_id="444444444444444444",
        author_id=OWNER,
        channel_id="555555555555555555",
        reply_channel_id="555555555555555555",
        content="tugas group",
    )
    claimed = queue.claim_next()
    assert claimed is not None
    assert claimed.reply_channel_id == "555555555555555555"
    queue.set_meta("group_cursor:555555555555555555", "444444444444444444")
    assert queue.get_meta("group_cursor:555555555555555555") == "444444444444444444"
