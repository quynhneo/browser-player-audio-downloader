"""Zero-dependency smoke tests for browser_audio_dl."""

from __future__ import annotations

import subprocess
import sys
import unittest

import browser_audio_dl
from browser_audio_dl import (
    CollectionBundle,
    TrackItem,
    format_bytes,
    sanitize_filename,
    strip_html,
)


class SmokeTests(unittest.TestCase):
    def test_public_exports_and_version(self) -> None:
        self.assertTrue(hasattr(browser_audio_dl, "__version__"))
        for symbol in browser_audio_dl.__all__:
            self.assertTrue(hasattr(browser_audio_dl, symbol), f"Missing {symbol}")

    def test_text_and_filename_helpers(self) -> None:
        self.assertEqual(strip_html("<p>Hello <b>World</b></p>"), "Hello World")
        cleaned = sanitize_filename("Track 01: Rain / Thunder?")
        self.assertNotIn("/", cleaned)
        self.assertIn("Track 01", cleaned)
        self.assertIn("KB", format_bytes(2048))

    def test_bundle_models(self) -> None:
        item = TrackItem(
            order=1,
            track_id="t1",
            title="Morning Rain",
            audio_url="https://example.com/rain.mp3",
            raw_filename="rain.mp3",
            length_seconds=120,
        )
        bundle = CollectionBundle(
            kind="playlist",
            collection_id="pl1",
            title="Ambient",
            speakers=["Artist"],
            items=[item],
        )
        self.assertEqual(len(bundle.items), 1)
        self.assertEqual(bundle.items[0].title, "Morning Rain")

    def test_cli_help(self) -> None:
        res = subprocess.run(
            [sys.executable, "browser_audio_dl.py", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn("current", res.stdout)


if __name__ == "__main__":
    unittest.main()
