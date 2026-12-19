from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_SNOWFLAKE_RE = re.compile(r"^\d{17,20}$")
_UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_URL_RE = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
_TRAILING_URL_PUNCTUATION = ".,;:!?"


def is_snowflake(value: str) -> bool:
    return bool(_SNOWFLAKE_RE.match(value.strip()))


def is_allowed_dm(
    *,
    author_id: int | str,
    allowed_user_id: int | str,
    is_bot: bool,
    guild_id: int | str | None,
) -> bool:
    """Only one human, only in a DM, never in a server channel."""
    return (
        not is_bot
        and guild_id is None
        and str(author_id) == str(allowed_user_id)
    )


def chunk_text(text: str, limit: int = 1900) -> list[str]:
    """Split text for Discord's 2000-character message limit."""
    if limit < 100:
        raise ValueError("limit too small")
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def safe_filename(name: str, fallback: str = "attachment") -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", Path(name).name).strip("._")
    return (cleaned or fallback)[:120]


def resolve_inside(base_dir: str | Path, candidate: str | Path) -> Path:
    """Resolve candidate and refuse anything outside base_dir."""
    base = Path(base_dir).resolve()
    path = Path(candidate)
    if not path.is_absolute():
        path = base / path
    resolved = path.resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError(f"path escapes allowed directory: {candidate}")
    return resolved


def _trim_url(url: str) -> str:
    """Trim sentence punctuation and unmatched closing brackets from a URL."""
    while url and url[-1] in _TRAILING_URL_PUNCTUATION:
        url = url[:-1]
    pairs = {")": "(", "]": "[", "}": "{"}
    while url and url[-1] in pairs and url.count(url[-1]) > url.count(pairs[url[-1]]):
        url = url[:-1]
        while url and url[-1] in _TRAILING_URL_PUNCTUATION:
            url = url[:-1]
    return url


def extract_links(text: str, limit: int = 10) -> list[dict[str, Any]]:
    """Extract HTTP(S) links for the Muse worker's browser tools.

    Discord itself never opens these links. The bridge only records them in a
    structured field so the Muse worker can decide whether to read the page,
    use its live browser, take a screenshot, or refuse an unsafe destination.
    URLs containing embedded credentials are flagged, never silently used.
    """
    links: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _URL_RE.finditer(text or ""):
        url = _trim_url(match.group(0))
        if not url or url in seen:
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            continue
        seen.add(url)
        links.append(
            {
                "url": url,
                "host": parsed.hostname.lower(),
                "has_embedded_credentials": bool(parsed.username or parsed.password),
            }
        )
        if len(links) >= limit:
            break
    return links


def normalize_link_task(content: str) -> tuple[str, str | None]:
    """Normalize `!cek <url> [instruction]` into a Muse browser task.

    Returns (task_text, error_reply). Ordinary messages return unchanged with
    no error. A link command without a usable link returns a usage reply.
    """
    text = (content or "").strip()
    lowered = text.lower()
    for prefix in ("!cek", "/cek", "!link", "/link"):
        if lowered == prefix or lowered.startswith(prefix + " "):
            rest = text[len(prefix) :].strip()
            links = extract_links(rest)
            if not links:
                return text, "Pakai `!cek <link>` ya, Bro. Contoh: `!cek https://example.com`"
            if any(link["has_embedded_credentials"] for link in links):
                return text, (
                    "Link itu mengandung username/password di URL, jadi tidak gue "
                    "masukkan antrean. Kirim link bersih tanpa kredensial ya, Bro."
                )
            instruction = rest
            for link in links:
                instruction = instruction.replace(link["url"], "").strip()
            task = "Cek link ini pakai browser Muse: " + ", ".join(
                link["url"] for link in links
            )
            if instruction:
                task += f"\nInstruksi tambahan: {instruction}"
            return task, None
    return text, None
