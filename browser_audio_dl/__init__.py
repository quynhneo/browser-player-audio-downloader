"""Zero-dependency browser audio inspection and downloading toolkit."""

from __future__ import annotations

from .cdp import (
    CDPClient,
    CDPConnectionError,
    MinimalWebSocket,
    default_devtools_port_files,
    extract_cookie_from_chrome,
    inspect_browser_tabs,
    resolve_chrome_ws_url,
)
from .downloader import (
    download_collection,
    download_hls_m3u8,
    download_media_url,
    download_url_to_file,
    safe_print,
)
from .models import (
    CollectionBundle,
    DetectedMedia,
    TrackItem,
    extract_filename,
    format_bundle_folder,
    format_bytes,
    format_item_filename,
    sanitize_filename,
    strip_html,
)
from .providers import GenericBrowserProvider, MediaProvider

__version__ = "1.0.0"

__all__ = [
    "CDPClient",
    "CDPConnectionError",
    "CollectionBundle",
    "DetectedMedia",
    "GenericBrowserProvider",
    "MediaProvider",
    "MinimalWebSocket",
    "TrackItem",
    "default_devtools_port_files",
    "download_collection",
    "download_hls_m3u8",
    "download_media_url",
    "download_url_to_file",
    "extract_cookie_from_chrome",
    "extract_filename",
    "format_bundle_folder",
    "format_bytes",
    "format_item_filename",
    "inspect_browser_tabs",
    "resolve_chrome_ws_url",
    "safe_print",
    "sanitize_filename",
    "strip_html",
]
