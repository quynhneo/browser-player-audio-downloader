"""Concurrent progressive HTTP and unencrypted HLS (.m3u8) audio downloader."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
import json
from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any
import urllib.parse
import urllib.request

from .models import (
    CollectionBundle,
    TrackItem,
    format_bundle_folder,
    format_bytes,
    format_item_filename,
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) BrowserPlayerAudioDownloader/1.0"
)

_print_lock = threading.Lock()


def safe_print(msg: str) -> None:
    with _print_lock:
        print(msg, flush=True)


def download_url_to_file(
    url: str,
    dest_path: Path,
    overwrite: bool = False,
    timeout: float = 90.0,
    label: str | None = None,
    referer: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[str, Path, int]:
    """Download a progressive HTTP audio URL atomically to `dest_path`.

    Verifies existing files against `HEAD` `Content-Length` to skip complete downloads,
    and writes through a `.part` temporary file so interrupted transfers never leave
    corrupt audio files.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tag = label or dest_path.name

    headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
    if referer:
        headers["Referer"] = referer
    if extra_headers:
        headers.update(extra_headers)

    if dest_path.exists() and not overwrite:
        existing_size = dest_path.stat().st_size
        if existing_size > 0:
            try:
                head_req = urllib.request.Request(url, headers=headers, method="HEAD")
                with urllib.request.urlopen(head_req, timeout=15.0) as head_resp:
                    cl = head_resp.headers.get("Content-Length")
                    if cl and int(cl) == existing_size:
                        safe_print(f"  [skip] {tag} already complete ({format_bytes(existing_size)})")
                        return ("skipped", dest_path, existing_size)
            except Exception:
                pass

    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    req = urllib.request.Request(url, headers=headers, method="GET")

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        expected = resp.headers.get("Content-Length")
        expected_bytes = int(expected) if expected and expected.isdigit() else None
        safe_print(f"  [down] {tag} ({format_bytes(expected_bytes)}) -> {dest_path}")

        total = 0
        with open(part_path, "wb") as out_f:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out_f.write(chunk)
                total += len(chunk)

    if expected_bytes is not None and total != expected_bytes:
        part_path.unlink(missing_ok=True)
        raise IOError(
            f"Incomplete download for {url}: got {total} bytes, expected {expected_bytes} bytes"
        )

    part_path.replace(dest_path)
    safe_print(f"  [done] {tag} saved ({format_bytes(total)})")
    return ("downloaded", dest_path, total)


def _fetch_text(url: str, headers: dict[str, str], timeout: float = 30.0) -> str:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def download_hls_m3u8(
    m3u8_url: str,
    dest_path: Path,
    overwrite: bool = False,
    timeout: float = 60.0,
    label: str | None = None,
    referer: str | None = None,
) -> tuple[str, Path, int]:
    """Download an unencrypted HLS (.m3u8) audio stream.

    Uses `ffmpeg` (`-c copy`) when installed on PATH for clean container remuxing;
    falls back to pure-Python playlist parsing and `.ts`/`.aac` segment concatenation
    when `ffmpeg` is not installed.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tag = label or dest_path.name

    if dest_path.exists() and not overwrite and dest_path.stat().st_size > 0:
        sz = dest_path.stat().st_size
        safe_print(f"  [skip] {tag} already exists ({format_bytes(sz)})")
        return ("skipped", dest_path, sz)

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        out_path = dest_path if dest_path.suffix.lower() not in (".m3u8", "") else dest_path.with_suffix(".m4a")
        part_path = out_path.with_suffix(".part" + out_path.suffix)
        cmd = [ffmpeg_bin, "-y", "-loglevel", "error"]
        if referer:
            cmd.extend(["-headers", f"Referer: {referer}\r\n"])
        cmd.extend(["-i", m3u8_url, "-vn", "-c", "copy", str(part_path)])
        safe_print(f"  [hls ] {tag} (via ffmpeg) -> {out_path}")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            part_path.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg HLS download failed: {res.stderr.strip()}")
        part_path.replace(out_path)
        sz = out_path.stat().st_size
        safe_print(f"  [done] {tag} saved ({format_bytes(sz)})")
        return ("downloaded", out_path, sz)

    # Pure-Python fallback for unencrypted HLS playlists
    headers = {"User-Agent": DEFAULT_USER_AGENT}
    if referer:
        headers["Referer"] = referer

    playlist_url = m3u8_url
    text = _fetch_text(playlist_url, headers, timeout=timeout)

    # If master playlist, select the highest-bandwidth variant stream
    if "#EXT-X-STREAM-INF" in text:
        best_bw = -1
        best_uri = None
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if ln.startswith("#EXT-X-STREAM-INF"):
                bw = 0
                for attr in ln.split(":", 1)[-1].split(","):
                    if attr.strip().startswith("BANDWIDTH="):
                        try:
                            bw = int(attr.split("=", 1)[1])
                        except ValueError:
                            bw = 0
                if idx + 1 < len(lines) and not lines[idx + 1].startswith("#"):
                    if bw >= best_bw:
                        best_bw = bw
                        best_uri = lines[idx + 1]
        if not best_uri:
            raise RuntimeError("Could not resolve variant stream in master .m3u8 playlist.")
        playlist_url = urllib.parse.urljoin(playlist_url, best_uri)
        text = _fetch_text(playlist_url, headers, timeout=timeout)

    if "#EXT-X-KEY" in text and "METHOD=NONE" not in text:
        raise RuntimeError("Encrypted HLS stream (#EXT-X-KEY) is not supported.")

    segments = [
        urllib.parse.urljoin(playlist_url, ln.strip())
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not segments:
        raise RuntimeError("No media segments found in .m3u8 playlist.")

    out_path = dest_path.with_suffix(".ts") if dest_path.suffix.lower() in (".m3u8", "") else dest_path
    part_path = out_path.with_suffix(out_path.suffix + ".part")
    safe_print(f"  [hls ] {tag} ({len(segments)} segments, pure-Python) -> {out_path}")

    total = 0
    with open(part_path, "wb") as out_f:
        for seg_url in segments:
            req = urllib.request.Request(seg_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                out_f.write(data)
                total += len(data)

    part_path.replace(out_path)
    safe_print(f"  [done] {tag} saved ({format_bytes(total)})")
    return ("downloaded", out_path, total)


def download_media_url(
    url: str,
    dest_path: Path,
    overwrite: bool = False,
    timeout: float = 90.0,
    label: str | None = None,
    referer: str | None = None,
) -> tuple[str, Path, int]:
    """Dispatch to HLS (.m3u8) or progressive HTTP downloader based on URL."""
    path_lower = urllib.parse.urlparse(url).path.lower()
    if path_lower.endswith(".m3u8"):
        return download_hls_m3u8(
            url,
            dest_path,
            overwrite=overwrite,
            timeout=timeout,
            label=label,
            referer=referer,
        )
    return download_url_to_file(
        url,
        dest_path,
        overwrite=overwrite,
        timeout=timeout,
        label=label,
        referer=referer,
    )


def download_collection(
    bundle: CollectionBundle,
    base_output_dir: Path,
    workers: int = 4,
    overwrite: bool = False,
    include_cover: bool = True,
    raw_filenames: bool = False,
    flat: bool = False,
    selected_orders: set[int] | None = None,
    referer: str | None = None,
) -> tuple[int, int, int, Path]:
    """Download all (or selected) tracks in a `CollectionBundle` concurrently and write `manifest.json`."""
    items_to_dl: list[TrackItem] = (
        [it for it in bundle.items if it.order in selected_orders]
        if selected_orders
        else list(bundle.items)
    )
    if not items_to_dl:
        raise ValueError("No tracks matched selection filter.")

    bundle_dir = base_output_dir if flat else (base_output_dir / format_bundle_folder(bundle))
    bundle_dir.mkdir(parents=True, exist_ok=True)

    speaker_txt = f" — {', '.join(bundle.speakers)}" if bundle.speakers else ""
    print(f"Collection:  {bundle.title} ({bundle.collection_id}){speaker_txt}")
    print(f"Destination: {bundle_dir}")
    print(f"Downloading {len(items_to_dl)} of {len(bundle.items)} track(s)...\n")

    if include_cover and bundle.cover_url:
        try:
            download_url_to_file(
                bundle.cover_url,
                bundle_dir / "cover.jpg",
                overwrite=overwrite,
                label="cover.jpg",
                referer=referer,
            )
        except Exception as exc:
            safe_print(f"  [warn] Could not download cover image: {exc}")

    downloaded = 0
    skipped = 0
    failed = 0
    results_by_order: dict[int, dict[str, Any]] = {}
    total_count = len(bundle.items)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        fut_map = {}
        for it in items_to_dl:
            fname = format_item_filename(it, total_count, raw_filenames=raw_filenames)
            dest = bundle_dir / fname
            fut = pool.submit(
                download_media_url,
                it.audio_url,
                dest,
                overwrite,
                120.0,
                fname,
                referer,
            )
            fut_map[fut] = it

        for fut in as_completed(fut_map):
            it = fut_map[fut]
            try:
                status, saved_path, size_bytes = fut.result()
                if status == "downloaded":
                    downloaded += 1
                else:
                    skipped += 1
                meta = asdict(it)
                meta["local_filename"] = saved_path.name
                meta["size_bytes"] = size_bytes
                results_by_order[it.order] = meta
            except Exception as exc:
                failed += 1
                safe_print(f"  [FAIL] #{it.order:02d} {it.title}: {exc}")

    manifest_path = bundle_dir / "manifest.json"
    existing_tracks: dict[int, dict[str, Any]] = {}
    if manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            for t in prev.get("tracks") or []:
                if isinstance(t, dict) and isinstance(t.get("order"), int):
                    existing_tracks[t["order"]] = t
        except Exception:
            pass
    existing_tracks.update(results_by_order)

    manifest_data = {
        "kind": bundle.kind,
        "id": bundle.collection_id,
        "slug": bundle.slug,
        "title": bundle.title,
        "speakers": bundle.speakers,
        "description": bundle.description,
        "cover_url": bundle.cover_url,
        "total_tracks": len(bundle.items),
        "tracks": [existing_tracks[k] for k in sorted(existing_tracks)],
    }
    manifest_path.write_text(
        json.dumps(manifest_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    total_bytes = sum(t.get("size_bytes", 0) for t in manifest_data["tracks"])
    print(
        f"\nCompleted: {downloaded} downloaded, {skipped} already complete, {failed} failed "
        f"({format_bytes(total_bytes)} across {len(manifest_data['tracks'])} saved track(s))."
        f"\nManifest:  {manifest_path}"
    )
    return (downloaded, skipped, failed, manifest_path)
