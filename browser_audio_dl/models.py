"""Core data models and filename formatting utilities."""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import os
import re
from typing import Any
import urllib.parse


@dataclass
class DetectedMedia:
    """Represents a live or buffered audio stream detected in a browser tab."""

    url: str
    filename: str
    category: str = "audio"
    playing: bool = False
    role: str = "media_element"
    is_hls: bool = False
    volume: float | None = None
    current_time: float | None = None
    duration: float | None = None
    player_title: str | None = None
    page_url: str | None = None
    page_title: str | None = None


@dataclass
class TrackItem:
    """Represents an individual downloadable audio track within a collection or catalog."""

    order: int
    track_id: str
    title: str
    audio_url: str
    raw_filename: str
    subtitle: str | None = None
    section: str | None = None
    speaker: str | None = None
    description: str | None = None
    length_seconds: int | None = None
    hls_url: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_str(self) -> str:
        if self.length_seconds is None:
            return "  --:--"
        mins, secs = divmod(int(self.length_seconds), 60)
        return f"{mins:4d}:{secs:02d}"


@dataclass
class CollectionBundle:
    """Represents an ordered album, playlist, pack, or multi-part audio series."""

    kind: str
    collection_id: str
    title: str
    items: list[TrackItem]
    slug: str | None = None
    speakers: list[str] = field(default_factory=list)
    description: str | None = None
    cover_url: str | None = None


def extract_filename(url: str, fallback: str = "audio.bin") -> str:
    parsed = urllib.parse.urlparse(url)
    name = os.path.basename(parsed.path)
    return urllib.parse.unquote(name) or fallback


def format_bytes(num_bytes: int | None) -> str:
    if num_bytes is None:
        return "unknown size"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def strip_html(raw: str | None) -> str | None:
    if not raw:
        return None
    txt = re.sub(r"<[^>]+>", "", raw)
    return html.unescape(txt).strip() or None


def sanitize_filename(name: str, max_len: int = 110) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " - ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-_")
    return (cleaned[:max_len].rstrip(" .-_")) or "untitled"


def format_item_filename(
    item: TrackItem,
    total_count: int,
    raw_filenames: bool = False,
    numbered: bool = True,
) -> str:
    if raw_filenames:
        if not numbered:
            return sanitize_filename(item.raw_filename)
        width = max(2, len(str(total_count)))
        return f"{item.order:0{width}d}_{sanitize_filename(item.raw_filename)}"

    ext = os.path.splitext(item.raw_filename)[1] or ".m4a"
    base = sanitize_filename(item.title)
    if item.subtitle:
        base = sanitize_filename(f"{item.title} - {item.subtitle}")

    if not numbered:
        return f"{base}{ext}"

    width = max(2, len(str(total_count)))
    if item.section:
        day_match = re.search(r"\bDay\s+(\d+)\b", item.section, re.IGNORECASE)
        if day_match:
            sec_prefix = f"Day {int(day_match.group(1)):02d}"
        else:
            sec_prefix = sanitize_filename(item.section, max_len=40)
        return f"{item.order:0{width}d} - {sec_prefix} - {base}{ext}"
    return f"{item.order:0{width}d} - {base}{ext}"


def format_bundle_folder(bundle: CollectionBundle) -> str:
    speaker_suffix = f" ({', '.join(bundle.speakers)})" if bundle.speakers else ""
    prefix = f"{bundle.collection_id} - " if bundle.collection_id else ""
    return sanitize_filename(f"{prefix}{bundle.title}{speaker_suffix}")
