from discord_muse_bridge.queue import BridgeQueue
from discord_muse_bridge.util import extract_links, normalize_link_task


def test_extract_links_trims_punctuation_and_dedupes():
    links = extract_links(
        "cek https://example.com/produk?id=1, lalu (https://example.com/produk?id=1)."
    )
    assert links == [
        {
            "url": "https://example.com/produk?id=1",
            "host": "example.com",
            "has_embedded_credentials": False,
        }
    ]


def test_extract_links_flags_embedded_credentials():
    links = extract_links("https://user:secret@example.com/private")
    assert links[0]["has_embedded_credentials"] is True


def test_normalize_cek_command_into_browser_task():
    task, error = normalize_link_task(
        "!cek https://example.com/produk cek harga dan stoknya"
    )
    assert error is None
    assert task.startswith("Cek link ini pakai browser Muse:")
    assert "https://example.com/produk" in task
    assert "cek harga dan stoknya" in task


def test_normalize_cek_without_link_returns_usage():
    task, error = normalize_link_task("!cek dong")
    assert task == "!cek dong"
    assert error is not None
    assert "!cek <link>" in error


def test_queue_stores_structured_links(tmp_path):
    queue = BridgeQueue(tmp_path / "bridge.sqlite3")
    queue.enqueue(
        discord_message_id="123456789012345678",
        author_id="111111111111111111",
        channel_id="222222222222222222",
        content="cek link ini https://example.com/a",
    )
    claimed = queue.claim_next()
    assert claimed is not None
    assert claimed.links[0]["host"] == "example.com"
    assert claimed.as_dict()["links"][0]["url"] == "https://example.com/a"
