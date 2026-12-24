// Generic isolated content script for Browser Player Audio Downloader.
// Mounts the floating downloader widget lazily once audio activity (or a registered
// site adapter in `window.__BROWSER_AUDIO_ADAPTER__`) activates on the page.

(() => {
  if (document.getElementById("bpad-downloader-root")) return;

  const adapter = window.__BROWSER_AUDIO_ADAPTER__ || null;

  let mounted = false;
  let activeTrack = null;
  let autoDownload = false;
  let minimized = false;
  const autoDownloadedUrls = new Set();

  let root, elDot, elStatus, elDlBtn, elAutoChk, elToast, elBody, elMinBtn;
  let elExtraBtn, elExtraDrawer, elSlotTop;

  function extractFilename(url) {
    try {
      const u = new URL(url);
      const segs = u.pathname.split("/").filter(Boolean);
      return decodeURIComponent(segs[segs.length - 1] || "audio.mp3");
    } catch {
      return "audio.mp3";
    }
  }

  function formatDuration(sec) {
    if (!Number.isFinite(sec) || sec <= 0) return "";
    const total = Math.round(sec);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function getPlayerTitle() {
    if (adapter?.getPlayerTitle) {
      const t = adapter.getPlayerTitle();
      if (t) return t;
    }
    return navigator.mediaSession?.metadata?.title || null;
  }

  function acceptDetection(detail) {
    if (!detail?.url) return false;
    if (adapter?.acceptUrl) return Boolean(adapter.acceptUrl(detail.url, detail));
    return true;
  }

  function classifyTrack(detail) {
    const filename = extractFilename(detail.url);
    const category = adapter?.inferCategory
      ? adapter.inferCategory(detail.url, detail)
      : location.hostname.replace(/^www\./, "") || "audio";
    const isPreview = adapter?.isPreview ? Boolean(adapter.isPreview(detail)) : false;
    return { ...detail, filename, category, isPreview };
  }

  function showToast(text, isError = false) {
    if (!elToast) return;
    elToast.textContent = text;
    elToast.dataset.error = isError ? "1" : "0";
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => {
      if (elToast) elToast.textContent = "";
    }, 4500);
  }

  function triggerDownload(url, folder, filename, savePath) {
    const fname = filename || extractFilename(url);
    showToast(`Downloading ${fname}...`);
    chrome.runtime.sendMessage(
      {
        type: "DOWNLOAD_AUDIO",
        url,
        folder,
        filename: fname,
        savePath,
        pageUrl: location.href,
      },
      (res) => {
        if (chrome.runtime.lastError || !res?.ok) {
          showToast(
            `Download error: ${chrome.runtime.lastError?.message || res?.error || "failed"}`,
            true
          );
        } else {
          showToast(`Saved ${res.savePath}`);
        }
      }
    );
  }

  function ensureMounted() {
    if (mounted || !document.body) return;
    mounted = true;

    const widgetTitle = adapter?.widgetTitle || "Browser Audio Downloader";
    root = document.createElement("div");
    root.id = "bpad-downloader-root";
    root.innerHTML = `
      <div class="bpad-card">
        <div class="bpad-header">
          <span class="bpad-dot" id="bpad-dot"></span>
          <span class="bpad-title">${widgetTitle}</span>
          <button class="bpad-icon-btn" id="bpad-extra-btn" hidden></button>
          <button class="bpad-icon-btn" id="bpad-min-btn" title="Minimize">–</button>
        </div>
        <div class="bpad-body" id="bpad-body">
          <div id="bpad-slot-top" hidden></div>
          <div class="bpad-status" id="bpad-status">
            Waiting for audio stream...
          </div>
          <div class="bpad-actions">
            <button class="bpad-dl-btn" id="bpad-dl-btn" disabled>⬇ Download Active Audio</button>
          </div>
          <label class="bpad-auto-row">
            <input type="checkbox" id="bpad-auto-chk" />
            <span>Auto-download audio when played</span>
          </label>
          <div class="bpad-toast" id="bpad-toast"></div>
          <div class="bpad-drawer" id="bpad-extra-drawer" hidden></div>
        </div>
      </div>
    `;
    document.body.appendChild(root);

    elDot = root.querySelector("#bpad-dot");
    elStatus = root.querySelector("#bpad-status");
    elDlBtn = root.querySelector("#bpad-dl-btn");
    elAutoChk = root.querySelector("#bpad-auto-chk");
    elToast = root.querySelector("#bpad-toast");
    elBody = root.querySelector("#bpad-body");
    elMinBtn = root.querySelector("#bpad-min-btn");
    elExtraBtn = root.querySelector("#bpad-extra-btn");
    elExtraDrawer = root.querySelector("#bpad-extra-drawer");
    elSlotTop = root.querySelector("#bpad-slot-top");

    chrome.storage?.local?.get(["bpadAutoDownload"], (res) => {
      autoDownload = Boolean(res?.bpadAutoDownload);
      elAutoChk.checked = autoDownload;
    });

    elAutoChk.addEventListener("change", () => {
      autoDownload = elAutoChk.checked;
      chrome.storage?.local?.set({ bpadAutoDownload: autoDownload });
      if (autoDownload && activeTrack && !activeTrack.paused) {
        maybeAutoDownload(activeTrack);
      }
    });

    elMinBtn.addEventListener("click", () => {
      minimized = !minimized;
      elBody.hidden = minimized;
      elMinBtn.textContent = minimized ? "+" : "–";
    });

    elDlBtn.addEventListener("click", () => {
      if (!activeTrack) return;
      const savePath = adapter?.buildSavePath ? adapter.buildSavePath(activeTrack) : undefined;
      triggerDownload(activeTrack.url, activeTrack.category, activeTrack.filename, savePath);
    });

    if (adapter?.initUi) {
      adapter.initUi({
        slotTop: elSlotTop,
        extraBtn: elExtraBtn,
        extraDrawer: elExtraDrawer,
        showToast,
        triggerDownload,
        formatDuration,
        extractFilename,
      });
    }
  }

  function maybeAutoDownload(track) {
    if (!autoDownload || !track || track.isPreview) return;
    if (autoDownloadedUrls.has(track.url)) return;
    autoDownloadedUrls.add(track.url);
    const savePath = adapter?.buildSavePath ? adapter.buildSavePath(track) : undefined;
    triggerDownload(track.url, track.category, track.filename, savePath);
  }

  function renderActiveState() {
    if (!mounted) return;
    const playerTitle = getPlayerTitle();
    if (!activeTrack) {
      elDot.dataset.playing = "0";
      elDlBtn.disabled = true;
      elDlBtn.textContent = "⬇ Download Active Audio";
      elStatus.textContent = playerTitle
        ? `Player open (${playerTitle}) — play audio to capture stream.`
        : adapter?.idleText || "Play audio in the page to detect its stream URL.";
      return;
    }

    const playing = !activeTrack.paused;
    elDot.dataset.playing = playing ? "1" : "0";
    elDlBtn.disabled = false;
    elDlBtn.textContent = `⬇ Download ${activeTrack.filename}`;

    const dur = formatDuration(activeTrack.duration);
    const stateLabel = playing ? "PLAYING" : activeTrack.isPreview ? "Preview" : "Loaded";
    const prefix = playerTitle ? `${playerTitle} · ` : "";

    elStatus.innerHTML = "";
    const line1 = document.createElement("div");
    line1.className = "bpad-track-line";
    line1.textContent = `${stateLabel}: ${activeTrack.filename} (${activeTrack.category}${
      dur ? " · " + dur : ""
    })`;
    const line2 = document.createElement("div");
    line2.className = "bpad-sub-line";
    line2.textContent = `${prefix}${activeTrack.url.replace(/^https?:\/\//, "").slice(0, 48)}…`;
    elStatus.append(line1, line2);
  }

  function updateTrack(rawDetail) {
    if (!acceptDetection(rawDetail)) return;
    ensureMounted();
    const track = classifyTrack(rawDetail);
    if (track.isPreview && activeTrack && !activeTrack.isPreview && !activeTrack.paused) {
      return;
    }
    activeTrack = track;
    renderActiveState();
    if ((track.event === "play" || track.event === "playing") && !track.paused) {
      maybeAutoDownload(activeTrack);
    }
  }

  if (adapter?.alwaysMount) {
    ensureMounted();
    renderActiveState();
  }

  window.addEventListener("__browser_player_audio__", (e) => {
    updateTrack(e.detail);
  });

  setInterval(() => {
    if (adapter?.onTick && mounted) adapter.onTick();

    const mediaEls = Array.from(document.querySelectorAll("audio"));
    const matching = mediaEls.filter((a) => {
      const s = a.currentSrc || a.src || "";
      return s.startsWith("http") && acceptDetection({ url: s, tagName: "audio" });
    });
    if (matching.length > 0) {
      const best =
        matching.find((a) => !a.paused && !(a.loop && a.autoplay)) ||
        matching.find((a) => !a.paused) ||
        matching[0];
      updateTrack({
        url: best.currentSrc || best.src,
        event: best.paused ? "poll" : "playing",
        paused: best.paused,
        loop: best.loop,
        autoplay: best.hasAttribute("autoplay"),
        volume: best.volume,
        currentTime: best.currentTime,
        duration: best.duration,
        tagName: "audio",
      });
    } else if (mounted) {
      renderActiveState();
    }
  }, 1200);
})();
