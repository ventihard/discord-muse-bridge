import pytest

from discord_muse_bridge.util import (
    chunk_text,
    is_allowed_dm,
    resolve_inside,
    safe_filename,
)


def test_only_allowlisted_human_dm():
    allowed = "111111111111111111"
    assert is_allowed_dm(
        author_id=allowed, allowed_user_id=allowed, is_bot=False, guild_id=None
    )
    assert not is_allowed_dm(
        author_id="999999999999999999",
        allowed_user_id=allowed,
        is_bot=False,
        guild_id=None,
    )
    assert not is_allowed_dm(
        author_id=allowed,
        allowed_user_id=allowed,
        is_bot=False,
        guild_id="222222222222222222",
    )
    assert not is_allowed_dm(
        author_id=allowed, allowed_user_id=allowed, is_bot=True, guild_id=None
    )


def test_chunk_text_respects_limit():
    chunks = chunk_text("kata " * 1000, limit=1900)
    assert chunks
    assert all(len(chunk) <= 1900 for chunk in chunks)


def test_safe_filename_and_path_guard(tmp_path):
    assert safe_filename("../../rahasia .txt") == "rahasia_.txt"
    inside = tmp_path / "ok.txt"
    inside.write_text("ok")
    assert resolve_inside(tmp_path, "ok.txt") == inside.resolve()
    with pytest.raises(ValueError):
        resolve_inside(tmp_path, "../outside.txt")
