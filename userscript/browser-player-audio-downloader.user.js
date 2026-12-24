// ==UserScript==
// @name         Browser Player Audio Downloader
// @namespace    https://github.com/quynhneo/browser-player-audio-downloader
// @version      1.0.0
// @description  Detects active HTML5 <audio> and network audio streams in browser players and adds a 1-click download pill (also works pasted in DevTools Console).
// @match        *://*/*
// @grant        none
// ==/UserScript==

(() => {
  if (document.getElementById("bpad-userscript-pill")) return;

  const AUDIO_EXT_RE = /\.(mp3|m4a|wav|ogg|opus|flac|aac)(\?|$)/i;
  const isAudioUrl = (u, fromAudioTag = false) =>
    typeof u === "string" && u.startsWith("http") && (fromAudioTag || AUDIO_EXT_RE.test(u));

  const getFilename = (url) => {
    try {
      const p = new URL(url).pathname.split("/").filter(Boolean);
      return decodeURIComponent(p[p.length - 1] || "audio-stream.mp3");
    } catch {
      return "audio-stream.mp3";
    }
  };

  let currentUrl = null;
  let downloading = false;
  let pill = null;
  let label = null;
  let btn = null;

  function ensurePill() {
    if (pill || !document.body) return;
    pill = document.createElement("div");
    pill.id = "bpad-userscript-pill";
    Object.assign(pill.style, {
      position: "fixed",
      right: "18px",
      bottom: "18px",
      zIndex: "2147483647",
      background: "rgba(18, 22, 31, 0.95)",
      color: "#f9fafb",
      border: "1px solid rgba(255,255,255,0.16)",
      borderRadius: "10px",
      padding: "9px 12px",
      fontFamily: "-apple-system, BlinkMacSystemFont, sans-serif",
      fontSize: "12px",
      boxShadow: "0 10px 26px rgba(0,0,0,0.45)",
      display: "flex",
      alignItems: "center",
      gap: "10px",
    });

    label = document.createElement("span");
    btn = document.createElement("button");
    Object.assign(btn.style, {
      background: "#3b82f6",
      color: "#fff",
      border: "none",
      borderRadius: "7px",
      padding: "5px 10px",
      fontWeight: "600",
      fontSize: "12px",
      cursor: "pointer",
    });
    btn.addEventListener("click", () => downloadViaBlob(currentUrl));
    pill.append(label, btn);
    document.body.appendChild(pill);
  }

  async function downloadViaBlob(url) {
    if (!url || downloading) return;
    downloading = true;
    const fname = getFilename(url);
    btn.textContent = "Downloading…";
    try {
      // cache: "no-store" prevents reusing a non-CORS cache entry populated by <audio>.
      const resp = await fetch(url, {
        mode: "cors",
        credentials: "omit",
        cache: "no-store",
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const blob = await resp.blob();
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = blobUrl;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 15000);
      btn.textContent = `✓ Saved ${fname}`;
    } catch {
      window.open(url, "_blank", "noopener");
      btn.textContent = `↗ Opened ${fname}`;
    } finally {
      downloading = false;
      setTimeout(() => {
        if (currentUrl && btn) btn.textContent = `⬇ ${getFilename(currentUrl)}`;
      }, 2500);
    }
  }

  function setDetected(url, playing) {
    ensurePill();
    if (!pill) return;
    currentUrl = url;
    const fname = getFilename(url);
    label.textContent = `${playing ? "🎵 Playing" : "🎵 Loaded"}: ${fname}`;
    if (!downloading) btn.textContent = `⬇ ${fname}`;
  }

  const origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...args) {
    const src = this.currentSrc || this.src || "";
    if (isAudioUrl(src, this.tagName.toLowerCase() === "audio")) {
      setDetected(src, true);
    }
    return origPlay.apply(this, args);
  };

  setInterval(() => {
    const audios = Array.from(document.querySelectorAll("audio")).filter((a) =>
      isAudioUrl(a.currentSrc || a.src || "", true)
    );
    if (!audios.length) return;
    const active = audios.find((a) => !a.paused) || audios[0];
    setDetected(active.currentSrc || active.src, !active.paused);
  }, 1200);
})();
