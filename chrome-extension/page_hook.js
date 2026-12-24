// Generic MAIN-world media hook (`run_at: document_start`).
// Intercepts `HTMLMediaElement.prototype.play`, `window.Audio`, DOM `<audio>` tags,
// and `PerformanceObserver` resource loads to surface active web player audio URLs.

(() => {
  if (window.__BROWSER_AUDIO_HOOK_INSTALLED__) return;
  window.__BROWSER_AUDIO_HOOK_INSTALLED__ = true;
  window.__BROWSER_AUDIO_HISTORY__ = [];

  const AUDIO_EXT_RE = /\.(mp3|m4a|wav|ogg|opus|flac|aac|m3u8)(\?|$)/i;
  const trackedElements = new Set();

  function isCandidateAudioUrl(url, fromAudioElement = false) {
    if (typeof url !== "string" || !url.startsWith("http")) return false;
    if (fromAudioElement) return true;
    return AUDIO_EXT_RE.test(url);
  }

  function emitDetection(detail) {
    if (!detail || !isCandidateAudioUrl(detail.url, detail.fromAudioElement)) return;
    const entry = {
      url: detail.url,
      event: detail.event || "detected",
      paused: detail.paused ?? false,
      loop: detail.loop ?? false,
      autoplay: Boolean(detail.autoplay),
      volume: detail.volume ?? 1,
      currentTime: detail.currentTime ?? 0,
      duration: Number.isFinite(detail.duration) ? detail.duration : null,
      tagName: detail.tagName || "audio",
      timestamp: Date.now(),
    };

    const hist = window.__BROWSER_AUDIO_HISTORY__;
    const existingIdx = hist.findIndex((h) => h.url === entry.url);
    if (existingIdx !== -1) hist.splice(existingIdx, 1);
    hist.unshift(entry);
    if (hist.length > 40) hist.length = 40;

    window.dispatchEvent(new CustomEvent("__browser_player_audio__", { detail: entry }));
  }

  function bindMediaElement(el) {
    if (!(el instanceof HTMLMediaElement) || trackedElements.has(el)) return;
    trackedElements.add(el);
    const isAudioTag = el.tagName.toLowerCase() === "audio";

    const report = (evtName) => {
      const src = el.currentSrc || el.src || "";
      if (!isCandidateAudioUrl(src, isAudioTag)) return;
      emitDetection({
        url: src,
        event: evtName,
        paused: el.paused,
        loop: el.loop,
        autoplay: el.hasAttribute("autoplay"),
        volume: el.volume,
        currentTime: el.currentTime,
        duration: el.duration,
        tagName: el.tagName.toLowerCase(),
        fromAudioElement: isAudioTag,
      });
    };

    for (const evt of ["play", "playing", "pause", "loadedmetadata"]) {
      el.addEventListener(evt, () => report(evt), { passive: true });
    }
    report("bound");
  }

  const origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...args) {
    try {
      bindMediaElement(this);
      const isAudioTag = this.tagName.toLowerCase() === "audio";
      const src = this.currentSrc || this.src || "";
      if (isCandidateAudioUrl(src, isAudioTag)) {
        emitDetection({
          url: src,
          event: "play",
          paused: false,
          loop: this.loop,
          autoplay: this.hasAttribute("autoplay"),
          volume: this.volume,
          currentTime: this.currentTime,
          duration: this.duration,
          tagName: this.tagName.toLowerCase(),
          fromAudioElement: isAudioTag,
        });
      }
    } catch {
      // Never disrupt native playback.
    }
    return origPlay.apply(this, args);
  };

  const OrigAudio = window.Audio;
  if (typeof OrigAudio === "function") {
    const WrappedAudio = function (...args) {
      const audio = new OrigAudio(...args);
      bindMediaElement(audio);
      return audio;
    };
    WrappedAudio.prototype = OrigAudio.prototype;
    Object.setPrototypeOf(WrappedAudio, OrigAudio);
    window.Audio = WrappedAudio;
  }

  if (typeof PerformanceObserver === "function") {
    try {
      const po = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          const it = (entry.initiatorType || "").toLowerCase();
          if (it === "audio" || AUDIO_EXT_RE.test(entry.name || "")) {
            emitDetection({
              url: entry.name,
              event: "network",
              paused: true,
              fromAudioElement: it === "audio",
            });
          }
        }
      });
      po.observe({ type: "resource", buffered: true });
    } catch {
      // Ignore if unsupported
    }
  }

  const scanDom = () => {
    document.querySelectorAll("audio, video").forEach(bindMediaElement);
  };
  if (document.documentElement) {
    new MutationObserver(scanDom).observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }
  window.addEventListener("DOMContentLoaded", scanDom, { once: true });
})();
