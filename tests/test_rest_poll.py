from discord_muse_bridge.rest_poll import RestPoller


class FakeRest:
    def __init__(self):
        self.sent = []
        self.batches = [
            [{"id": "100", "author": {"id": "42"}, "content": "old"}],
            [
                {"id": "101", "author": {"id": "42"}, "content": "!help"},
                {"id": "102", "author": {"id": "42"}, "content": "halo"},
                {"id": "103", "author": {"id": "99"}, "content": "ignore"},
            ],
        ]

    def create_dm(self, user_id):
        return {"id": "555"}

    def messages(self, channel_id, *, after=None, limit=50):
        return self.batches.pop(0)

    def send_text(self, channel_id, content):
        self.sent.append((channel_id, content))
        return {"id": "900"}


def test_rest_poller_skips_history_then_enqueues(tmp_path):
    rest = FakeRest()
    poller = RestPoller(data_dir=tmp_path, allowed_user_id="42", rest=rest)
    assert poller.poll_once()["enqueued"] == 0
    result = poller.poll_once()
    assert result["enqueued"] == 2
    assert poller.queue.pending_count() == 1
    assert rest.sent and "Control bridge" in rest.sent[0][1]


class FakeGuildRest(FakeRest):
    def __init__(self):
        super().__init__()
        self.batches = [[], [], [], [{"id": "201", "author": {"id": "42"}, "content": "<@999> halo channel", "mentions": [{"id": "999"}]}]]
        self.typing_channels = []

    def guild_channels(self, guild_id):
        assert guild_id == "777"
        return [
            {"id": "888", "type": 0, "name": "museng-group"},
            {"id": "889", "type": 2, "name": "voice"},
        ]

    def typing(self, channel_id):
        self.typing_channels.append(channel_id)


def test_rest_poller_reads_normal_guild_channel_chat(tmp_path):
    rest = FakeGuildRest()
    poller = RestPoller(
        data_dir=tmp_path, allowed_user_id="42", guild_id="777", bot_id="999", rest=rest
    )
    assert poller.poll_once()["enqueued"] == 0
    result = poller.poll_once()
    assert result["enqueued"] == 1
    pending = poller.queue.list_pending()
    assert pending[0].content == "halo channel"
    assert pending[0].reply_channel_id == "888"
    assert rest.typing_channels == ["888"]


def test_token_saving_merges_rapid_messages(tmp_path):
    rest = FakeRest()
    rest.batches = [
        [],
        [
            {"id": "301", "author": {"id": "42"}, "content": "halo"},
            {"id": "302", "author": {"id": "42"}, "content": "lagi apa"},
            {"id": "303", "author": {"id": "42"}, "content": "cek ini"},
        ],
    ]
    poller = RestPoller(data_dir=tmp_path, allowed_user_id="42", rest=rest)
    poller.poll_once()
    poller.poll_once()
    pending = poller.queue.list_pending()
    assert len(pending) == 1
    assert pending[0].content == "halo\nlagi apa\ncek ini"
    # Batching wait is short: quiet for 3s, never more than 8s total.
    assert poller.queue.hook_pending_count() == 0
    assert poller.queue.hook_pending_count(quiet_seconds=0) == 1


def test_untagged_channel_chat_does_not_wake_agent(tmp_path):
    rest = FakeGuildRest()
    rest.batches = [
        [],
        [],
        [],
        [{"id": "401", "author": {"id": "42"}, "content": "halo semua"}],
        [],
        [
            {
                "id": "402",
                "author": {"id": "42"},
                "content": "@Onti Mus halo",
                "mentions": [],
            }
        ],
    ]
    poller = RestPoller(
        data_dir=tmp_path,
        allowed_user_id="42",
        guild_id="777",
        bot_id="999",
        agent_name="Onti Mus",
        rest=rest,
    )
    poller.poll_once()  # initialize DM + guild cursors
    assert poller.poll_once()["enqueued"] == 0
    assert poller.queue.pending_count() == 0
    assert poller.poll_once()["enqueued"] == 1
    assert poller.queue.list_pending()[0].content == "halo"


def test_outbox_claim_prevents_duplicate_sends(tmp_path):
    rest = FakeRest()
    poller = RestPoller(data_dir=tmp_path, allowed_user_id="42", rest=rest)
    poller.queue.enqueue(
        discord_message_id="501",
        author_id="42",
        channel_id="555",
        content="tes",
        reply_channel_id="555",
    )
    poller.queue.complete("501", "balasan")
    assert len(poller.queue.claim_outbox()) == 1
    assert poller.queue.claim_outbox() == []


def test_reply_mention_of_this_agent_does_not_wake_it(tmp_path):
    rest = FakeGuildRest()
    rest.batches = [
        [], [], [],
        [{
            "id": "403", "author": {"id": "42"},
            "content": "<@111> halo agen lain",
            "mentions": [{"id": "111"}, {"id": "999"}],
        }],
    ]
    poller = RestPoller(
        data_dir=tmp_path, allowed_user_id="42", guild_id="777",
        bot_id="999", agent_name="Onti Mus", rest=rest,
    )
    poller.poll_once()
    assert poller.poll_once()["enqueued"] == 0
    assert poller.queue.pending_count() == 0
