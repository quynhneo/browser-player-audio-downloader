"""Pluggable provider interface and default site-agnostic browser audio provider."""

from __future__ import annotations

from typing import Any

from .cdp import GENERIC_INSPECT_TAB_JS
from .models import CollectionBundle, DetectedMedia, extract_filename


class MediaProvider:
    """Base adapter interface for site-specific or generic browser audio inspection."""

    name: str = "generic"
    default_url_filter: str = ""
    inspect_tab_js: str = GENERIC_INSPECT_TAB_JS

    def extract_detected_media(self, tab_states: list[dict[str, Any]]) -> list[DetectedMedia]:
        """Convert raw CDP tab inspection dicts into prioritized `DetectedMedia` items."""
        raise NotImplementedError

    def resolve_collection(self, target: str, **kwargs: Any) -> CollectionBundle:
        """Optional hook for adapters that resolve playlist/album/pack URLs via API."""
        raise NotImplementedError(
            f"Provider '{self.name}' does not support resolving collection target '{target}'."
        )


class GenericBrowserProvider(MediaProvider):
    """Default site-agnostic provider that detects progressive HTTP and HLS (.m3u8) audio."""

    name = "generic"
    default_url_filter = ""
    inspect_tab_js = GENERIC_INSPECT_TAB_JS

    def extract_detected_media(self, tab_states: list[dict[str, Any]]) -> list[DetectedMedia]:
        found: list[DetectedMedia] = []
        seen_urls: set[str] = set()

        # Pass 1: actively playing <audio>/<video> elements with direct HTTP(S) URLs
        # Pass 2: paused/loaded <audio>/<video> elements with direct HTTP(S) URLs
        for only_playing in (True, False):
            for tab in tab_states:
                player_title = tab.get("mediaSessionTitle") or tab.get("dialogLabel")
                page_url = tab.get("pageUrl")
                page_title = tab.get("pageTitle")
                for el in tab.get("domMedia") or []:
                    src = el.get("src") or ""
                    if not src.startswith(("http://", "https://")):
                        continue
                    is_playing = not el.get("paused", True)
                    if only_playing and not is_playing:
                        continue
                    if src in seen_urls:
                        continue
                    seen_urls.add(src)
                    fname = extract_filename(src, fallback="stream.mp3")
                    found.append(
                        DetectedMedia(
                            url=src,
                            filename=fname,
                            category=el.get("tagName") or "audio",
                            playing=is_playing,
                            role="dom_media",
                            is_hls=fname.lower().endswith(".m3u8"),
                            volume=el.get("volume"),
                            current_time=el.get("currentTime"),
                            duration=el.get("duration"),
                            player_title=player_title,
                            page_url=page_url,
                            page_title=page_title,
                        )
                    )

        # Pass 3: off-DOM Audio() instances captured by extension page_hook.js
        for tab in tab_states:
            player_title = tab.get("mediaSessionTitle") or tab.get("dialogLabel")
            page_url = tab.get("pageUrl")
            page_title = tab.get("pageTitle")
            for h in tab.get("hookMedia") or []:
                src = h.get("url") or ""
                if not src.startswith(("http://", "https://")) or src in seen_urls:
                    continue
                seen_urls.add(src)
                fname = extract_filename(src, fallback="stream.mp3")
                found.append(
                    DetectedMedia(
                        url=src,
                        filename=fname,
                        category="audio",
                        playing=not h.get("paused", True),
                        role="hook_audio",
                        is_hls=fname.lower().endswith(".m3u8"),
                        volume=h.get("volume"),
                        current_time=h.get("currentTime"),
                        duration=h.get("duration"),
                        player_title=player_title,
                        page_url=page_url,
                        page_title=page_title,
                    )
                )

        # Pass 4: PerformanceResourceTiming audio/HLS streams (catches MSE `blob:` players!)
        for tab in tab_states:
            player_title = tab.get("mediaSessionTitle") or tab.get("dialogLabel")
            page_url = tab.get("pageUrl")
            page_title = tab.get("pageTitle")
            has_playing_blob = any(
                (el.get("src") or "").startswith("blob:") and not el.get("paused", True)
                for el in (tab.get("domMedia") or [])
            )
            for url in reversed(tab.get("recentMediaResources") or []):
                if not url.startswith(("http://", "https://")) or url in seen_urls:
                    continue
                seen_urls.add(url)
                fname = extract_filename(url, fallback="stream.m3u8")
                is_hls = ".m3u8" in url.lower()
                found.append(
                    DetectedMedia(
                        url=url,
                        filename=fname,
                        category="hls" if is_hls else "audio",
                        playing=has_playing_blob,
                        role="network_resource",
                        is_hls=is_hls,
                        player_title=player_title,
                        page_url=page_url,
                        page_title=page_title,
                    )
                )

        return found
