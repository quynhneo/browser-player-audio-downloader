# Browser Player Audio Downloader

[![CI](https://github.com/quynhneo/browser-player-audio-downloader/actions/workflows/ci.yml/badge.svg)](https://github.com/quynhneo/browser-player-audio-downloader/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/browser-player-audio-downloader.svg)](https://pypi.org/project/browser-player-audio-downloader/)
[![PyPI downloads](https://img.shields.io/pypi/dm/browser-player-audio-downloader.svg)](https://pypi.org/project/browser-player-audio-downloader/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)

A **zero-dependency** Python 3.9+ toolkit, Chrome DevTools Protocol (CDP) live audio inspector, Manifest V3 Chrome extension, and userscript for detecting and downloading unencrypted progressive HTTP audio (`.mp3`, `.m4a`, `.wav`, `.ogg`, `.flac`, `.aac`) and HLS (`.m3u8`) streams from browser-based web audio players.

---

## Choose Your Mode

| Mode | Best For | Install |
|---|---|---|
| **Python CDP CLI** (`browser_audio_dl.py`) | Batch downloads, continuous watch mode, HLS `.m3u8` capture, custom site adapters | Zero deps (`python3` 3.9+) |
| **Chrome Extension** (`chrome-extension/`) | 1-click download button & auto-download toggle directly inside Chrome | Load unpacked in `chrome://extensions` |
| **Userscript** (`userscript/`) | Quick drop-in via Tampermonkey / Violentmonkey or DevTools Console | Paste or install `.user.js` |

---

## Features

- **Zero External Python Dependencies:** Pure Python 3.9+ standard library—includes a built-in RFC 6455 WebSocket client (`MinimalWebSocket`) and Chrome DevTools Protocol bridge (`CDPClient`) that connects directly via Chrome's `DevToolsActivePort`.
- **Live Browser Capture & Watch Mode:** Inspect open Chrome tabs to detect active `<audio>` elements, off-DOM `new Audio()` instances, and `PerformanceResourceTiming` audio/HLS streams—or continuously watch tabs and auto-download tracks as they play.
- **Concurrent Atomic Downloader Engine:** Thread-pooled batch downloading (`download_collection`), `HEAD` `Content-Length` resume/skip checks, `.part` atomic file writes, optional `ffmpeg` or pure-Python `.m3u8` HLS downloading, and incremental `manifest.json` generation.
- **Pluggable Site-Adapter API (`MediaProvider`):** Downstream projects can subclass `MediaProvider` (and extend the MV3 browser extension via `window.__BROWSER_AUDIO_ADAPTER__`) without modifying core code.
- **Manifest V3 Chrome Extension & Userscript:** Real-time floating audio detector with 1-click download and an `Auto-download audio when played` toggle.

---

## Quick Start (Python CLI)

Enable remote debugging in Google Chrome (144+) at `chrome://inspect/#remote-debugging`, then run:

```bash
# Inspect all open Chrome tabs for active/loaded audio streams
python3 browser_audio_dl.py current

# Filter to a specific site and immediately download the active audio stream
python3 browser_audio_dl.py capture --url-filter example.com -o ./downloads

# Continuously watch Chrome and auto-download every new audio track when played
python3 browser_audio_dl.py watch -o ./downloads

# Download a direct progressive audio URL or unencrypted .m3u8 HLS stream
python3 browser_audio_dl.py url "https://example.com/audio/track.m4a" -o ./downloads
```

*(Or install directly from PyPI via `pip install browser-player-audio-downloader` or `pipx install browser-player-audio-downloader` and run `browser-audio-dl ...`.)*

---

## Python Library & Custom Adapter API

Downstream tools can use `browser_audio_dl` as a library or pass `--provider path/to/adapter.py`:

```python
from pathlib import Path
from browser_audio_dl import (
    CollectionBundle,
    MediaProvider,
    TrackItem,
    download_collection,
    extract_cookie_from_chrome,
)

bundle = CollectionBundle(
    kind="playlist",
    collection_id="PL01",
    title="Ambient Sessions",
    speakers=["Artist Name"],
    items=[
        TrackItem(
            order=1,
            track_id="t1",
            title="Morning Rain",
            audio_url="https://example.com/rain.wav",
            raw_filename="rain.wav",
            length_seconds=180,
        )
    ],
)
download_collection(bundle, Path("./downloads"), workers=4)
```

---

## Chrome Extension (`chrome-extension/`)

1. Open `chrome://extensions` in Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the `chrome-extension/` folder.
3. Visit any webpage playing HTML5 `<audio>`—a floating widget appears automatically with a **`⬇ Download`** button and an **`Auto-download audio when played`** toggle.

## Userscript / DevTools Console Snippet (`userscript/`)

Install `userscript/browser-player-audio-downloader.user.js` in **Tampermonkey** / **Violentmonkey**, or paste its contents into Chrome DevTools Console on any web audio player.

---

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## Scope

Designed for personal offline playback and inspection of unencrypted progressive HTTP audio and standard unencrypted HLS streams. Encrypted DRM/EME streams are not supported.

## License

[MIT](LICENSE)
