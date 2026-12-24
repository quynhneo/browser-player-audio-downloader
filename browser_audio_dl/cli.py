"""Command-line interface for inspecting and downloading audio from browser players."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
import time
import urllib.error

from .cdp import CDPClient, CDPConnectionError, inspect_browser_tabs, resolve_chrome_ws_url
from .downloader import download_media_url
from .models import extract_filename, sanitize_filename
from .providers import GenericBrowserProvider, MediaProvider


def load_provider(provider_spec: str | None) -> MediaProvider:
    """Load a custom `MediaProvider` from `path/to/module.py[:ClassName]` or default generic."""
    if not provider_spec:
        return GenericBrowserProvider()

    mod_path_str, _, cls_name = provider_spec.partition(":")
    mod_path = Path(mod_path_str).expanduser().resolve()
    if not mod_path.is_file():
        raise ValueError(f"Provider module file not found: {mod_path}")

    spec = importlib.util.spec_from_file_location("custom_audio_provider", str(mod_path))
    if not spec or not spec.loader:
        raise ValueError(f"Unable to load provider spec from {mod_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if cls_name:
        cls = getattr(module, cls_name)
        return cls()

    if hasattr(module, "get_provider"):
        return module.get_provider()

    for attr in vars(module).values():
        if isinstance(attr, type) and issubclass(attr, MediaProvider) and attr is not MediaProvider:
            return attr()

    raise ValueError(f"No MediaProvider subclass found in {mod_path}")


def cmd_current(args: argparse.Namespace) -> int:
    provider = load_provider(args.provider)
    url_filter = args.url_filter if args.url_filter is not None else provider.default_url_filter

    ws_url = resolve_chrome_ws_url(args.ws_url, args.port, args.profile_dir)
    print("Connecting to Chrome (click 'Allow' in Chrome if prompted)...", flush=True)
    cdp = CDPClient(ws_url)
    try:
        tabs = inspect_browser_tabs(cdp, url_filter=url_filter, inspect_js=provider.inspect_tab_js)
    finally:
        cdp.close()

    if args.json:
        print(json.dumps(tabs, indent=2))
        return 0

    if not tabs:
        msg = f" matching '{url_filter}'" if url_filter else ""
        print(f"No open browser tabs{msg} found in Chrome.")
        return 1

    for idx, tab in enumerate(tabs, 1):
        title = tab.get("mediaSessionTitle") or tab.get("dialogLabel") or tab.get("pageTitle") or ""
        print(f"\n[Tab {idx}] {tab.get('pageUrl')}")
        if title:
            print(f"  Title: {title}")
        dom_media = tab.get("domMedia") or tab.get("domAudios") or []
        if not dom_media:
            print("  DOM media elements: none mounted")
        for m in dom_media:
            state = "PLAYING" if not m.get("paused") else "paused"
            vol = int(round((m.get("volume") or 0) * 100))
            pos = m.get("currentTime")
            dur = m.get("duration")
            dur_txt = f"{pos}s / {dur}s" if dur else f"{pos}s"
            role = m.get("role") or m.get("tagName") or "media"
            print(f"  - [{role}] {state} | vol={vol}% | {dur_txt}\n    {m.get('src')}")

    candidates = provider.extract_detected_media(tabs)
    if not candidates:
        print("\nNo downloadable audio stream detected in open tabs.")
        return 1

    top = candidates[0]
    status_str = "currently PLAYING" if top.playing else f"detected ({top.role})"
    print(f"\nTop detected audio stream ({status_str}):")
    print(f"  File: {top.category}/{top.filename}")
    print(f"  URL:  {top.url}")

    if args.download:
        out_dir = Path(args.output).expanduser().resolve()
        dest = (
            out_dir / sanitize_filename(top.filename)
            if args.flat
            else out_dir / sanitize_filename(top.category) / sanitize_filename(top.filename)
        )
        download_media_url(
            top.url,
            dest,
            overwrite=args.overwrite,
            label=f"{top.category}/{top.filename}",
            referer=top.page_url,
        )
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    provider = load_provider(args.provider)
    url_filter = args.url_filter if args.url_filter is not None else provider.default_url_filter

    ws_url = resolve_chrome_ws_url(args.ws_url, args.port, args.profile_dir)
    out_dir = Path(args.output).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    print("Connecting to Chrome (click 'Allow' in Chrome if prompted)...", flush=True)
    cdp = CDPClient(ws_url)
    seen_downloaded: set[str] = set()

    scope = f"tabs matching '{url_filter}'" if url_filter else "all open browser tabs"
    print(
        f"Watching {scope} every {args.interval:.1f}s (saving to {out_dir}). Press Ctrl+C to stop.\n",
        flush=True,
    )
    try:
        while True:
            tabs = inspect_browser_tabs(cdp, url_filter=url_filter, inspect_js=provider.inspect_tab_js)
            candidates = provider.extract_detected_media(tabs)
            for item in candidates:
                if args.playing_only and not item.playing:
                    continue
                if item.url in seen_downloaded:
                    continue
                seen_downloaded.add(item.url)
                ctx = item.player_title or item.page_title or item.page_url or "browser"
                state = "PLAYING" if item.playing else item.role
                print(f"[{time.strftime('%H:%M:%S')}] Detected {item.filename} ({state} on '{ctx}')")
                dest = (
                    out_dir / sanitize_filename(item.filename)
                    if args.flat
                    else out_dir / sanitize_filename(item.category) / sanitize_filename(item.filename)
                )
                try:
                    download_media_url(
                        item.url,
                        dest,
                        overwrite=args.overwrite,
                        label=f"{item.category}/{item.filename}",
                        referer=item.page_url,
                    )
                except Exception as exc:
                    print(f"  [FAIL] {exc}", file=sys.stderr)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped watching.")
        return 0
    finally:
        cdp.close()


def cmd_url(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).expanduser().resolve()
    fname = args.filename or extract_filename(args.url, fallback="audio.m4a")
    dest = out_dir / sanitize_filename(fname)
    download_media_url(
        args.url,
        dest,
        overwrite=args.overwrite,
        label=dest.name,
        referer=args.referer,
    )
    return 0


def add_cdp_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-f",
        "--url-filter",
        default=None,
        help="Only inspect tabs whose URL contains this substring.",
    )
    p.add_argument(
        "--provider",
        help="Optional path to a custom MediaProvider Python module (`path/to/provider.py[:Class]`).",
    )
    p.add_argument("--ws-url", help="Explicit Chrome CDP WebSocket URL.")
    p.add_argument("--port", type=int, help="Explicit Chrome remote debugging port.")
    p.add_argument("--profile-dir", help="Chrome profile directory containing DevToolsActivePort.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="browser-audio-dl",
        description="Inspect and download audio streams from browser-based web players via Chrome CDP.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for name, default_dl, help_txt in (
        ("current", False, "Inspect open Chrome tabs for active/loaded audio streams."),
        ("capture", True, "Detect and immediately download the top active audio stream in Chrome."),
    ):
        p_cur = sub.add_parser(name, help=help_txt)
        p_cur.add_argument(
            "--download",
            action="store_true",
            default=default_dl,
            help="Download the top detected audio stream.",
        )
        p_cur.add_argument("-o", "--output", default="./downloads", help="Output directory.")
        p_cur.add_argument("--flat", action="store_true", help="Save directly into output directory.")
        p_cur.add_argument("--overwrite", action="store_true", help="Overwrite existing files.")
        p_cur.add_argument("--json", action="store_true", help="Print raw JSON tab inspection data.")
        add_cdp_args(p_cur)
        p_cur.set_defaults(func=cmd_current)

    p_watch = sub.add_parser(
        "watch",
        help="Continuously watch Chrome tabs and auto-download audio streams when played.",
    )
    p_watch.add_argument("-o", "--output", default="./downloads", help="Output directory.")
    p_watch.add_argument("--interval", type=float, default=2.0, help="Poll interval in seconds.")
    p_watch.add_argument(
        "--all-loaded",
        dest="playing_only",
        action="store_false",
        default=True,
        help="Download preloaded/paused audio elements too (default: only actively playing).",
    )
    p_watch.add_argument("--flat", action="store_true", help="Save directly into output directory.")
    p_watch.add_argument("--overwrite", action="store_true", help="Overwrite existing files.")
    add_cdp_args(p_watch)
    p_watch.set_defaults(func=cmd_watch)

    p_url = sub.add_parser("url", help="Download a direct progressive audio or .m3u8 HLS URL.")
    p_url.add_argument("url", help="Audio file or .m3u8 playlist URL.")
    p_url.add_argument("-o", "--output", default="./downloads", help="Output directory.")
    p_url.add_argument("-n", "--filename", help="Custom output filename.")
    p_url.add_argument("--referer", help="Optional HTTP Referer header.")
    p_url.add_argument("--overwrite", action="store_true", help="Overwrite existing file.")
    p_url.set_defaults(func=cmd_url)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CDPConnectionError as exc:
        print(f"Chrome connection error: {exc}", file=sys.stderr)
        return 2
    except (urllib.error.URLError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
