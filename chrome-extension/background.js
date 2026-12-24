// Generic MV3 Service Worker for Browser Player Audio Downloader.
// Handles cross-origin audio downloads via `chrome.downloads` and delegates
// custom message types to optional site-adapter handlers registered in
// `self.__BROWSER_AUDIO_BG_HANDLERS__`.

self.__BROWSER_AUDIO_BG_HANDLERS__ = self.__BROWSER_AUDIO_BG_HANDLERS__ || {};

function sanitizePart(str) {
  return (
    String(str || "untitled")
      .replace(/[\\/:*?"<>|\r\n\t]+/g, " - ")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^[.\-_]+|[.\-_]+$/g, "")
      .slice(0, 110) || "untitled"
  );
}

function extractFilename(url) {
  try {
    const u = new URL(url);
    const parts = u.pathname.split("/").filter(Boolean);
    return decodeURIComponent(parts[parts.length - 1] || "audio-stream.mp3");
  } catch {
    return "audio-stream.mp3";
  }
}

function hostFolderFromUrl(url) {
  try {
    return sanitizePart(new URL(url).hostname.replace(/^www\./, ""));
  } catch {
    return "captured";
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;

  if (msg.type === "DOWNLOAD_AUDIO") {
    const url = msg.url;
    const folder = sanitizePart(msg.folder || hostFolderFromUrl(msg.pageUrl || url));
    const filename = sanitizePart(msg.filename || extractFilename(url));
    const savePath = msg.savePath || `browser-audio/${folder}/${filename}`;

    chrome.downloads.download(
      {
        url,
        filename: savePath,
        conflictAction: "uniquify",
        saveAs: Boolean(msg.saveAs),
      },
      (downloadId) => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, error: chrome.runtime.lastError.message });
        } else {
          sendResponse({ ok: true, downloadId, savePath });
        }
      }
    );
    return true;
  }

  const customHandler = self.__BROWSER_AUDIO_BG_HANDLERS__[msg.type];
  if (typeof customHandler === "function") {
    return customHandler(msg, sender, sendResponse);
  }

  return false;
});
