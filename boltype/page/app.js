(function () {
  'use strict';

  // ---------------- TEST BRIDGE (browser standalone only, no sample data) ----------------
  if (!window.chrome || !window.chrome.webview) {
    const listeners = [];
    window.sent = [];
    window.chrome = {
      webview: {
        postMessage(msg) {
          window.sent.push(msg);
        },
        addEventListener(type, fn) {
          if (type === 'message' && typeof fn === 'function') listeners.push(fn);
        }
      }
    };
    window.receive = function (data) {
      for (let i = 0; i < listeners.length; i++) {
        listeners[i]({ data });
      }
    };
  }

  function send(payload) {
    try {
      window.chrome.webview.postMessage(payload);
    } catch (_) {
      // ignore if host disconnected
    }
  }

  function act(name, extra) {
    send(Object.assign({ do: name }, extra || {}));
  }

  // ---------------- CONSTANTS & STATE ----------------
  const PAGES = [
    { id: 'home',     name: 'Home',     bg: '#F6F3EC', fg: '#16181D', dark: false, sheetText: '#16181D', neutral: true },
    { id: 'today',    name: 'Today',    bg: '#173B8F', fg: '#F6F3EC', dark: true,  sheetText: '#F6F3EC', neutral: false },
    { id: 'meetings', name: 'Meetings', bg: '#114B32', fg: '#F6F3EC', dark: true,  sheetText: '#F6F3EC', neutral: false },
    { id: 'notes',    name: 'Notes',    bg: '#F2C94C', fg: '#16181D', dark: false, sheetText: '#16181D', neutral: false },
    { id: 'words',    name: 'My words', bg: '#F6F3EC', fg: '#16181D', dark: false, sheetBg: '#F04E23', sheetText: '#16181D', neutral: true },
    { id: 'style',    name: 'Style',    bg: '#9B1C1C', fg: '#F6F3EC', dark: true,  sheetText: '#F6F3EC', neutral: false },
    { id: 'insights', name: 'Insights', bg: '#F6F3EC', fg: '#16181D', dark: false, sheetText: '#16181D', neutral: true },
    { id: 'settings', name: 'Settings', bg: '#16181D', fg: '#F6F3EC', dark: true,  sheetText: '#F6F3EC', neutral: true }
  ];

  const PAGE_ID_TO_IDX = {};
  PAGES.forEach((p, i) => { PAGE_ID_TO_IDX[p.id] = i; });

  const reducedMotionMQ = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
  const darkSchemeMQ = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : { matches: false };

  function prefersReduced() {
    return !!(reducedMotionMQ && reducedMotionMQ.matches);
  }

  // Empty initial state (populated strictly from app messages)
  const state = {
    phase: 'idle',
    seconds: 0,
    mode: '',
    modes: [],
    canRetry: false,
    update: false,
    version: '',
    place: '',
    key: '',
    recordingKey: false,
    history: [],
    keepHistory: true,
    today: '',
    meetings: [],
    folders: [],
    thinking: false,
    meeting: null,
    recordingMeeting: null,
    meetingOptions: { canAsk: false, telegram: false, drive: false, voice: '', voiceKnown: false, folder: '' },
    notes: [],
    noteTalking: false,
    words: { names: [], corrections: [], snippets: [], apart: [], noticed: [], learned: [] },
    styles: {},
    styleChoices: [],
    styleApps: [],
    styleKinds: [],
    styleApart: [],
    rewrites: [],
    numbers: null,
    settings: {},
    lists: { keys: [], mics: [], languages: [], hasServer: false },
    shortcuts: [],
    fixedKeys: [],
    privacy: '',
    credits: [],
    drive: { connected: false, text: '' },
    mic: { testing: false, text: '' }
  };

  // UI view state
  let currentPage = 0;
  let menuOpen = false;
  let speakOpen = false;
  let speakRequestedFromPage = false;
  let awaitingNewEntry = false;
  let prevTopEntryId = null;
  let prevPhase = 'idle';
  let liveWords = '';
  let currentLevel = 0;
  let speakStartedAt = 0; // timestamp ms anchored from state.seconds
  let speakTimerInt = null;
  let meetingTimerInt = null;
  let meetingStartedAt = 0;
  let micDecayTimer = null;

  // Undo buffers (hold exact objects returned by app)
  let lastDeletedEntry = null;
  let lastDeletedNote = null;

  // Home UI state
  let homeCorrectMode = false;
  let homeSelectedWordIdx = -1;
  let homeFullEditOpen = false;
  let homeRetryOpen = false;
  let homeRenderedText = null;
  let statusTimers = {};

  // Today UI state
  let todayViewMode = 'clock'; // 'clock' | 'list'
  let todaySelectedDay = '';
  let todaySelectedId = null;
  let todayListLimit = 40;
  let todayCorrectOpen = false;
  let todayRetryOpen = false;
  let todayListRetryId = null;
  let clockRotation = 0;
  let isDraggingClock = false;
  let dragLastY = 0;
  let dragMoved = false;

  // Meetings UI state
  let activeMeetingTab = 'summary';
  let meetingFolderValue = '';
  let meetingSearchQuery = '';
  let meetingSearchTimer = null;
  let meetingOptionsOpen = false;
  let meetingRenameTarget = null; // { id, old }
  let meetingFolderBarOpen = false;
  let meetingAgainOpen = false;
  let meetingAskOpen = false;
  let missChoicesOpen = false;
  let missSheetOpen = false;
  let lastMeetingId = null;

  // Notes UI state
  let activeNoteId = null;
  let lastThrownNoteId = null;
  let noteEditorOpen = false;
  let noteSearchQuery = '';
  let awaitingNewNote = false;
  let awaitingNewNoteForTalk = false;
  let prevNoteIds = new Set();

  // My words UI state
  let activeWordsTab = 'names';
  let editingWordRow = null; // { kind, index }

  // Insights UI state
  let activeRingDay = '';

  // Active rAF handles so we can stop them all on hide
  const rafIds = {
    menu: null,
    speakFlood: null,
    speakRings: null,
    inkLine: null,
    clock: null,
    wave: null,
    look: null,
    noteInk: null,
    flyBurst: null
  };

  function cancelAllRafs() {
    Object.keys(rafIds).forEach((k) => {
      if (rafIds[k] !== null) {
        cancelAnimationFrame(rafIds[k]);
        rafIds[k] = null;
      }
    });
  }

  // Autosave manager (700ms debounce + flush on leave)
  const autosavers = {};

  function scheduleAutosave(key, fn) {
    if (autosavers[key]) clearTimeout(autosavers[key].timer);
    autosavers[key] = {
      fn,
      timer: setTimeout(() => {
        const entry = autosavers[key];
        delete autosavers[key];
        if (entry) entry.fn();
      }, 700)
    };
  }

  function flushAutosave(key) {
    const entry = autosavers[key];
    if (!entry) return false;
    clearTimeout(entry.timer);
    delete autosavers[key];
    entry.fn();
    return true;
  }

  function flushAllAutosaves() {
    Object.keys(autosavers).forEach(flushAutosave);
  }

  function hasPendingAutosave(key) {
    return !!autosavers[key];
  }

  // ---------------- DOM HELPERS ----------------
  function $(id) {
    return document.getElementById(id);
  }

  function clearEl(el) {
    while (el && el.firstChild) el.removeChild(el.firstChild);
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatClock(totalSeconds) {
    const s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
    const mm = String(Math.floor(s / 60)).padStart(2, '0');
    const ss = String(s % 60).padStart(2, '0');
    return mm + ':' + ss;
  }

  function niceDay(iso) {
    if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso || '';
    if (state.today && iso === state.today) return 'Today';
    const parts = iso.split('-').map(Number);
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    if (state.today && /^\d{4}-\d{2}-\d{2}$/.test(state.today)) {
      const tp = state.today.split('-').map(Number);
      const t = new Date(tp[0], tp[1] - 1, tp[2]);
      const diff = Math.round((t - d) / 86400000);
      if (diff === 1) return 'Yesterday';
    }
    try {
      return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
    } catch (_) {
      return iso;
    }
  }

  function shortDay(iso) {
    if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso || '';
    const parts = iso.split('-').map(Number);
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    try {
      return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' });
    } catch (_) {
      return iso.slice(5);
    }
  }

  function normAngle(a) {
    let res = a % (Math.PI * 2);
    if (res > Math.PI) res -= Math.PI * 2;
    if (res < -Math.PI) res += Math.PI * 2;
    return res;
  }

  function entryAngle(entry, idx, count) {
    if (entry && typeof entry.time === 'string' && /^\d{2}:\d{2}/.test(entry.time)) {
      const hh = Number(entry.time.slice(0, 2));
      const mm = Number(entry.time.slice(3, 5));
      if (!Number.isNaN(hh) && !Number.isNaN(mm)) {
        const dayFrac = (hh * 60 + mm) / 1440;
        return dayFrac * Math.PI * 2 - Math.PI / 2;
      }
    }
    return count > 0 ? (idx / count) * Math.PI * 2 - Math.PI / 2 : 0;
  }

  function stableRot(id) {
    const s = String(id || '');
    let h = 0;
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
    return ((Math.abs(h) % 5) - 2) * 1.4;
  }

  function setStatus(elNode, text, timerRefName) {
    if (!elNode) return;
    elNode.textContent = text || '';
    const key = timerRefName || 'default';
    if (statusTimers[key]) {
      clearTimeout(statusTimers[key]);
      delete statusTimers[key];
    }
    if (!text) return;
    statusTimers[key] = setTimeout(() => {
      if (elNode.textContent === text) elNode.textContent = '';
      delete statusTimers[key];
    }, 2400);
  }

  function splitNoteText(fullText) {
    const text = String(fullText || '');
    const nl = text.indexOf('\n');
    if (nl === -1) return { title: text, body: '' };
    return { title: text.slice(0, nl), body: text.slice(nl + 1) };
  }

  function joinNoteText(title, body) {
    const t = String(title || '').replace(/\r?\n/g, ' ');
    const b = String(body || '');
    return b ? (t + '\n' + b) : t;
  }

  // ---------------- THEME & COLORS ----------------
  function effectiveDark() {
    const theme = state.settings && state.settings.theme;
    if (theme === 'dark') return true;
    if (theme === 'light') return false;
    return !!darkSchemeMQ.matches;
  }

  function pageColors(idx) {
    const p = PAGES[idx] || PAGES[0];
    if (p.id === 'settings') {
      return effectiveDark() ? { bg: '#16181D', fg: '#F6F3EC', dark: true } : { bg: '#F6F3EC', fg: '#16181D', dark: false };
    }
    return { bg: p.bg, fg: p.fg, dark: p.dark };
  }

  const app = $('app');
  const bottomBar = $('bottomBar');
  const btnMenu = $('btnMenu');
  const btnSpeak = $('btnSpeak');
  const btnToday = $('btnToday');

  function syncBarColor() {
    bottomBar.classList.toggle('overlay-active', menuOpen || speakOpen);
    if (menuOpen) {
      bottomBar.style.color = '#F6F3EC';
    } else if (speakOpen) {
      bottomBar.style.color = '#16181D';
    } else {
      bottomBar.style.color = pageColors(currentPage).fg;
    }
  }

  function applyPagePalette() {
    const c = pageColors(currentPage);
    app.style.setProperty('--bg', c.bg);
    app.style.setProperty('--fg', c.fg);
    app.style.setProperty('--scroll-thumb', c.dark ? 'rgba(246, 243, 236, 0.35)' : 'rgba(22, 24, 29, 0.35)');
    app.style.setProperty('--scroll-thumb-hover', c.dark ? 'rgba(246, 243, 236, 0.55)' : 'rgba(22, 24, 29, 0.55)');
    document.body.style.background = c.bg;
    document.body.style.color = c.fg;
    const settingsPage = $('page-settings');
    if (settingsPage) {
      settingsPage.classList.toggle('is-light', !effectiveDark());
    }
    syncBarColor();
  }

  // ---------------- TOAST (CALM MESSAGE BAR) ----------------
  const calmToast = $('calmToast');
  const calmToastText = $('calmToastText');
  const calmToastAction = $('calmToastAction');
  const calmToastBtn = $('calmToastBtn');
  let toastActionFn = null;
  let toastAutoTimer = null;

  function hideToast() {
    calmToast.hidden = true;
    toastActionFn = null;
    if (toastAutoTimer) {
      clearTimeout(toastAutoTimer);
      toastAutoTimer = null;
    }
  }

  function showToast(msg, opts) {
    const o = opts || {};
    calmToastText.textContent = String(msg || '');
    calmToast.classList.toggle('is-good', !o.bad);
    toastActionFn = typeof o.onAction === 'function' ? o.onAction : null;
    if (toastActionFn && o.actionLabel) {
      calmToastAction.textContent = o.actionLabel;
      calmToastAction.hidden = false;
    } else {
      calmToastAction.hidden = true;
    }
    calmToast.hidden = false;
    if (toastAutoTimer) clearTimeout(toastAutoTimer);
    if (!o.bad && !toastActionFn) {
      toastAutoTimer = setTimeout(hideToast, 4500);
    }
  }

  calmToastBtn.addEventListener('click', hideToast);
  calmToastAction.addEventListener('click', () => {
    const fn = toastActionFn;
    hideToast();
    if (fn) fn();
  });

  // ---------------- IN-PAGE CONFIRMATION SHEET ----------------
  const confirmOverlay = $('confirmOverlay');
  const confirmTitle = $('confirmTitle');
  const confirmMessage = $('confirmMessage');
  const btnConfirmYes = $('btnConfirmYes');
  const btnConfirmNo = $('btnConfirmNo');
  let confirmCallback = null;
  let confirmCancelCallback = null;
  let confirmReturnFocus = null;

  function openConfirm(title, message, yesLabel, onYes, onNo) {
    confirmReturnFocus = document.activeElement;
    confirmTitle.textContent = title;
    confirmMessage.textContent = message;
    btnConfirmYes.textContent = yesLabel || 'Yes';
    confirmCallback = onYes;
    confirmCancelCallback = onNo || null;
    confirmOverlay.hidden = false;
    btnConfirmNo.focus();
  }

  function closeConfirm(accepted) {
    if (confirmOverlay.hidden) return;
    confirmOverlay.hidden = true;
    const yesFn = confirmCallback;
    const noFn = confirmCancelCallback;
    const ret = confirmReturnFocus;
    confirmCallback = null;
    confirmCancelCallback = null;
    confirmReturnFocus = null;
    if (accepted && typeof yesFn === 'function') yesFn();
    else if (!accepted && typeof noFn === 'function') noFn();
    if (ret && typeof ret.focus === 'function' && document.body.contains(ret)) ret.focus();
  }

  btnConfirmYes.addEventListener('click', () => closeConfirm(true));
  btnConfirmNo.addEventListener('click', () => closeConfirm(false));

  // ---------------- NAVIGATION & MENU FAN ----------------
  const menuOverlay = $('menuOverlay');
  const menuInkCanvas = $('menuInkCanvas');
  const fanDeck = $('fanDeck');
  const sheetGrow = $('sheetGrow');

  function buildFanSheets() {
    clearEl(fanDeck);
    PAGES.forEach((p, i) => {
      const sheet = el('button', 'fan-sheet');
      sheet.type = 'button';
      sheet.dataset.pageIdx = String(i);
      const rot = (i - 3.5) * 2.3;
      const lift = Math.abs(i - 3.5) * 5;
      sheet.style.background = p.sheetBg || p.bg;
      sheet.style.color = p.sheetText;
      sheet.style.transform = 'rotate(' + rot + 'deg) translateY(' + lift + 'px)';
      sheet.appendChild(el('span', 'fan-sheet-num', '0' + (i + 1)));
      sheet.appendChild(el('span', 'fan-sheet-name', p.name));
      sheet.addEventListener('click', () => {
        if (i === currentPage) {
          closeMenu();
          return;
        }
        const targetBg = pageColors(i).bg;
        if (!prefersReduced() && !document.hidden) {
          sheetGrow.style.background = targetBg;
          sheetGrow.classList.add('active');
          setTimeout(() => sheetGrow.classList.remove('active'), 320);
        }
        closeMenu();
        goToPage(i);
      });
      fanDeck.appendChild(sheet);
    });
    syncFanCurrent();
  }

  function syncFanCurrent() {
    const sheets = fanDeck.querySelectorAll('.fan-sheet');
    sheets.forEach((s, i) => {
      s.classList.toggle('is-current', i === currentPage);
      if (i === currentPage) s.setAttribute('aria-current', 'page');
      else s.removeAttribute('aria-current');
    });
  }

  function runMenuInkDrop() {
    const ctx = menuInkCanvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const w = window.innerWidth;
    const h = window.innerHeight;
    menuInkCanvas.width = Math.max(1, Math.floor(w * dpr));
    menuInkCanvas.height = Math.max(1, Math.floor(h * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    if (prefersReduced() || document.hidden) {
      ctx.fillStyle = '#16181D';
      ctx.fillRect(0, 0, w, h);
      return;
    }

    const rect = btnMenu.getBoundingClientRect();
    const ox = rect.left + rect.width / 2;
    const oy = rect.top + rect.height / 2;
    const maxR = Math.hypot(w, h) * 1.05;
    const t0 = performance.now();

    function step(now) {
      if (!menuOpen || document.hidden) {
        rafIds.menu = null;
        return;
      }
      const p = Math.max(0, Math.min(1, (now - t0) / 360));
      const ease = 1 - Math.pow(1 - p, 3);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = '#16181D';
      ctx.beginPath();
      ctx.arc(ox, oy, 10 + ease * maxR, 0, Math.PI * 2);
      ctx.fill();
      if (p < 1) rafIds.menu = requestAnimationFrame(step);
      else rafIds.menu = null;
    }
    if (rafIds.menu !== null) cancelAnimationFrame(rafIds.menu);
    rafIds.menu = requestAnimationFrame(step);
  }

  function openMenu() {
    menuOpen = true;
    syncFanCurrent();
    menuOverlay.classList.add('open');
    menuOverlay.setAttribute('aria-hidden', 'false');
    btnMenu.textContent = 'Close';
    btnMenu.setAttribute('aria-expanded', 'true');
    syncBarColor();
    runMenuInkDrop();
    const curSheet = fanDeck.querySelectorAll('.fan-sheet')[currentPage];
    if (curSheet) curSheet.focus();
  }

  function closeMenu() {
    if (!menuOpen) return;
    menuOpen = false;
    menuOverlay.classList.remove('open');
    menuOverlay.setAttribute('aria-hidden', 'true');
    btnMenu.textContent = 'Menu';
    btnMenu.setAttribute('aria-expanded', 'false');
    if (rafIds.menu !== null) {
      cancelAnimationFrame(rafIds.menu);
      rafIds.menu = null;
    }
    syncBarColor();
  }

  function goToPage(idx) {
    flushAllAutosaves();
    if (noteEditorOpen && idx !== PAGE_ID_TO_IDX.notes) {
      closeNoteEditor(false);
    }
    currentPage = ((idx % PAGES.length) + PAGES.length) % PAGES.length;
    applyPagePalette();
    syncFanCurrent();
    const pageEls = document.querySelectorAll('.page');
    pageEls.forEach((sec, i) => {
      sec.classList.toggle('active', i === currentPage);
      if (i === currentPage) sec.scrollTop = 0;
    });
    renderCurrentPage();
  }

  btnMenu.addEventListener('click', () => {
    if (menuOpen) closeMenu();
    else openMenu();
  });

  btnToday.addEventListener('click', () => {
    if (menuOpen) closeMenu();
    goToPage(PAGE_ID_TO_IDX.today);
  });

  buildFanSheets();

  // ---------------- SPEAK OVERLAY (STRICTLY FOLLOWS state.phase) ----------------
  const speakOverlay = $('speakOverlay');
  const speakInkCanvas = $('speakInkCanvas');
  const speakLabel = $('speakLabel');
  const speakTimerEl = $('speakTimer');
  const speakLive = $('speakLive');
  const flyBurst = $('flyBurst');

  let speakFloodProgress = 0; // 0 = closed, 1 = open

  function drawSpeakCanvas(radiusOverride) {
    const ctx = speakInkCanvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const w = window.innerWidth;
    const h = window.innerHeight;
    if (speakInkCanvas.width !== Math.floor(w * dpr) || speakInkCanvas.height !== Math.floor(h * dpr)) {
      speakInkCanvas.width = Math.max(1, Math.floor(w * dpr));
      speakInkCanvas.height = Math.max(1, Math.floor(h * dpr));
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const rBtn = btnSpeak.getBoundingClientRect();
    const cx = rBtn.left + rBtn.width / 2;
    const cy = rBtn.top + rBtn.height / 2;
    const maxR = Math.hypot(w, h) * 1.05;
    const r = radiusOverride !== undefined ? radiusOverride : maxR * speakFloodProgress;

    if (r > 0.5) {
      ctx.fillStyle = '#F04E23';
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();
    }

    // Draw subtle ink rings reacting to loudness when flood is open and listening
    if (speakOpen && speakFloodProgress >= 0.99 && (state.phase === 'recording' || state.phase === 'free')) {
      const rx = w * 0.5;
      const ry = h * 0.44;
      const base = Math.min(w, h) * 0.14;
      const lvl = Math.max(0, Math.min(1, currentLevel));
      ctx.strokeStyle = 'rgba(22, 24, 29, 0.22)';
      ctx.lineWidth = 2;
      for (let i = 0; i < 4; i++) {
        const ringR = base + i * 32 + lvl * (28 + i * 16);
        ctx.beginPath();
        ctx.arc(rx, ry, ringR, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
  }

  function animateSpeakFlood(expanding, onDone) {
    if (rafIds.speakFlood !== null) {
      cancelAnimationFrame(rafIds.speakFlood);
      rafIds.speakFlood = null;
    }
    if (prefersReduced() || document.hidden) {
      speakFloodProgress = expanding ? 1 : 0;
      drawSpeakCanvas();
      if (onDone) onDone();
      return;
    }
    const startP = speakFloodProgress;
    const endP = expanding ? 1 : 0;
    const t0 = performance.now();

    function step(now) {
      if (document.hidden) {
        speakFloodProgress = endP;
        rafIds.speakFlood = null;
        if (onDone) onDone();
        return;
      }
      const p = Math.max(0, Math.min(1, (now - t0) / 360));
      const ease = 1 - Math.pow(1 - p, 3);
      speakFloodProgress = startP + (endP - startP) * ease;
      drawSpeakCanvas();
      if (p < 1) {
        rafIds.speakFlood = requestAnimationFrame(step);
      } else {
        rafIds.speakFlood = null;
        if (onDone) onDone();
      }
    }
    rafIds.speakFlood = requestAnimationFrame(step);
  }

  function startSpeakTimer() {
    if (speakTimerInt) clearInterval(speakTimerInt);
    speakTimerEl.textContent = formatClock(state.seconds || 0);
    speakTimerInt = setInterval(() => {
      if (document.hidden) return;
      if (state.phase === 'recording' || state.phase === 'free') {
        speakTimerEl.textContent = formatClock((Date.now() - speakStartedAt) / 1000);
      }
    }, 500);
  }

  function stopSpeakTimer() {
    if (speakTimerInt) {
      clearInterval(speakTimerInt);
      speakTimerInt = null;
    }
  }

  function syncSpeakUI() {
    const phase = state.phase || 'idle';
    const isListening = phase === 'recording' || phase === 'free';
    const isWorking = phase === 'working';

    // Bottom bar Speak button strictly follows phase
    btnSpeak.classList.toggle('is-listening', isListening);
    btnSpeak.classList.toggle('is-working', isWorking);
    btnSpeak.setAttribute('aria-pressed', String(isListening));
    btnSpeak.setAttribute('aria-busy', String(isWorking));
    btnSpeak.disabled = isWorking;
    btnSpeak.textContent = isListening ? 'Stop' : isWorking ? 'Writing…' : 'Speak';

    // Anchor timer when entering recording/free or receiving updated seconds
    if (isListening) {
      if (prevPhase !== 'recording' && prevPhase !== 'free') {
        speakStartedAt = Date.now() - (Number(state.seconds) || 0) * 1000;
        startSpeakTimer();
      }
    } else {
      stopSpeakTimer();
    }

    // Overlay only opens when Speak was pressed in the page
    const shouldShowOverlay = speakRequestedFromPage && (isListening || isWorking);
    if (shouldShowOverlay && !speakOpen) {
      if (menuOpen) closeMenu();
      speakOpen = true;
      speakOverlay.classList.add('open');
      speakOverlay.setAttribute('aria-hidden', 'false');
      syncBarColor();
      animateSpeakFlood(true);
    } else if (!shouldShowOverlay && speakOpen) {
      speakOpen = false;
      animateSpeakFlood(false, () => {
        speakOverlay.classList.remove('open');
        speakOverlay.setAttribute('aria-hidden', 'true');
        syncBarColor();
      });
    }

    if (speakOpen) {
      speakLabel.textContent = isWorking ? 'Writing…' : phase === 'free' ? 'Listening (hands-free)' : 'Listening';
      $('btnSpeakDone').disabled = isWorking;
      $('btnSpeakCancel').disabled = isWorking;
      speakLive.textContent = liveWords;
    }

    // If we just finished a dictation started from page, show newest entry on Home with ink line
    const topId = state.history && state.history[0] ? state.history[0].id : null;
    if (phase === 'idle' || phase === 'note') {
      if (awaitingNewEntry && topId !== null && topId !== prevTopEntryId) {
        awaitingNewEntry = false;
        speakRequestedFromPage = false;
        goToPage(PAGE_ID_TO_IDX.home);
        playInkLine();
        launchFlyBurst();
      } else if (prevPhase === 'working' || prevPhase === 'recording' || prevPhase === 'free') {
        speakRequestedFromPage = false;
        awaitingNewEntry = false;
      }
    }
    prevTopEntryId = topId;
    prevPhase = phase;
  }

  function launchFlyBurst() {
    if (prefersReduced() || document.hidden) return;
    const ctx = flyBurst.getContext('2d');
    ctx.clearRect(0, 0, 48, 48);
    ctx.strokeStyle = '#16181D';
    ctx.lineWidth = 2.4;
    ctx.lineCap = 'round';
    for (let r = 0; r < 10; r++) {
      const a = (r / 10) * Math.PI * 2;
      const len = 10 + (r % 3) * 5;
      ctx.beginPath();
      ctx.moveTo(24 + Math.cos(a) * 3, 24 + Math.sin(a) * 3);
      ctx.lineTo(24 + Math.cos(a) * len, 24 + Math.sin(a) * len);
      ctx.stroke();
    }

    const rSpeak = btnSpeak.getBoundingClientRect();
    const rToday = btnToday.getBoundingClientRect();
    const startX = rSpeak.left + rSpeak.width / 2 - 18;
    const startY = rSpeak.top + rSpeak.height / 2 - 18;
    const endX = rToday.left + rToday.width / 2 - 18;
    const endY = rToday.top + rToday.height / 2 - 18;
    flyBurst.style.opacity = '1';
    const t0 = performance.now();

    function step(now) {
      if (document.hidden) {
        flyBurst.style.opacity = '0';
        rafIds.flyBurst = null;
        return;
      }
      const p = Math.min(1, (now - t0) / 480);
      const ease = 1 - Math.pow(1 - p, 3);
      const x = startX + (endX - startX) * ease;
      const y = startY + (endY - startY) * ease - Math.sin(p * Math.PI) * 120;
      flyBurst.style.left = x + 'px';
      flyBurst.style.top = y + 'px';
      flyBurst.style.transform = 'scale(' + (1 - p * 0.45) + ') rotate(' + (p * 180) + 'deg)';
      if (p < 1) {
        rafIds.flyBurst = requestAnimationFrame(step);
      } else {
        rafIds.flyBurst = null;
        flyBurst.style.opacity = '0';
      }
    }
    if (rafIds.flyBurst !== null) cancelAnimationFrame(rafIds.flyBurst);
    rafIds.flyBurst = requestAnimationFrame(step);
  }

  btnSpeak.addEventListener('click', () => {
    const phase = state.phase || 'idle';
    if (phase === 'working') return;
    if (phase === 'idle' || phase === 'note') {
      // Outside Notes, blur any focused text field because the app types at the cursor
      const isEditingNote = currentPage === PAGE_ID_TO_IDX.notes && noteEditorOpen;
      if (!isEditingNote) {
        const active = document.activeElement;
        if (active && typeof active.blur === 'function' && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.tagName === 'SELECT' || active.isContentEditable)) {
          active.blur();
        }
      }
      speakRequestedFromPage = true;
      awaitingNewEntry = true;
      liveWords = '';
      speakLive.textContent = '';
    } else if (phase === 'recording' || phase === 'free') {
      awaitingNewEntry = speakRequestedFromPage;
    }
    act('speak');
  });

  $('btnSpeakDone').addEventListener('click', () => {
    if (state.phase === 'working') return;
    awaitingNewEntry = true;
    act('speak');
  });

  $('btnSpeakCancel').addEventListener('click', () => {
    speakRequestedFromPage = false;
    awaitingNewEntry = false;
    act('cancel');
  });

  // ---------------- HOME ----------------
  const inkLineCanvas = $('inkLineCanvas');
  const homeSentenceEl = $('homeSentence');
  const homeModesEl = $('homeModes');
  const homeEntryWrap = $('homeEntryWrap');
  const homeEntryMeta = $('homeEntryMeta');
  const homeEmpty = $('homeEmpty');
  const homeEmptyText = $('homeEmptyText');
  const btnHomeEmpty = $('btnHomeEmpty');
  const correctBar = $('correctBar');
  const correctInput = $('correctInput');
  const homeFullEditBar = $('homeFullEditBar');
  const homeFullEditInput = $('homeFullEditInput');
  const homeRetryBar = $('homeRetryBar');
  const homeRetryChoices = $('homeRetryChoices');
  const homeStatus = $('homeStatus');

  function playInkLine() {
    const ctx = inkLineCanvas.getContext('2d');
    const w = inkLineCanvas.width;
    const h = inkLineCanvas.height;
    const strokeColor = pageColors(0).fg;

    if (prefersReduced() || document.hidden) {
      ctx.clearRect(0, 0, w, h);
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 3.5;
      ctx.lineCap = 'round';
      ctx.beginPath();
      for (let x = 16; x <= w - 40; x += 6) {
        const norm = (x - 16) / (w - 56);
        const y = h / 2 + Math.sin(norm * Math.PI * 3.1) * 18 * (1 - norm * 0.4);
        if (x === 16) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      homeSentenceEl.style.opacity = '1';
      homeSentenceEl.style.transform = 'translateY(0)';
      return;
    }

    const t0 = performance.now();
    homeSentenceEl.style.opacity = '0';
    homeSentenceEl.style.transform = 'translateY(8px)';

    function step(now) {
      if (document.hidden) {
        homeSentenceEl.style.opacity = '1';
        homeSentenceEl.style.transform = 'translateY(0)';
        rafIds.inkLine = null;
        return;
      }
      const p = Math.min(1, (now - t0) / 420);
      ctx.clearRect(0, 0, w, h);
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 3.5;
      ctx.lineCap = 'round';
      ctx.beginPath();
      const maxX = 20 + (w - 60) * p;
      for (let x = 16; x <= maxX; x += 6) {
        const norm = (x - 16) / (w - 56);
        const y = h / 2 + Math.sin(norm * Math.PI * 3.1) * 18 * (1 - norm * 0.4);
        if (x === 16) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      if (p < 1) {
        rafIds.inkLine = requestAnimationFrame(step);
      } else {
        rafIds.inkLine = null;
        homeSentenceEl.style.opacity = '1';
        homeSentenceEl.style.transform = 'translateY(0)';
      }
    }
    if (rafIds.inkLine !== null) cancelAnimationFrame(rafIds.inkLine);
    rafIds.inkLine = requestAnimationFrame(step);
  }

  function renderHomeModes() {
    clearEl(homeModesEl);
    const modes = Array.isArray(state.modes) ? state.modes : [];
    modes.forEach((m) => {
      const btn = el('button', 'mode-btn' + (state.mode === m.id ? ' active' : ''), m.name);
      btn.type = 'button';
      btn.setAttribute('role', 'radio');
      btn.setAttribute('aria-checked', String(state.mode === m.id));
      btn.addEventListener('click', () => act('mode', { id: m.id }));
      homeModesEl.appendChild(btn);
    });
  }

  function renderRetryChoices(container, entryId, onDone) {
    clearEl(container);
    const modes = Array.isArray(state.modes) ? state.modes : [];
    modes.forEach((m) => {
      const b = el('button', 'act-btn compact', m.name);
      b.type = 'button';
      b.addEventListener('click', () => {
        act('retry', { id: entryId, mode: m.id });
        if (onDone) onDone();
      });
      container.appendChild(b);
    });
  }

  function applySentenceSizeClass(node, text) {
    const len = String(text || '').length;
    node.classList.toggle('len-medium', len > 60 && len <= 200);
    node.classList.toggle('len-long', len > 200 && len <= 600);
    node.classList.toggle('len-very-long', len > 600);
  }

  function renderHomeSentence(text, springIdx) {
    clearEl(homeSentenceEl);
    applySentenceSizeClass(homeSentenceEl, text);
    const words = String(text || '').split(/\s+/).filter(Boolean);
    words.forEach((w, i) => {
      const span = el('span', 'word-chip', w);
      if (i === springIdx && !prefersReduced()) {
        span.style.animation = 'wordSpring 300ms cubic-bezier(0.22,1,0.36,1) both';
      }
      span.addEventListener('click', () => {
        if (!homeCorrectMode) return;
        homeSelectedWordIdx = i;
        correctInput.value = w;
        correctInput.focus();
        correctInput.select();
      });
      homeSentenceEl.appendChild(span);
      if (i < words.length - 1) homeSentenceEl.appendChild(document.createTextNode(' '));
    });
  }

  function renderHome() {
    renderHomeModes();
    const versionEl = $('homeVersion');
    if (state.version) {
      versionEl.textContent = 'v' + state.version;
      versionEl.hidden = false;
    } else {
      versionEl.hidden = true;
    }
    $('btnUpdateHome').hidden = !state.update;
    $('btnUpdateSettings').hidden = !state.update;

    const parts = [];
    if (state.place) parts.push(state.place);
    if (state.key) parts.push('Hold ' + state.key + ' to dictate, or double-tap for hands-free.');
    $('homePlace').textContent = parts.join(' · ');

    const latest = state.history && state.history.length ? state.history[0] : null;
    $('btnHomeUndo').hidden = !lastDeletedEntry;

    if (!latest) {
      homeRenderedText = null;
      homeEntryWrap.hidden = true;
      homeEmpty.hidden = false;
      if (state.keepHistory === false) {
        homeEmptyText.textContent = 'History is turned off in Settings.';
        btnHomeEmpty.textContent = 'Open Settings';
      } else {
        homeEmptyText.textContent = 'Your latest dictation appears here.';
        btnHomeEmpty.textContent = 'Speak';
      }
      return;
    }

    homeEmpty.hidden = true;
    homeEntryWrap.hidden = false;
    homeEntryMeta.textContent = niceDay(latest.day) + (latest.time ? ' · ' + latest.time : '');
    if (!homeFullEditOpen && document.activeElement !== correctInput && homeRenderedText !== latest.text) {
      renderHomeSentence(latest.text, -1);
      const first = homeRenderedText === null;
      homeRenderedText = latest.text;
      if (first) playInkLine();
    }
    homeSentenceEl.classList.toggle('correct-mode', homeCorrectMode);
    const failed = !!latest.failed;
    const canAgain = !!latest.again;
    const showSoundNote = !!latest.sound && !failed;
    if (failed) {
      homeCorrectMode = false;
      homeFullEditOpen = false;
      homeSentenceEl.classList.remove('correct-mode');
    }
    homeSentenceEl.classList.toggle('is-failed', failed);
    $('homeSoundNote').hidden = !showSoundNote;
    correctBar.hidden = !homeCorrectMode || homeFullEditOpen;
    homeFullEditBar.hidden = !homeFullEditOpen;
    homeRetryBar.hidden = !homeRetryOpen || !canAgain;
    $('btnCopy').hidden = failed;
    $('btnCopyExact').hidden = failed || !latest.exact;
    $('btnCorrect').hidden = failed;
    $('btnTryAgain').hidden = !canAgain;
    $('btnToNotes').hidden = failed;
    if (homeRetryOpen && canAgain) {
      renderRetryChoices(homeRetryChoices, latest.id, () => {
        homeRetryOpen = false;
        homeRetryBar.hidden = true;
        setStatus(homeStatus, 'Trying again…', 'home');
      });
    }
  }

  btnHomeEmpty.addEventListener('click', () => {
    if (state.keepHistory === false) {
      goToPage(PAGE_ID_TO_IDX.settings);
      expandSettingsSection('more');
    } else {
      btnSpeak.click();
    }
  });

  $('btnUpdateHome').addEventListener('click', () => act('update'));
  $('btnUpdateSettings').addEventListener('click', () => act('update'));

  $('btnCopy').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    if (!latest) return;
    act('copy', { text: latest.text });
    setStatus(homeStatus, 'Copied', 'home');
  });

  $('btnCopyExact').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    if (!latest) return;
    act('copyExact', { id: latest.id });
    setStatus(homeStatus, 'Exact words copied', 'home');
  });

  $('btnCorrect').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    if (!latest) return;
    homeCorrectMode = !homeCorrectMode;
    homeFullEditOpen = false;
    homeRetryOpen = false;
    if (homeCorrectMode) {
      homeSelectedWordIdx = 0;
      const firstWord = String(latest.text || '').split(/\s+/).filter(Boolean)[0] || '';
      correctInput.value = firstWord;
      renderHome();
      correctInput.focus();
      correctInput.select();
    } else {
      renderHome();
    }
  });

  $('btnDoneCorrect').addEventListener('click', () => {
    homeCorrectMode = false;
    homeFullEditOpen = false;
    renderHome();
  });

  function applyHomeWordCorrection() {
    const latest = state.history && state.history[0];
    if (!latest) return;
    const words = String(latest.text || '').split(/\s+/).filter(Boolean);
    const idx = homeSelectedWordIdx >= 0 && homeSelectedWordIdx < words.length ? homeSelectedWordIdx : 0;
    const newWord = correctInput.value.trim();
    if (!newWord) return;
    const chips = homeSentenceEl.querySelectorAll('.word-chip');
    const target = chips[idx];
    const finish = () => {
      words[idx] = newWord;
      const nextText = words.join(' ');
      act('correctEntry', { id: latest.id, text: nextText });
      homeRenderedText = nextText;
      renderHomeSentence(nextText, idx);
      setStatus(homeStatus, 'Saved correction', 'home');
    };
    if (target && !prefersReduced() && !document.hidden) {
      target.classList.add('word-strike');
      setTimeout(() => {
        target.style.animation = 'wordDrop 180ms ease forwards';
        setTimeout(finish, 180);
      }, 200);
    } else {
      finish();
    }
  }

  $('btnApplyCorrect').addEventListener('click', applyHomeWordCorrection);
  correctInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') applyHomeWordCorrection();
  });

  $('btnFullEditToggle').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    if (!latest) return;
    homeFullEditOpen = true;
    homeFullEditInput.value = latest.text || '';
    renderHome();
    homeFullEditInput.focus();
  });

  $('btnCancelFullEdit').addEventListener('click', () => {
    homeFullEditOpen = false;
    renderHome();
  });

  $('btnSaveFullEdit').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    const nextText = homeFullEditInput.value.trim();
    if (latest && nextText) {
      act('correctEntry', { id: latest.id, text: nextText });
      setStatus(homeStatus, 'Saved correction', 'home');
    }
    homeFullEditOpen = false;
    homeCorrectMode = false;
    renderHome();
  });

  $('btnTryAgain').addEventListener('click', () => {
    homeRetryOpen = !homeRetryOpen;
    renderHome();
  });

  $('btnCloseHomeRetry').addEventListener('click', () => {
    homeRetryOpen = false;
    renderHome();
  });

  $('btnToNotes').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    if (!latest) return;
    act('toNotes', { text: latest.text });
    setStatus(homeStatus, 'Saved to Notes', 'home');
  });

  function deleteHistoryEntry(entry) {
    if (!entry) return;
    lastDeletedEntry = Object.assign({}, entry);
    act('deleteEntry', { id: entry.id });
    showToast('Dictation deleted.', {
      bad: false,
      actionLabel: 'Undo',
      onAction: () => {
        if (lastDeletedEntry) {
          const restore = lastDeletedEntry;
          lastDeletedEntry = null;
          act('restoreEntry', { entry: restore });
          renderHome();
          renderToday();
        }
      }
    });
    renderHome();
    renderToday();
  }

  $('btnHomeDelete').addEventListener('click', () => {
    const latest = state.history && state.history[0];
    deleteHistoryEntry(latest);
  });

  $('btnHomeUndo').addEventListener('click', () => {
    if (!lastDeletedEntry) return;
    const restore = lastDeletedEntry;
    lastDeletedEntry = null;
    act('restoreEntry', { entry: restore });
    renderHome();
    renderToday();
  });

  // ---------------- TODAY (DAY CLOCK + OLDER DAYS + SEARCH ALL DAYS) ----------------
  const dayClockCanvas = $('dayClockCanvas');
  const todayDaySelect = $('todayDaySelect');
  const todaySearch = $('todaySearch');
  const todaySelectedTime = $('todaySelectedTime');
  const todaySelectedText = $('todaySelectedText');
  const todayCorrectRow = $('todayCorrectRow');
  const todayCorrectInput = $('todayCorrectInput');
  const todayRetryBar = $('todayRetryBar');
  const todayRetryChoices = $('todayRetryChoices');
  const todayStatus = $('todayStatus');
  const todayListItems = $('todayListItems');
  const btnTodayShowMore = $('btnTodayShowMore');

  function getHistoryDays() {
    const seen = new Set();
    const days = [];
    (state.history || []).forEach((h) => {
      if (h && h.day && !seen.has(h.day)) {
        seen.add(h.day);
        days.push(h.day);
      }
    });
    if (state.today && !seen.has(state.today)) days.unshift(state.today);
    days.sort((a, b) => (a < b ? 1 : a > b ? -1 : 0)); // newest first
    return days;
  }

  function ensureTodaySelection() {
    const days = getHistoryDays();
    if (!days.length) {
      todaySelectedDay = '';
      todaySelectedId = null;
      return;
    }
    if (!todaySelectedDay || days.indexOf(todaySelectedDay) === -1) {
      todaySelectedDay = state.today && days.indexOf(state.today) !== -1 ? state.today : days[0];
    }
  }

  function getDayEntries(day) {
    return (state.history || []).filter((h) => h && h.day === day);
  }

  function getFilteredAllEntries() {
    const q = todaySearch.value.trim().toLowerCase();
    if (!q) return state.history || [];
    return (state.history || []).filter((h) =>
      String(h.text || '').toLowerCase().includes(q) ||
      String(h.day || '').toLowerCase().includes(q) ||
      String(h.time || '').toLowerCase().includes(q)
    );
  }

  function getSelectedTodayEntry() {
    const list = getDayEntries(todaySelectedDay);
    if (!list.length) return null;
    const found = list.find((h) => h.id === todaySelectedId);
    return found || list[0];
  }

  function drawDayClock() {
    const ctx = dayClockCanvas.getContext('2d');
    const w = dayClockCanvas.width;
    const h = dayClockCanvas.height;
    const cx = w / 2;
    const cy = h / 2;
    const R = 300;
    ctx.clearRect(0, 0, w, h);

    ctx.strokeStyle = 'rgba(246, 243, 236, 0.42)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(cx, cy, R, 0, Math.PI * 2);
    ctx.stroke();

    for (let i = 0; i < 24; i++) {
      const a = (i / 24) * Math.PI * 2 + clockRotation;
      const r1 = R - (i % 3 === 0 ? 10 : 5);
      const r2 = R + (i % 3 === 0 ? 10 : 5);
      ctx.strokeStyle = 'rgba(246, 243, 236, 0.28)';
      ctx.lineWidth = i % 3 === 0 ? 2 : 1;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
      ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
      ctx.stroke();
    }

    ctx.fillStyle = '#F04E23';
    ctx.beginPath();
    ctx.moveTo(cx + R + 22, cy - 8);
    ctx.lineTo(cx + R + 22, cy + 8);
    ctx.lineTo(cx + R + 4, cy);
    ctx.closePath();
    ctx.fill();

    const entries = getDayEntries(todaySelectedDay).slice(0, 80);
    entries.forEach((entry, idx) => {
      const a = entryAngle(entry, idx, entries.length) + clockRotation;
      const bx = cx + Math.cos(a) * R;
      const by = cy + Math.sin(a) * R;
      const isSel = entry.id === todaySelectedId;

      ctx.save();
      ctx.translate(bx, by);
      ctx.strokeStyle = isSel ? '#F04E23' : '#F6F3EC';
      ctx.lineWidth = isSel ? 2.8 : 1.8;
      ctx.lineCap = 'round';
      const rays = isSel ? 12 : 8;
      for (let r = 0; r < rays; r++) {
        const ra = (r / rays) * Math.PI * 2 + idx * 0.55;
        const len = (isSel ? 18 : 11) + ((r * 5 + idx * 3) % 8);
        ctx.beginPath();
        ctx.moveTo(Math.cos(ra) * 3, Math.sin(ra) * 3);
        ctx.lineTo(Math.cos(ra) * len, Math.sin(ra) * len);
        ctx.stroke();
      }
      ctx.restore();
    });
  }

  function turnClockToEntry(entry) {
    if (!entry) return;
    todaySelectedDay = entry.day;
    todaySelectedId = entry.id;
    const entries = getDayEntries(todaySelectedDay);
    const idx = entries.findIndex((e) => e.id === entry.id);
    const targetRot = -entryAngle(entry, Math.max(0, idx), entries.length);
    const startRot = clockRotation;
    const delta = normAngle(targetRot - startRot);

    if (prefersReduced() || document.hidden) {
      clockRotation = targetRot;
      renderToday();
      return;
    }
    if (rafIds.clock !== null) cancelAnimationFrame(rafIds.clock);
    const t0 = performance.now();

    function step(now) {
      if (document.hidden) {
        clockRotation = targetRot;
        rafIds.clock = null;
        drawDayClock();
        return;
      }
      const p = Math.min(1, (now - t0) / 340);
      const ease = 1 - Math.pow(1 - p, 3);
      clockRotation = startRot + delta * ease;
      drawDayClock();
      if (p < 1) rafIds.clock = requestAnimationFrame(step);
      else rafIds.clock = null;
    }
    renderToday();
    rafIds.clock = requestAnimationFrame(step);
  }

  function selectClosestClockEntry() {
    const entries = getDayEntries(todaySelectedDay).slice(0, 80);
    if (!entries.length) return;
    let best = entries[0];
    let bestDist = Infinity;
    entries.forEach((entry, idx) => {
      const d = Math.abs(normAngle(entryAngle(entry, idx, entries.length) + clockRotation));
      if (d < bestDist) {
        bestDist = d;
        best = entry;
      }
    });
    if (best && best.id !== todaySelectedId) {
      todaySelectedId = best.id;
      renderTodayDetailOnly();
    }
  }

  function renderTodayDetailOnly() {
    const entry = getSelectedTodayEntry();
    if (!entry) return;
    const failed = !!entry.failed;
    const canAgain = !!entry.again;
    const showSoundNote = !!entry.sound && !failed;
    todaySelectedTime.textContent = niceDay(entry.day) + (entry.time ? ' · ' + entry.time : '');
    todaySelectedText.textContent = entry.text;
    applySentenceSizeClass(todaySelectedText, entry.text);
    todaySelectedText.classList.toggle('is-failed', failed);
    $('todaySoundNote').hidden = !showSoundNote;
    if (failed) todayCorrectOpen = false;
    $('btnTodayCopy').hidden = failed;
    $('btnTodayCopyExact').hidden = failed || !entry.exact;
    $('btnTodayCorrect').hidden = failed;
    $('btnTodayTryAgain').hidden = !canAgain;
    $('btnTodayToNotes').hidden = failed;
    todayCorrectRow.hidden = !todayCorrectOpen;
    todayRetryBar.hidden = !(todayRetryOpen && canAgain);
    if (todayRetryOpen && canAgain) {
      renderRetryChoices(todayRetryChoices, entry.id, () => {
        todayRetryOpen = false;
        todayRetryBar.hidden = true;
        setStatus(todayStatus, 'Trying again…', 'today');
      });
    }
  }

  function renderTodayList() {
    const all = getFilteredAllEntries();
    const q = todaySearch.value.trim();
    const shown = all.slice(0, todayListLimit);
    $('todayListSummary').textContent = q
      ? (all.length + ' match' + (all.length === 1 ? '' : 'es') + ' across all days')
      : (all.length + ' dictation' + (all.length === 1 ? '' : 's') + ' saved');
    clearEl(todayListItems);
    let lastDay = '';
    const frag = document.createDocumentFragment();
    shown.forEach((h) => {
      if (h.day !== lastDay) {
        lastDay = h.day;
        frag.appendChild(el('div', 'history-day-head', niceDay(h.day)));
      }
      const failed = !!h.failed;
      const canAgain = !!h.again;
      const showSoundNote = !!h.sound && !failed;
      const row = el('div', 'history-row');
      const top = el('div', 'history-row-top');
      top.appendChild(el('p', 'history-row-text' + (failed ? ' is-failed' : ''), h.text));
      top.appendChild(el('span', 'history-row-time', h.time || ''));
      row.appendChild(top);
      if (showSoundNote) {
        row.appendChild(el('p', 'hint-text on-dark entry-sound-note', "Written by this laptop. Try again asks your server for a better text."));
      }

      if (todayListRetryId === h.id && canAgain) {
        const retryBar = el('div', 'inline-bar');
        retryBar.appendChild(el('span', 'bar-hint on-dark', 'Try again in:'));
        const choices = el('div', 'btn-row');
        renderRetryChoices(choices, h.id, () => {
          todayListRetryId = null;
          renderTodayList();
          showToast('Trying again…', { bad: false });
        });
        retryBar.appendChild(choices);
        const bClose = el('button', 'act-btn compact', 'Close');
        bClose.type = 'button';
        bClose.addEventListener('click', () => {
          todayListRetryId = null;
          renderTodayList();
        });
        retryBar.appendChild(bClose);
        row.appendChild(retryBar);
      }

      const actions = el('div', 'btn-row');
      if (!failed) {
        const bOpen = el('button', 'act-btn compact', 'Show on clock');
        bOpen.type = 'button';
        bOpen.addEventListener('click', () => {
          todaySearch.value = '';
          todayViewMode = 'clock';
          turnClockToEntry(h);
        });
        const bCopy = el('button', 'act-btn compact solid', 'Copy');
        bCopy.type = 'button';
        bCopy.addEventListener('click', () => {
          act('copy', { text: h.text });
          showToast('Copied.', { bad: false });
        });
        actions.appendChild(bOpen);
        actions.appendChild(bCopy);
        if (h.exact) {
          const bEx = el('button', 'act-btn compact', 'Copy exact');
          bEx.type = 'button';
          bEx.addEventListener('click', () => {
            act('copyExact', { id: h.id });
            showToast('Exact words copied.', { bad: false });
          });
          actions.appendChild(bEx);
        }
      }
      if (canAgain) {
        const bAgain = el('button', 'act-btn compact', 'Try again');
        bAgain.type = 'button';
        bAgain.addEventListener('click', () => {
          todayListRetryId = todayListRetryId === h.id ? null : h.id;
          renderTodayList();
        });
        actions.appendChild(bAgain);
      }
      if (!failed) {
        const bNote = el('button', 'act-btn compact', 'To notes');
        bNote.type = 'button';
        bNote.addEventListener('click', () => {
          act('toNotes', { text: h.text });
          showToast('Saved to Notes.', { bad: false });
        });
        actions.appendChild(bNote);
      }
      const bDel = el('button', 'act-btn compact', 'Delete');
      bDel.type = 'button';
      bDel.addEventListener('click', () => deleteHistoryEntry(h));
      actions.appendChild(bDel);
      row.appendChild(actions);
      frag.appendChild(row);
    });
    todayListItems.appendChild(frag);
    btnTodayShowMore.hidden = all.length <= todayListLimit;
    btnTodayShowMore.textContent = 'Show more (' + Math.max(0, all.length - todayListLimit) + ' left)';
  }

  function renderToday() {
    ensureTodaySelection();
    const days = getHistoryDays();
    const curDayIdx = days.indexOf(todaySelectedDay);

    if (document.activeElement !== todayDaySelect) {
      clearEl(todayDaySelect);
      days.forEach((d) => {
        const opt = document.createElement('option');
        opt.value = d;
        opt.textContent = niceDay(d);
        todayDaySelect.appendChild(opt);
      });
      if (todaySelectedDay) todayDaySelect.value = todaySelectedDay;
    }

    $('todayHeading').textContent = todaySearch.value.trim() ? 'Search' : (todaySelectedDay ? niceDay(todaySelectedDay) : 'Today');
    $('btnDayOlder').disabled = curDayIdx === -1 || curDayIdx >= days.length - 1;
    $('btnDayNewer').disabled = curDayIdx <= 0;
    $('btnTodayUndo').hidden = !lastDeletedEntry;
    const searching = !!todaySearch.value.trim();
    const showList = searching || todayViewMode === 'list';
    $('btnTodayViewMode').textContent = showList && !searching ? 'Clock' : 'List';
    $('btnTodayViewMode').disabled = searching;

    const allFiltered = getFilteredAllEntries();
    const dayEntries = getDayEntries(todaySelectedDay);

    if ((showList && !allFiltered.length) || (!showList && !dayEntries.length)) {
      $('todayClockStage').hidden = true;
      $('todayListStage').hidden = true;
      $('todayEmpty').hidden = false;
      if (searching) {
        $('todayEmptyText').textContent = 'Nothing found across your history.';
        $('btnTodayEmpty').textContent = 'Clear search';
      } else if (state.keepHistory === false) {
        $('todayEmptyText').textContent = 'History is turned off in Settings.';
        $('btnTodayEmpty').textContent = 'Open Settings';
      } else {
        $('todayEmptyText').textContent = 'No dictations for this day.';
        $('btnTodayEmpty').textContent = 'Speak';
      }
      return;
    }

    $('todayEmpty').hidden = true;
    if (showList) {
      $('todayClockStage').hidden = true;
      $('todayListStage').hidden = false;
      renderTodayList();
    } else {
      $('todayListStage').hidden = true;
      $('todayClockStage').hidden = false;
      const sel = getSelectedTodayEntry();
      if (sel && sel.id !== todaySelectedId) {
        todaySelectedId = sel.id;
        const idx = dayEntries.findIndex((e) => e.id === sel.id);
        clockRotation = -entryAngle(sel, Math.max(0, idx), dayEntries.length);
      }
      renderTodayDetailOnly();
      drawDayClock();
    }
  }

  $('btnTodayEmpty').addEventListener('click', () => {
    if (todaySearch.value.trim()) {
      todaySearch.value = '';
      todayListLimit = 40;
      renderToday();
    } else if (state.keepHistory === false) {
      goToPage(PAGE_ID_TO_IDX.settings);
      expandSettingsSection('more');
    } else {
      btnSpeak.click();
    }
  });

  $('btnDayOlder').addEventListener('click', () => {
    const days = getHistoryDays();
    const idx = days.indexOf(todaySelectedDay);
    if (idx !== -1 && idx < days.length - 1) {
      todaySelectedDay = days[idx + 1];
      todaySelectedId = null;
      todayCorrectOpen = false;
      renderToday();
    }
  });

  $('btnDayNewer').addEventListener('click', () => {
    const days = getHistoryDays();
    const idx = days.indexOf(todaySelectedDay);
    if (idx > 0) {
      todaySelectedDay = days[idx - 1];
      todaySelectedId = null;
      todayCorrectOpen = false;
      renderToday();
    }
  });

  todayDaySelect.addEventListener('change', () => {
    todaySelectedDay = todayDaySelect.value;
    todaySelectedId = null;
    todayCorrectOpen = false;
    renderToday();
  });

  $('btnTodayViewMode').addEventListener('click', () => {
    todayViewMode = todayViewMode === 'clock' ? 'list' : 'clock';
    todayListLimit = 40;
    renderToday();
  });

  todaySearch.addEventListener('input', () => {
    todayListLimit = 40;
    renderToday();
  });

  btnTodayShowMore.addEventListener('click', () => {
    todayListLimit += 40;
    renderTodayList();
  });

  dayClockCanvas.addEventListener('pointerdown', (e) => {
    isDraggingClock = true;
    dragLastY = e.clientY;
    dragMoved = false;
    try { dayClockCanvas.setPointerCapture(e.pointerId); } catch (_) {}
  });

  dayClockCanvas.addEventListener('pointermove', (e) => {
    if (!isDraggingClock) return;
    const dy = e.clientY - dragLastY;
    if (Math.abs(dy) > 3) dragMoved = true;
    dragLastY = e.clientY;
    clockRotation += dy * 0.0055;
    selectClosestClockEntry();
    drawDayClock();
  });

  dayClockCanvas.addEventListener('pointerup', (e) => {
    if (!isDraggingClock) return;
    isDraggingClock = false;
    if (!dragMoved) {
      const rect = dayClockCanvas.getBoundingClientRect();
      const sx = dayClockCanvas.width / Math.max(1, rect.width);
      const sy = dayClockCanvas.height / Math.max(1, rect.height);
      const px = (e.clientX - rect.left) * sx;
      const py = (e.clientY - rect.top) * sy;
      const cx = dayClockCanvas.width / 2;
      const cy = dayClockCanvas.height / 2;
      const R = 300;
      const entries = getDayEntries(todaySelectedDay).slice(0, 80);
      let clicked = null;
      let minD = 38;
      entries.forEach((entry, idx) => {
        const a = entryAngle(entry, idx, entries.length) + clockRotation;
        const bx = cx + Math.cos(a) * R;
        const by = cy + Math.sin(a) * R;
        const d = Math.hypot(px - bx, py - by);
        if (d < minD) {
          minD = d;
          clicked = entry;
        }
      });
      if (clicked) turnClockToEntry(clicked);
    }
  });

  dayClockCanvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    clockRotation += e.deltaY * 0.0022;
    selectClosestClockEntry();
    drawDayClock();
  }, { passive: false });

  $('btnTodayCopy').addEventListener('click', () => {
    const entry = getSelectedTodayEntry();
    if (!entry) return;
    act('copy', { text: entry.text });
    setStatus(todayStatus, 'Copied', 'today');
  });

  $('btnTodayCopyExact').addEventListener('click', () => {
    const entry = getSelectedTodayEntry();
    if (!entry) return;
    act('copyExact', { id: entry.id });
    setStatus(todayStatus, 'Exact words copied', 'today');
  });

  $('btnTodayCorrect').addEventListener('click', () => {
    const entry = getSelectedTodayEntry();
    if (!entry) return;
    todayCorrectOpen = true;
    todayCorrectInput.value = entry.text || '';
    todayCorrectRow.hidden = false;
    todayCorrectInput.focus();
  });

  $('btnTodayCancelCorrect').addEventListener('click', () => {
    todayCorrectOpen = false;
    todayCorrectRow.hidden = true;
  });

  $('btnTodaySaveCorrect').addEventListener('click', () => {
    const entry = getSelectedTodayEntry();
    const val = todayCorrectInput.value.trim();
    if (entry && val) {
      act('correctEntry', { id: entry.id, text: val });
      setStatus(todayStatus, 'Saved correction', 'today');
    }
    todayCorrectOpen = false;
    todayCorrectRow.hidden = true;
  });

  $('btnTodayTryAgain').addEventListener('click', () => {
    todayRetryOpen = !todayRetryOpen;
    renderTodayDetailOnly();
  });

  $('btnCloseTodayRetry').addEventListener('click', () => {
    todayRetryOpen = false;
    todayRetryBar.hidden = true;
  });

  $('btnTodayToNotes').addEventListener('click', () => {
    const entry = getSelectedTodayEntry();
    if (!entry) return;
    act('toNotes', { text: entry.text });
    setStatus(todayStatus, 'Saved to Notes', 'today');
  });

  $('btnTodayDelete').addEventListener('click', () => {
    deleteHistoryEntry(getSelectedTodayEntry());
  });

  $('btnTodayUndo').addEventListener('click', () => {
    if (!lastDeletedEntry) return;
    const restore = lastDeletedEntry;
    lastDeletedEntry = null;
    act('restoreEntry', { entry: restore });
    renderHome();
    renderToday();
  });

  // ---------------- MEETINGS ----------------
  const meetingsOverview = $('meetingsOverview');
  const meetingsLive = $('meetingsLive');
  const meetingsFinished = $('meetingsFinished');
  const meetingOptionsPanel = $('meetingOptionsPanel');
  const btnMeetingOptions = $('btnMeetingOptions');
  const meetingFolderFilter = $('meetingFolderFilter');
  const meetingSearch = $('meetingSearch');
  const pastMeetingsList = $('pastMeetingsList');
  const askAllInput = $('askAllInput');
  const btnAskAll = $('btnAskAll');
  const btnClearAskAll = $('btnClearAskAll');
  const askAllResult = $('askAllResult');
  const askAllAnswer = $('askAllAnswer');
  const askAllPassages = $('askAllPassages');
  const askAllSources = $('askAllSources');
  const meetingTimerEl = $('meetingTimer');
  const liveMyNotes = $('liveMyNotes');
  const finTitleInput = $('finTitleInput');
  const finSummaryInput = $('finSummaryInput');
  const finNotesInput = $('finNotesInput');
  const finTranscriptLines = $('finTranscriptLines');
  const meetingStatusEl = $('meetingStatus');
  const missSheet = $('missSheet');
  const missBody = $('missBody');

  function startMeetingTimer() {
    if (meetingTimerInt) clearInterval(meetingTimerInt);
    const rec = state.recordingMeeting;
    meetingTimerEl.textContent = formatClock(rec ? rec.seconds : 0);
    meetingTimerInt = setInterval(() => {
      if (document.hidden) return;
      if (state.recordingMeeting && state.recordingMeeting.state === 'listening') {
        meetingTimerEl.textContent = formatClock((Date.now() - meetingStartedAt) / 1000);
      }
    }, 500);
  }

  function stopMeetingTimer() {
    if (meetingTimerInt) {
      clearInterval(meetingTimerInt);
      meetingTimerInt = null;
    }
  }

  function toggleBoolBtn(btn, labelPrefix, on) {
    const isOn = !!on;
    btn.setAttribute('aria-pressed', String(isOn));
    btn.classList.toggle('is-active', isOn);
    btn.textContent = labelPrefix + ': ' + (isOn ? 'On' : 'Off');
  }

  function saveCurrentMeetingNow() {
    const m = state.meeting;
    if (!m || !m.id) return;
    const isLive = !!(m.running || (state.recordingMeeting && state.recordingMeeting.id === m.id && state.recordingMeeting.state === 'listening'));
    const title = (finTitleInput && m.id === lastMeetingId ? finTitleInput.value : m.title) || m.title || '';
    const summary = (finSummaryInput && m.id === lastMeetingId ? finSummaryInput.value : m.summary) || '';
    const notes = isLive
      ? (liveMyNotes.value)
      : (finNotesInput && m.id === lastMeetingId ? finNotesInput.value : m.notes) || '';
    act('saveMeeting', { id: m.id, title: title.trim() || m.title || 'Meeting', summary, notes });
  }

  function scheduleMeetingSave() {
    if (!state.meeting || !state.meeting.id) return;
    scheduleAutosave('meeting:' + state.meeting.id, saveCurrentMeetingNow);
  }

  function showMeetingsView(viewEl) {
    [meetingsOverview, meetingsLive, meetingsFinished].forEach((v) => v.classList.remove('active'));
    viewEl.classList.add('active');
  }

  function renderMeetingOptions() {
    const s = state.settings || {};
    const mo = state.meetingOptions || {};
    const langs = (state.lists && Array.isArray(state.lists.languages)) ? state.lists.languages : [];

    toggleBoolBtn($('optMeetingPc'), 'Write down PC sound', s.meeting_pc);
    $('optMeetingPc').disabled = !!(state.recordingMeeting && state.recordingMeeting.state === 'listening');
    toggleBoolBtn($('optLearnVoice'), 'Know my voice', s.learn_voice);
    $('btnForgetVoice').hidden = !(s.learn_voice || mo.voiceKnown);
    $('optVoiceStatus').textContent = mo.voice || '';
    $('optVoiceStatus').hidden = !mo.voice;

    if (document.activeElement !== $('optAutoMeeting')) {
      $('optAutoMeeting').value = s.auto_meeting || 'off';
    }
    if (document.activeElement !== $('optNotesKind')) {
      $('optNotesKind').value = s.notes_kind || 'meeting';
    }
    if (document.activeElement !== $('optSummaryLang')) {
      clearEl($('optSummaryLang'));
      langs.forEach((lang) => {
        const name = typeof lang === 'string' ? lang : (lang.name || lang.id);
        const val = typeof lang === 'string' ? lang : (lang.id || lang.name);
        const opt = document.createElement('option');
        opt.value = val;
        opt.textContent = name;
        $('optSummaryLang').appendChild(opt);
      });
      if (s.summary_language) $('optSummaryLang').value = s.summary_language;
    }

    $('optTelegram').hidden = !mo.telegram;
    toggleBoolBtn($('optTelegram'), 'Send notes to Telegram', s.telegram);
    $('optDrive').hidden = !mo.drive;
    toggleBoolBtn($('optDrive'), 'Save notes to Google Drive', s.drive);
    $('optDriveAll').hidden = !mo.drive;
    toggleBoolBtn($('optDriveAll'), 'Save dictations and notes to Drive', s.drive_all);
    $('btnMeetingDriveSetup').textContent = mo.drive ? 'Google Drive settings' : 'Connect Google Drive';
    $('optFolderPath').textContent = mo.folder ? ('Copy folder: ' + mo.folder) : 'No extra copy in a folder.';
    $('btnNoFolder').hidden = !mo.folder;
  }

  function renderMeetingsOverview() {
    renderMeetingOptions();
    meetingOptionsPanel.hidden = !meetingOptionsOpen;
    btnMeetingOptions.setAttribute('aria-expanded', String(meetingOptionsOpen));

    const rec = state.recordingMeeting;
    const banner = $('meetingRecordingBanner');
    if (rec && rec.state) {
      banner.hidden = false;
      $('meetingBannerText').textContent = (rec.status || ('Meeting ' + rec.state)) + (rec.problem ? (' — ' + rec.problem) : '');
      $('btnReturnLiveMeeting').hidden = !rec.id;
    } else {
      banner.hidden = true;
    }

    const startBtn = $('btnStartMeeting');
    if (rec && rec.state === 'listening') {
      startBtn.textContent = (state.meetingOptions || {}).canAsk ? 'Stop and summarise' : 'Stop notes';
    } else if (rec && (rec.state === 'starting' || rec.state === 'finishing' || rec.state === 'summing up')) {
      startBtn.textContent = rec.state === 'starting' ? 'Starting…' : rec.state === 'finishing' ? 'Finishing…' : 'Summarising…';
    } else {
      startBtn.textContent = 'Start notes';
    }
    startBtn.disabled = !!(rec && (rec.state === 'starting' || rec.state === 'finishing' || rec.state === 'summing up'));

    // Folder filter dropdown
    if (document.activeElement !== meetingFolderFilter) {
      clearEl(meetingFolderFilter);
      const allOpt = document.createElement('option');
      allOpt.value = '';
      allOpt.textContent = 'All folders';
      meetingFolderFilter.appendChild(allOpt);
      (state.folders || []).forEach((f) => {
        const opt = document.createElement('option');
        opt.value = f;
        opt.textContent = f;
        meetingFolderFilter.appendChild(opt);
      });
      meetingFolderFilter.value = meetingFolderValue;
    }

    const canAsk = !!(state.meetingOptions && state.meetingOptions.canAsk);
    btnAskAll.disabled = !canAsk || !!state.thinking;
    btnAskAll.textContent = state.thinking ? 'Thinking…' : 'Ask';
    btnAskAll.classList.toggle('is-busy', !!state.thinking);

    const list = Array.isArray(state.meetings) ? state.meetings : [];
    clearEl(pastMeetingsList);
    if (!list.length) {
      $('meetingsEmpty').hidden = false;
      if (meetingSearchQuery || meetingFolderValue) {
        $('meetingsEmptyText').textContent = 'No matching meetings.';
        $('btnMeetingsEmpty').textContent = 'Clear search';
      } else {
        $('meetingsEmptyText').textContent = 'No meetings yet.';
        $('btnMeetingsEmpty').textContent = 'Start notes';
      }
      return;
    }
    $('meetingsEmpty').hidden = true;
    list.forEach((m) => {
      const btn = el('button', 'past-row');
      btn.type = 'button';
      btn.appendChild(el('span', 'past-title', m.title || 'Untitled meeting'));
      const metaParts = [];
      if (m.day) metaParts.push(niceDay(m.day));
      if (m.time) metaParts.push(m.time);
      if (m.minutes !== undefined && m.minutes !== null) metaParts.push(Math.max(1, Number(m.minutes) || 1) + ' min');
      if (m.folder) metaParts.push(m.folder);
      btn.appendChild(el('span', 'past-meta', metaParts.join(' · ')));
      btn.addEventListener('click', () => {
        act('openMeeting', { id: m.id });
      });
      pastMeetingsList.appendChild(btn);
    });
  }

  function openSpeakerRename(meetingId, oldName) {
    meetingRenameTarget = { id: meetingId, old: oldName };
    $('speakerRenameLabel').textContent = 'Rename "' + oldName + '" to:';
    $('speakerRenameInput').value = oldName.startsWith('Speaker ') || oldName === 'Others' ? '' : oldName;
    $('speakerRenameBar').hidden = false;
    $('speakerRenameInput').focus();
  }

  function renderMeetingsLive(m) {
    const rec = state.recordingMeeting;
    const recState = rec && rec.state ? rec.state : (m.running ? 'listening' : '');
    const isListening = recState === 'listening';
    const isBusy = recState === 'starting' || recState === 'finishing' || recState === 'summing up';

    if (isListening) {
      if (!meetingTimerInt) {
        meetingStartedAt = Date.now() - (Number(rec ? rec.seconds : 0) || 0) * 1000;
        startMeetingTimer();
      }
    } else {
      stopMeetingTimer();
    }

    const fallbackStatus = recState === 'starting' ? 'Starting…'
      : recState === 'finishing' ? 'Writing down the last words…'
      : recState === 'summing up' ? 'Writing the summary…'
      : 'Listening';
    $('meetingLiveStatus').textContent = (rec && rec.status) ? rec.status : fallbackStatus;
    meetingTimerEl.hidden = !isListening;

    const problem = rec && rec.problem ? rec.problem : '';
    $('meetingProblemBar').hidden = !problem;
    $('meetingProblemText').textContent = problem;

    // Hide Stop & What did I miss while starting / finishing / summing up; All meetings stays usable
    $('btnStopMeeting').hidden = !isListening;
    $('btnStopMeeting').textContent = (state.meetingOptions || {}).canAsk ? 'Stop and summarise' : 'Stop notes';
    $('btnMissSummary').hidden = !isListening;
    $('btnMissSummary').disabled = !!(state.thinking || !(state.meetingOptions && state.meetingOptions.canAsk));
    if (!isListening) {
      missChoicesOpen = false;
      $('btnMissSummary').setAttribute('aria-expanded', 'false');
    }
    $('missChoicesBar').hidden = !isListening || !missChoicesOpen;
    $('btnLiveBack').hidden = false;
    $('btnLiveBack').disabled = false;

    // Two voices split
    const lines = Array.isArray(m.lines) ? m.lines : [];
    const youBox = $('voiceYouLines');
    const otherBox = $('voiceOtherLines');
    const youAtEnd = youBox.scrollTop >= youBox.scrollHeight - youBox.clientHeight - 16;
    const otherAtEnd = otherBox.scrollTop >= otherBox.scrollHeight - otherBox.clientHeight - 16;
    clearEl(youBox);
    clearEl(otherBox);

    let lastWhoIsYou = null;
    lines.forEach((ln) => {
      const who = String(ln.who || '');
      const isYou = who.toLowerCase() === 'you' || who.toLowerCase() === 'me';
      lastWhoIsYou = isYou;
      const p = el('p', 'voice-line-item');
      if (ln.at) p.appendChild(el('span', 'voice-line-at', ln.at));
      if (!isYou && who) p.appendChild(el('strong', '', who + ': '));
      p.appendChild(document.createTextNode(ln.text || ''));
      (isYou ? youBox : otherBox).appendChild(p);
    });
    if (youAtEnd) youBox.scrollTop = youBox.scrollHeight;
    if (otherAtEnd) otherBox.scrollTop = otherBox.scrollHeight;
    $('voiceYou').classList.toggle('speaking', lastWhoIsYou === true);
    $('voiceOther').classList.toggle('speaking', lastWhoIsYou === false);

    // Live speaker rename buttons
    const spWrap = $('liveSpeakerButtons');
    clearEl(spWrap);
    const speakers = Array.isArray(m.speakers) ? m.speakers : [];
    const otherSpeakers = speakers.filter((s) => s.toLowerCase() !== 'you' && s.toLowerCase() !== 'me');
    if (!otherSpeakers.length) {
      spWrap.appendChild(el('span', 'voice-heading', 'Others'));
    } else {
      otherSpeakers.forEach((sp) => {
        const b = el('button', 'voice-name-btn', sp);
        b.type = 'button';
        b.title = 'Click to rename speaker';
        b.addEventListener('click', () => {
          // Move rename input directly into finished/live shared bar by opening live prompt
          openConfirmRenameInSheet(m.id, sp);
        });
        spWrap.appendChild(b);
      });
    }

    if (document.activeElement !== liveMyNotes && !hasPendingAutosave('meeting:' + m.id)) {
      liveMyNotes.value = m.notes || '';
    }

    missSheet.hidden = !missSheetOpen;
    missSheet.setAttribute('aria-hidden', String(!missSheetOpen));
  }

  function openConfirmRenameInSheet(meetingId, oldName) {
    // Switch cleanly into the inline rename bar visible on live or finished view
    const bar = $('speakerRenameBar');
    if (!meetingsFinished.classList.contains('active')) {
      bar.hidden = false;
      $('meetingsLive').insertBefore(bar, $('meetingsLive').querySelector('.two-voices-stage'));
    }
    openSpeakerRename(meetingId, oldName);
  }

  function renderMeetingsFinished(m) {
    stopMeetingTimer();
    const saveKey = 'meeting:' + m.id;
    if (m.id !== lastMeetingId) {
      lastMeetingId = m.id;
      activeMeetingTab = m.summary ? 'summary' : 'transcript';
      meetingFolderBarOpen = false;
      meetingAgainOpen = false;
      meetingAskOpen = false;
      meetingRenameTarget = null;
      $('speakerRenameBar').hidden = true;
    }

    if (document.activeElement !== finTitleInput && !hasPendingAutosave(saveKey)) {
      finTitleInput.value = m.title || '';
    }
    const metaParts = [];
    if (m.day) metaParts.push(niceDay(m.day));
    if (m.time) metaParts.push(m.time);
    if (m.minutes !== undefined && m.minutes !== null) metaParts.push(Math.max(1, Number(m.minutes) || 1) + ' min');
    if (m.folder) metaParts.push(m.folder);
    $('finMeta').textContent = metaParts.join(' · ');

    // Ensure rename bar is positioned in finished view if needed
    if ($('speakerRenameBar').parentElement !== meetingsFinished) {
      meetingsFinished.insertBefore($('speakerRenameBar'), meetingsFinished.querySelector('.fin-tabs'));
    }
    $('speakerRenameBar').hidden = !meetingRenameTarget;

    // Folder bar
    $('meetingFolderBar').hidden = !meetingFolderBarOpen;
    if (meetingFolderBarOpen) {
      const chips = $('meetingFolderChips');
      clearEl(chips);
      (state.folders || []).forEach((f) => {
        const b = el('button', 'act-btn compact' + (m.folder === f ? ' is-active' : ''), f);
        b.type = 'button';
        b.addEventListener('click', () => {
          act('meetingFolder', { id: m.id, name: f });
          meetingFolderBarOpen = false;
          $('meetingFolderBar').hidden = true;
        });
        chips.appendChild(b);
      });
    }

    // Speakers row
    const speakers = Array.isArray(m.speakers) ? m.speakers : [];
    $('finSpeakersRow').hidden = !speakers.length;
    const spList = $('finSpeakersList');
    clearEl(spList);
    speakers.forEach((sp) => {
      const b = el('button', 'act-btn compact', sp);
      b.type = 'button';
      b.title = 'Click to rename ' + sp;
      b.addEventListener('click', () => openSpeakerRename(m.id, sp));
      spList.appendChild(b);
    });

    // Tabs
    document.querySelectorAll('.fin-tab').forEach((t) => {
      const isAct = t.dataset.mtab === activeMeetingTab;
      t.classList.toggle('is-active', isAct);
      t.setAttribute('aria-selected', String(isAct));
    });
    $('mtabSummary').hidden = activeMeetingTab !== 'summary';
    $('mtabNotes').hidden = activeMeetingTab !== 'notes';
    $('mtabTranscript').hidden = activeMeetingTab !== 'transcript';

    if (document.activeElement !== finSummaryInput && !hasPendingAutosave(saveKey)) {
      finSummaryInput.value = m.summary || '';
    }
    if (document.activeElement !== finNotesInput && !hasPendingAutosave(saveKey)) {
      finNotesInput.value = m.notes || '';
    }

    const tScroll = finTranscriptLines.scrollTop;
    clearEl(finTranscriptLines);
    const lines = Array.isArray(m.lines) ? m.lines : [];
    if (!lines.length) {
      finTranscriptLines.appendChild(el('p', 'hint-text on-dark', 'No transcript lines yet.'));
    } else {
      const frag = document.createDocumentFragment();
      lines.forEach((ln) => {
        const row = el('div', 'transcript-row');
        row.appendChild(el('span', 'transcript-at', ln.at || ''));
        row.appendChild(el('span', 'transcript-who', ln.who || ''));
        row.appendChild(el('span', 'transcript-text', ln.text || ''));
        frag.appendChild(row);
      });
      finTranscriptLines.appendChild(frag);
    }
    finTranscriptLines.scrollTop = tScroll;

    // Summary again bar
    $('meetingAgainBar').hidden = !meetingAgainOpen;
    if (meetingAgainOpen) {
      const choices = $('meetingAgainChoices');
      clearEl(choices);
      const langs = Array.isArray(m.languages) && m.languages.length
        ? m.languages
        : (state.lists && Array.isArray(state.lists.languages) ? state.lists.languages : []);
      langs.forEach((lang) => {
        const name = typeof lang === 'string' ? lang : (lang.name || lang.id);
        const val = typeof lang === 'string' ? lang : (lang.id || lang.name);
        const b = el('button', 'act-btn compact', name);
        b.type = 'button';
        b.addEventListener('click', () => {
          flushAutosave(saveKey);
          act('meetingAgain', { id: m.id, language: val });
          meetingAgainOpen = false;
          $('meetingAgainBar').hidden = true;
          setStatus(meetingStatusEl, 'Writing summary…', 'meeting');
        });
        choices.appendChild(b);
      });
      const defBtn = el('button', 'act-btn compact', 'Use summary settings');
      defBtn.type = 'button';
      defBtn.addEventListener('click', () => {
        flushAutosave(saveKey);
        act('meetingAgain', { id: m.id, language: '' });
        meetingAgainOpen = false;
        $('meetingAgainBar').hidden = true;
        setStatus(meetingStatusEl, 'Writing summary…', 'meeting');
      });
      choices.appendChild(defBtn);
    }

    const canAsk = !!(state.meetingOptions && state.meetingOptions.canAsk);
    const busy = !!state.thinking;
    $('btnMeetingAgain').disabled = !canAsk || busy;
    $('btnMeetingAsk').disabled = !canAsk || busy;
    $('btnMeetingAskGo').disabled = !canAsk || busy;
    $('btnMeetingAskGo').textContent = busy ? 'Thinking…' : 'Ask';
    $('btnMeetingDelete').disabled = busy;
    $('btnMeetingTelegram').hidden = !(state.meetingOptions && state.meetingOptions.telegram);
    $('btnMeetingDrive').textContent = (state.meetingOptions && state.meetingOptions.drive) ? 'Save to Drive' : 'Connect Drive';
    $('meetingAskRow').hidden = !meetingAskOpen;
  }

  function renderMeetings() {
    const m = state.meeting;
    if (!m) {
      stopMeetingTimer();
      showMeetingsView(meetingsOverview);
      renderMeetingsOverview();
      return;
    }
    const rec = state.recordingMeeting;
    const isRecForThis = !!(rec && rec.id === m.id && (rec.state === 'starting' || rec.state === 'listening' || rec.state === 'finishing' || rec.state === 'summing up'));
    const isLive = !!(m.running || isRecForThis);
    if (isLive) {
      showMeetingsView(meetingsLive);
      renderMeetingsLive(m);
    } else {
      showMeetingsView(meetingsFinished);
      renderMeetingsFinished(m);
    }
  }

  // Meeting overview listeners
  btnMeetingOptions.addEventListener('click', () => {
    meetingOptionsOpen = !meetingOptionsOpen;
    meetingOptionsPanel.hidden = !meetingOptionsOpen;
    btnMeetingOptions.setAttribute('aria-expanded', String(meetingOptionsOpen));
  });

  $('btnStartMeeting').addEventListener('click', () => {
    const rec = state.recordingMeeting;
    if (rec && rec.state === 'listening') act('meetingStop');
    else act('meetingStart');
  });

  $('btnReturnLiveMeeting').addEventListener('click', () => {
    if (state.recordingMeeting && state.recordingMeeting.id) {
      act('openMeeting', { id: state.recordingMeeting.id });
    }
  });

  $('btnMeetingsEmpty').addEventListener('click', () => {
    if (meetingSearchQuery || meetingFolderValue) {
      meetingSearchQuery = '';
      meetingFolderValue = '';
      meetingSearch.value = '';
      meetingFolderFilter.value = '';
      act('searchMeetings', { text: '', folder: '' });
    } else {
      act('meetingStart');
    }
  });

  meetingSearch.addEventListener('input', () => {
    meetingSearchQuery = meetingSearch.value.trim();
    if (meetingSearchTimer) clearTimeout(meetingSearchTimer);
    meetingSearchTimer = setTimeout(() => {
      act('searchMeetings', { text: meetingSearchQuery, folder: meetingFolderValue });
    }, 240);
  });

  meetingFolderFilter.addEventListener('change', () => {
    meetingFolderValue = meetingFolderFilter.value;
    act('searchMeetings', { text: meetingSearchQuery, folder: meetingFolderValue });
  });

  // Options listeners
  $('optMeetingPc').addEventListener('click', () => act('set', { name: 'meeting_pc', value: !state.settings.meeting_pc }));
  $('optLearnVoice').addEventListener('click', () => act('set', { name: 'learn_voice', value: !state.settings.learn_voice }));
  $('btnForgetVoice').addEventListener('click', () => {
    openConfirm('Delete my voice?', 'What was learned about your voice is deleted and this switches off.', 'Delete my voice', () => {
      act('forgetVoice');
    });
  });
  $('optAutoMeeting').addEventListener('change', (e) => act('set', { name: 'auto_meeting', value: e.target.value }));
  $('optSummaryLang').addEventListener('change', (e) => act('set', { name: 'summary_language', value: e.target.value }));
  $('optNotesKind').addEventListener('change', (e) => act('set', { name: 'notes_kind', value: e.target.value }));
  $('optTelegram').addEventListener('click', () => act('set', { name: 'telegram', value: !state.settings.telegram }));
  $('optDrive').addEventListener('click', () => act('set', { name: 'drive', value: !state.settings.drive }));
  $('optDriveAll').addEventListener('click', () => act('set', { name: 'drive_all', value: !state.settings.drive_all }));
  $('btnMeetingDriveSetup').addEventListener('click', () => act('driveSetup'));
  $('btnChooseFolder').addEventListener('click', () => act('chooseFolder'));
  $('btnNoFolder').addEventListener('click', () => act('noFolder'));

  // Ask across all meetings
  function runAskAll() {
    const q = askAllInput.value.trim();
    if (!q || state.thinking) return;
    askAllAnswer.textContent = 'Looking through your meetings…';
    askAllPassages.hidden = true;
    clearEl(askAllSources);
    askAllResult.hidden = false;
    btnClearAskAll.hidden = false;
    act('askAll', { question: q, folder: meetingFolderValue });
  }
  btnAskAll.addEventListener('click', runAskAll);
  askAllInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runAskAll();
  });
  btnClearAskAll.addEventListener('click', () => {
    askAllResult.hidden = true;
    btnClearAskAll.hidden = true;
    askAllAnswer.textContent = '';
    askAllPassages.value = '';
    clearEl(askAllSources);
  });

  // Live meeting listeners
  $('btnLiveBack').addEventListener('click', () => {
    flushAllAutosaves();
    act('openMeeting', { id: '' });
  });
  $('btnStopMeeting').addEventListener('click', () => {
    flushAllAutosaves();
    act('meetingStop');
  });
  $('btnMissSummary').addEventListener('click', () => {
    missChoicesOpen = !missChoicesOpen;
    $('missChoicesBar').hidden = !missChoicesOpen;
    $('btnMissSummary').setAttribute('aria-expanded', String(missChoicesOpen));
  });
  $('btnCancelMissChoices').addEventListener('click', () => {
    missChoicesOpen = false;
    $('missChoicesBar').hidden = true;
    $('btnMissSummary').setAttribute('aria-expanded', 'false');
  });
  document.querySelectorAll('[data-miss]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mins = Number(btn.dataset.miss);
      missChoicesOpen = false;
      $('missChoicesBar').hidden = true;
      $('btnMissSummary').setAttribute('aria-expanded', 'false');
      missBody.textContent = 'Reading what was said…';
      missSheetOpen = true;
      missSheet.hidden = false;
      missSheet.setAttribute('aria-hidden', 'false');
      act('missed', { minutes: mins });
    });
  });
  $('btnCloseMiss').addEventListener('click', () => {
    missSheetOpen = false;
    missSheet.hidden = true;
    missSheet.setAttribute('aria-hidden', 'true');
  });
  liveMyNotes.addEventListener('input', scheduleMeetingSave);

  // Speaker rename listeners
  function commitSpeakerRename() {
    if (!meetingRenameTarget) return;
    const nextName = $('speakerRenameInput').value.trim();
    if (nextName && nextName !== meetingRenameTarget.old) {
      act('renameSpeaker', { id: meetingRenameTarget.id, old: meetingRenameTarget.old, new: nextName });
    }
    meetingRenameTarget = null;
    $('speakerRenameBar').hidden = true;
  }
  $('btnSaveSpeakerRename').addEventListener('click', commitSpeakerRename);
  $('speakerRenameInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') commitSpeakerRename();
  });
  $('btnCancelSpeakerRename').addEventListener('click', () => {
    meetingRenameTarget = null;
    $('speakerRenameBar').hidden = true;
  });

  // Finished meeting listeners
  $('btnMeetingBack').addEventListener('click', () => {
    flushAllAutosaves();
    act('openMeeting', { id: '' });
  });
  $('btnMeetingFolder').addEventListener('click', () => {
    meetingFolderBarOpen = !meetingFolderBarOpen;
    if (meetingFolderBarOpen && state.meeting) {
      $('meetingFolderInput').value = state.meeting.folder || '';
      renderMeetingsFinished(state.meeting);
      $('meetingFolderInput').focus();
    } else {
      $('meetingFolderBar').hidden = true;
    }
  });
  $('btnSaveMeetingFolder').addEventListener('click', () => {
    if (!state.meeting) return;
    act('meetingFolder', { id: state.meeting.id, name: $('meetingFolderInput').value.trim() });
    meetingFolderBarOpen = false;
    $('meetingFolderBar').hidden = true;
  });
  $('btnClearMeetingFolder').addEventListener('click', () => {
    if (!state.meeting) return;
    act('meetingFolder', { id: state.meeting.id, name: '' });
    meetingFolderBarOpen = false;
    $('meetingFolderBar').hidden = true;
  });
  $('btnCloseMeetingFolder').addEventListener('click', () => {
    meetingFolderBarOpen = false;
    $('meetingFolderBar').hidden = true;
  });
  document.querySelectorAll('.fin-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      activeMeetingTab = tab.dataset.mtab;
      if (state.meeting) renderMeetingsFinished(state.meeting);
    });
  });
  finTitleInput.addEventListener('input', scheduleMeetingSave);
  finSummaryInput.addEventListener('input', scheduleMeetingSave);
  finNotesInput.addEventListener('input', scheduleMeetingSave);

  $('btnMeetingCopy').addEventListener('click', () => {
    if (!state.meeting) return;
    act('meetingCopy', { id: state.meeting.id });
    setStatus(meetingStatusEl, 'Copied', 'meeting');
  });
  [['btnCopyTranscript', 'text', 'Transcript copied'], ['btnCopyForAi', 'ai', 'Copied. Paste it into ChatGPT or Claude']].forEach(([id, kind, done]) => {
    $(id).addEventListener('click', () => {
      if (!state.meeting) return;
      act('meetingCopy', { id: state.meeting.id, for: kind });
      setStatus(meetingStatusEl, done, 'meeting');
    });
  });
  $('btnMeetingSaveFile').addEventListener('click', () => {
    if (!state.meeting) return;
    flushAllAutosaves();
    act('meetingExport', { id: state.meeting.id });
  });
  $('btnMeetingAgain').addEventListener('click', () => {
    meetingAgainOpen = !meetingAgainOpen;
    if (state.meeting) renderMeetingsFinished(state.meeting);
  });
  $('btnCloseMeetingAgain').addEventListener('click', () => {
    meetingAgainOpen = false;
    $('meetingAgainBar').hidden = true;
  });
  $('btnMeetingDrive').addEventListener('click', () => {
    if (!state.meeting) return;
    if (state.meetingOptions && state.meetingOptions.drive) {
      flushAllAutosaves();
      act('meetingDrive', { id: state.meeting.id });
    } else {
      act('driveSetup');
    }
  });
  $('btnMeetingTelegram').addEventListener('click', () => {
    if (!state.meeting) return;
    flushAllAutosaves();
    act('meetingTelegram', { id: state.meeting.id });
  });
  $('btnMeetingAsk').addEventListener('click', () => {
    meetingAskOpen = !meetingAskOpen;
    $('meetingAskRow').hidden = !meetingAskOpen;
    if (meetingAskOpen) $('meetingAskInput').focus();
  });
  $('btnMeetingAskClose').addEventListener('click', () => {
    meetingAskOpen = false;
    $('meetingAskRow').hidden = true;
  });
  function runMeetingAsk() {
    if (!state.meeting || state.thinking) return;
    const q = $('meetingAskInput').value.trim();
    if (!q) return;
    $('meetingAskAnswer').textContent = 'Reading the meeting…';
    $('meetingAnswerBox').hidden = false;
    act('ask', { id: state.meeting.id, question: q });
  }
  $('btnMeetingAskGo').addEventListener('click', runMeetingAsk);
  $('meetingAskInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runMeetingAsk();
  });
  $('btnClearMeetingAnswer').addEventListener('click', () => {
    $('meetingAnswerBox').hidden = true;
    $('meetingAskAnswer').textContent = '';
  });
  $('btnMeetingDelete').addEventListener('click', () => {
    if (!state.meeting) return;
    const m = state.meeting;
    openConfirm('Delete this meeting?', '"' + (m.title || 'Untitled meeting') + '" with its transcript and notes is deleted for good.', 'Delete', () => {
      delete autosavers['meeting:' + m.id];
      act('deleteMeeting', { id: m.id });
    });
  });

  // ---------------- NOTES ----------------
  const notesSearch = $('notesSearch');
  const notesPileStage = $('notesPileStage');
  const noteEditorOverlay = $('noteEditorOverlay');
  const noteInkCanvas = $('noteInkCanvas');
  const noteEditTitle = $('noteEditTitle');
  const noteEditBody = $('noteEditBody');
  const noteEditorStatus = $('noteEditorStatus');

  function getFilteredNotes() {
    const q = noteSearchQuery.trim().toLowerCase();
    const list = Array.isArray(state.notes) ? state.notes : [];
    if (!q) return list;
    return list.filter((n) => String(n.text || '').toLowerCase().includes(q));
  }

  function renderNotes() {
    $('btnNoteUndo').hidden = !lastDeletedNote;
    $('btnSpeakNote').textContent = state.noteTalking ? 'Stop speaking' : 'Speak a note';
    $('btnNoteSheetSpeak').textContent = state.noteTalking ? 'Stop speaking' : 'Speak a note';
    $('btnSpeakNote').classList.toggle('is-active', !!state.noteTalking);
    $('btnNoteSheetSpeak').classList.toggle('is-active', !!state.noteTalking);

    const list = getFilteredNotes();
    if (awaitingNewNote || awaitingNewNoteForTalk) {
      const added = (state.notes || []).find((n) => !prevNoteIds.has(n.id));
      if (added) {
        const shouldTalk = awaitingNewNoteForTalk;
        awaitingNewNote = false;
        awaitingNewNoteForTalk = false;
        lastThrownNoteId = added.id;
        setTimeout(() => {
          openNoteEditor(added.id, { focusBody: shouldTalk });
          if (shouldTalk) waitForBodyFocusAndTalk(added.id);
        }, 0);
      }
    }
    clearEl(notesPileStage);
    if (!list.length) {
      $('notesEmpty').hidden = false;
      if (noteSearchQuery) {
        $('notesEmptyText').textContent = 'Nothing found in your notes.';
        $('btnNotesEmpty').textContent = 'Clear search';
      } else {
        $('notesEmptyText').textContent = 'No notes yet.';
        $('btnNotesEmpty').textContent = 'New note';
      }
    } else {
      $('notesEmpty').hidden = true;
      const frag = document.createDocumentFragment();
      list.forEach((n) => {
        const parts = splitNoteText(n.text);
        const titleTrim = parts.title.trim();
        const bodyTrim = parts.body.trim();
        const wholeEmpty = !titleTrim && !bodyTrim;
        const btn = el('button', 'note-sheet' + (n.id === lastThrownNoteId ? ' throwing' : ''));
        btn.type = 'button';
        if (!prefersReduced()) {
          btn.style.transform = 'rotate(' + stableRot(n.id) + 'deg)';
        }
        btn.appendChild(el('h3', 'note-sheet-title', titleTrim || 'Untitled note'));
        if (wholeEmpty) {
          btn.appendChild(el('p', 'note-sheet-preview', 'Empty sheet — click to write'));
        } else if (bodyTrim) {
          btn.appendChild(el('p', 'note-sheet-preview', bodyTrim));
        }
        if (n.time) btn.appendChild(el('span', 'note-sheet-time', n.time));
        btn.addEventListener('click', () => openNoteEditor(n.id));
        frag.appendChild(btn);
      });
      notesPileStage.appendChild(frag);
      lastThrownNoteId = null;
    }

    // Keep open note editor synced without clobbering focus, autosave, or while app is typing into it
    if (noteEditorOpen && activeNoteId !== null && !state.noteTalking && state.phase !== 'note') {
      const note = (state.notes || []).find((n) => n.id === activeNoteId);
      if (note) {
        const saveKey = 'note:' + note.id;
        if (!hasPendingAutosave(saveKey) && document.activeElement !== noteEditTitle && document.activeElement !== noteEditBody) {
          const parts = splitNoteText(note.text);
          noteEditTitle.value = parts.title;
          noteEditBody.value = parts.body;
        }
      }
    }
  }

  function openNoteEditor(id, opts) {
    const o = opts || {};
    const note = (state.notes || []).find((n) => n.id === id);
    if (!note) return;
    const alreadyOpenSame = noteEditorOpen && activeNoteId === id;
    activeNoteId = id;
    noteEditorOpen = true;
    if (!alreadyOpenSame || (!state.noteTalking && state.phase !== 'note')) {
      const parts = splitNoteText(note.text);
      noteEditTitle.value = parts.title;
      noteEditBody.value = parts.body;
    }
    noteEditorStatus.textContent = '';
    noteEditorOverlay.classList.remove('crumpling');
    noteEditorOverlay.hidden = false;
    noteEditorOverlay.classList.add('open');
    noteEditorOverlay.setAttribute('aria-hidden', 'false');
    if (o.focusBody) {
      noteEditBody.focus();
      try {
        const end = noteEditBody.value.length;
        noteEditBody.setSelectionRange(end, end);
      } catch (_) {}
    } else if (!alreadyOpenSame) {
      noteEditTitle.focus();
    }
  }

  function waitForBodyFocusAndTalk(noteId) {
    let attempts = 0;
    function tryStart() {
      noteEditBody.focus();
      try {
        const end = noteEditBody.value.length;
        noteEditBody.setSelectionRange(end, end);
      } catch (_) {}
      if (document.activeElement === noteEditBody || attempts >= 10) {
        act('noteTalk', { id: noteId || '' });
        return;
      }
      attempts++;
      setTimeout(tryStart, 25);
    }
    requestAnimationFrame(tryStart);
  }

  function triggerSpeakNote(fromSheet) {
    if (state.noteTalking) {
      act('noteTalk', { id: activeNoteId || '' });
      return;
    }
    if (noteEditorOpen && activeNoteId !== null) {
      if (fromSheet) runNoteInkRipple();
      flushAutosave('note:' + activeNoteId);
      waitForBodyFocusAndTalk(activeNoteId);
    } else {
      awaitingNewNoteForTalk = true;
      prevNoteIds = new Set((state.notes || []).map((n) => n.id));
      act('newNote', { text: '' });
    }
  }

  function saveActiveNoteNow() {
    if (activeNoteId === null) return;
    const text = joinNoteText(noteEditTitle.value, noteEditBody.value);
    act('saveNote', { id: activeNoteId, text });
  }

  function scheduleNoteSave() {
    if (activeNoteId === null) return;
    scheduleAutosave('note:' + activeNoteId, saveActiveNoteNow);
  }

  function closeNoteEditor(shouldSave) {
    if (!noteEditorOpen) return;
    const flushed = activeNoteId !== null ? flushAutosave('note:' + activeNoteId) : false;
    if (shouldSave && activeNoteId !== null && !flushed) {
      const note = (state.notes || []).find((n) => n.id === activeNoteId);
      const nextText = joinNoteText(noteEditTitle.value, noteEditBody.value);
      if (note && note.text !== nextText) saveActiveNoteNow();
    }
    noteEditorOpen = false;
    activeNoteId = null;
    noteEditorOverlay.classList.remove('open', 'crumpling');
    noteEditorOverlay.hidden = true;
    noteEditorOverlay.setAttribute('aria-hidden', 'true');
  }

  function runNoteInkRipple() {
    if (prefersReduced() || document.hidden || !noteEditorOpen) return;
    const ctx = noteInkCanvas.getContext('2d');
    const rect = noteEditorOverlay.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width));
    const h = Math.max(1, Math.floor(rect.height));
    noteInkCanvas.width = w;
    noteInkCanvas.height = h;
    const maxR = Math.hypot(w, h) * 0.45;
    const t0 = performance.now();

    function step(now) {
      if (document.hidden || !noteEditorOpen) {
        ctx.clearRect(0, 0, w, h);
        rafIds.noteInk = null;
        return;
      }
      const p = Math.max(0, Math.min(1, (now - t0) / 400));
      const ease = 1 - Math.pow(1 - p, 3);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = 'rgba(240, 78, 35, ' + (0.22 * (1 - p)) + ')';
      ctx.beginPath();
      ctx.arc(w * 0.5, h * 0.45, 16 + ease * maxR, 0, Math.PI * 2);
      ctx.fill();
      if (p < 1) rafIds.noteInk = requestAnimationFrame(step);
      else {
        ctx.clearRect(0, 0, w, h);
        rafIds.noteInk = null;
      }
    }
    if (rafIds.noteInk !== null) cancelAnimationFrame(rafIds.noteInk);
    rafIds.noteInk = requestAnimationFrame(step);
  }

  notesSearch.addEventListener('input', () => {
    noteSearchQuery = notesSearch.value;
    renderNotes();
  });

  $('btnNotesEmpty').addEventListener('click', () => {
    if (noteSearchQuery) {
      noteSearchQuery = '';
      notesSearch.value = '';
      renderNotes();
    } else {
      awaitingNewNote = true;
      prevNoteIds = new Set((state.notes || []).map((n) => n.id));
      act('newNote', { text: '' });
    }
  });

  $('btnNewNote').addEventListener('click', () => {
    awaitingNewNote = true;
    prevNoteIds = new Set((state.notes || []).map((n) => n.id));
    act('newNote', { text: '' });
  });

  $('btnSpeakNote').addEventListener('click', () => {
    triggerSpeakNote(false);
  });

  noteEditTitle.addEventListener('input', scheduleNoteSave);
  noteEditBody.addEventListener('input', scheduleNoteSave);

  $('btnNoteDone').addEventListener('click', () => closeNoteEditor(true));

  $('btnNoteSheetSpeak').addEventListener('click', () => {
    triggerSpeakNote(true);
  });

  $('btnNoteCopy').addEventListener('click', () => {
    act('copy', { text: joinNoteText(noteEditTitle.value, noteEditBody.value) });
    setStatus(noteEditorStatus, 'Copied', 'note');
  });

  $('btnNoteDelete').addEventListener('click', () => {
    const note = (state.notes || []).find((n) => n.id === activeNoteId);
    if (!note) return;
    if (autosavers['note:' + note.id]) {
      clearTimeout(autosavers['note:' + note.id].timer);
      delete autosavers['note:' + note.id];
    }
    lastDeletedNote = Object.assign({}, note);
    const id = note.id;
    act('deleteNote', { id });
    showToast('Note deleted.', {
      bad: false,
      actionLabel: 'Undo',
      onAction: () => {
        if (lastDeletedNote) {
          const restore = lastDeletedNote;
          lastDeletedNote = null;
          lastThrownNoteId = restore.id;
          act('restoreNote', { note: restore });
          renderNotes();
        }
      }
    });
    if (!prefersReduced() && !document.hidden) {
      noteEditorOverlay.classList.add('crumpling');
      setTimeout(() => {
        noteEditorOpen = false;
        activeNoteId = null;
        noteEditorOverlay.classList.remove('open', 'crumpling');
        noteEditorOverlay.hidden = true;
        noteEditorOverlay.setAttribute('aria-hidden', 'true');
        renderNotes();
      }, 280);
    } else {
      closeNoteEditor(false);
      renderNotes();
    }
  });

  $('btnNoteUndo').addEventListener('click', () => {
    if (!lastDeletedNote) return;
    const restore = lastDeletedNote;
    lastDeletedNote = null;
    lastThrownNoteId = restore.id;
    act('restoreNote', { note: restore });
    renderNotes();
  });

  // ---------------- MY WORDS (NAMES, CORRECTIONS, SNIPPETS, LEAVE OUT) ----------------
  const wordsInput1 = $('wordsInput1');
  const wordsInput2 = $('wordsInput2');
  const wordsSnippetBody = $('wordsSnippetBody');
  const wordsListEl = $('wordsList');
  const wordsCorrectedPreview = $('wordsCorrectedPreview');

  const WORDS_META = {
    names: {
      about: 'Names and special terms spelled your way.',
      p1: 'Add name…',
      empty: 'No custom names yet.'
    },
    corrections: {
      about: 'For a word Lekhani keeps getting wrong.',
      p1: 'What it hears…',
      p2: 'What to write…',
      empty: 'No corrections yet.'
    },
    snippets: {
      about: 'Expand a spoken phrase into longer text.',
      p1: 'Phrase you say…',
      p2: 'Text it types…',
      empty: 'No snippets yet.'
    },
    apart: {
      about: 'Words to always leave out (optionally only in one app).',
      p1: 'Word to leave out…',
      p2: 'App (optional)…',
      empty: 'No excluded words.'
    }
  };

  function getWordItems(kind) {
    const w = state.words || {};
    return Array.isArray(w[kind]) ? w[kind] : [];
  }

  function playCorrectionAnim(fromWord, toWord) {
    clearEl(wordsCorrectedPreview);
    const chip = el('span', 'word-chip word-strike', fromWord);
    wordsCorrectedPreview.appendChild(chip);
    if (prefersReduced() || document.hidden) {
      clearEl(wordsCorrectedPreview);
      const done = el('span', 'word-chip', toWord);
      done.style.borderBottom = '3px solid #F04E23';
      wordsCorrectedPreview.appendChild(done);
      wordsCorrectedPreview.appendChild(el('span', 'hint-text', ' — Saved'));
      return;
    }
    setTimeout(() => {
      chip.style.animation = 'wordDrop 180ms ease forwards';
      setTimeout(() => {
        clearEl(wordsCorrectedPreview);
        const done = el('span', 'word-chip', toWord);
        done.style.borderBottom = '3px solid #F04E23';
        done.style.animation = 'wordSpring 300ms cubic-bezier(0.22,1,0.36,1) both';
        wordsCorrectedPreview.appendChild(done);
        wordsCorrectedPreview.appendChild(el('span', 'hint-text', ' — Saved'));
      }, 180);
    }, 200);
  }

  function renderWords() {
    const meta = WORDS_META[activeWordsTab];
    document.querySelectorAll('.words-tab').forEach((t) => {
      const actv = t.dataset.wtab === activeWordsTab;
      t.classList.toggle('active', actv);
      t.setAttribute('aria-selected', String(actv));
    });
    $('wordsAbout').textContent = meta.about;
    wordsInput1.placeholder = meta.p1;
    wordsInput1.setAttribute('aria-label', meta.p1);
    if (activeWordsTab === 'names') {
      wordsInput2.hidden = true;
      wordsSnippetBody.hidden = true;
    } else if (activeWordsTab === 'snippets') {
      wordsInput2.hidden = true;
      wordsSnippetBody.hidden = false;
      wordsSnippetBody.placeholder = meta.p2;
    } else {
      wordsInput2.hidden = false;
      wordsSnippetBody.hidden = true;
      wordsInput2.placeholder = meta.p2;
      wordsInput2.setAttribute('aria-label', meta.p2);
    }

    const items = getWordItems(activeWordsTab);
    clearEl(wordsListEl);
    if (!items.length) {
      $('wordsEmpty').hidden = false;
      $('wordsEmptyText').textContent = meta.empty;
      renderWordsNoticedAndLearned();
      return;
    }
    $('wordsEmpty').hidden = true;

    const frag = document.createDocumentFragment();
    items.forEach((item, idx) => {
      const row = el('div', 'words-row');
      const isEditing = editingWordRow && editingWordRow.kind === activeWordsTab && editingWordRow.index === idx;

      if (isEditing) {
        const e1 = el('input', 'field-input grow-input');
        e1.type = 'text';
        let e2 = null;
        if (activeWordsTab === 'names') {
          e1.value = String(item);
        } else if (activeWordsTab === 'snippets') {
          e1.value = item[0] || '';
          e2 = el('textarea', 'field-textarea grow-input');
          e2.rows = 2;
          e2.value = item[1] || '';
        } else {
          e1.value = item[0] || '';
          e2 = el('input', 'field-input grow-input');
          e2.type = 'text';
          e2.value = item[1] || '';
          if (activeWordsTab === 'apart') e2.placeholder = 'App (optional)';
        }
        row.appendChild(e1);
        if (e2) row.appendChild(e2);
        const btns = el('div', 'btn-row');
        const bSave = el('button', 'act-btn compact orange-solid', 'Save');
        bSave.type = 'button';
        bSave.addEventListener('click', () => {
          const v1 = e1.value.trim();
          const v2 = e2 ? e2.value.trim() : '';
          if (!v1) { e1.focus(); return; }
          if (activeWordsTab !== 'names' && activeWordsTab !== 'apart' && !v2) { e2.focus(); return; }
          const next = items.slice();
          next[idx] = activeWordsTab === 'names' ? v1 : [v1, v2];
          editingWordRow = null;
          act('saveWords', { kind: activeWordsTab, items: next });
        });
        const bCancel = el('button', 'act-btn compact', 'Cancel');
        bCancel.type = 'button';
        bCancel.addEventListener('click', () => {
          editingWordRow = null;
          renderWords();
        });
        btns.appendChild(bSave);
        btns.appendChild(bCancel);
        row.appendChild(btns);
        frag.appendChild(row);
        return;
      }

      const txt = el('div', 'words-row-text');
      if (activeWordsTab === 'names') {
        txt.textContent = String(item);
      } else if (activeWordsTab === 'corrections') {
        txt.textContent = (item[0] || '') + '  →  ' + (item[1] || '');
      } else if (activeWordsTab === 'snippets') {
        txt.textContent = (item[0] || '') + '  —  ' + (item[1] || '');
      } else {
        txt.textContent = item[0] || '';
        if (item[1]) txt.appendChild(el('span', 'words-row-sub', item[1]));
      }
      row.appendChild(txt);

      const btns = el('div', 'btn-row');
      const bEdit = el('button', 'act-btn compact', 'Edit');
      bEdit.type = 'button';
      bEdit.addEventListener('click', () => {
        editingWordRow = { kind: activeWordsTab, index: idx };
        renderWords();
      });
      const bDel = el('button', 'act-btn compact danger-outline', 'Remove');
      bDel.type = 'button';
      bDel.addEventListener('click', () => {
        const next = items.filter((_, i) => i !== idx);
        act('saveWords', { kind: activeWordsTab, items: next });
      });
      btns.appendChild(bEdit);
      btns.appendChild(bDel);
      row.appendChild(btns);
      frag.appendChild(row);
    });
    wordsListEl.appendChild(frag);
    renderWordsNoticedAndLearned();
  }

  function renderWordsNoticedAndLearned() {
    const noticedSec = $('wordsNoticedSection');
    const noticedList = $('wordsNoticedList');
    const learnedSec = $('wordsLearnedSection');
    const learnedList = $('wordsLearnedList');

    if (activeWordsTab !== 'corrections') {
      noticedSec.hidden = true;
      learnedSec.hidden = true;
      return;
    }

    const noticed = Array.isArray(state.words && state.words.noticed) ? state.words.noticed : [];
    const learned = Array.isArray(state.words && state.words.learned) ? state.words.learned : [];

    clearEl(noticedList);
    if (noticed.length) {
      noticedSec.hidden = false;
      noticed.forEach((item) => {
        const heard = item[0] || '';
        const written = item[1] || '';
        const count = item[2];
        const row = el('div', 'words-row');
        const txt = el('div', 'words-row-text', heard + '  →  ' + written);
        if (count !== undefined && count !== null && Number(count) > 0) {
          txt.appendChild(el('span', 'words-row-count', '×' + count));
        }
        row.appendChild(txt);
        const btn = el('button', 'act-btn compact orange-solid', 'Learn it');
        btn.type = 'button';
        btn.addEventListener('click', () => act('acceptWord', { pair: [heard, written] }));
        row.appendChild(btn);
        noticedList.appendChild(row);
      });
    } else {
      noticedSec.hidden = true;
    }

    clearEl(learnedList);
    if (learned.length) {
      learnedSec.hidden = false;
      learned.forEach((item) => {
        const heard = item[0] || '';
        const written = item[1] || '';
        const row = el('div', 'words-row');
        row.appendChild(el('div', 'words-row-text', heard + '  →  ' + written));
        const btn = el('button', 'act-btn compact danger-outline', 'Forget');
        btn.type = 'button';
        btn.addEventListener('click', () => act('unlearnWord', { pair: [heard, written] }));
        row.appendChild(btn);
        learnedList.appendChild(row);
      });
    } else {
      learnedSec.hidden = true;
    }
  }

  document.querySelectorAll('.words-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      activeWordsTab = tab.dataset.wtab;
      editingWordRow = null;
      clearEl(wordsCorrectedPreview);
      renderWords();
    });
  });

  $('btnWordsEmpty').addEventListener('click', () => wordsInput1.focus());

  function addWordItem() {
    const v1 = wordsInput1.value.trim();
    const v2 = activeWordsTab === 'snippets' ? wordsSnippetBody.value.trim() : wordsInput2.value.trim();
    if (!v1) { wordsInput1.focus(); return; }
    if ((activeWordsTab === 'corrections' || activeWordsTab === 'snippets') && !v2) {
      (activeWordsTab === 'snippets' ? wordsSnippetBody : wordsInput2).focus();
      return;
    }
    const items = getWordItems(activeWordsTab).slice();
    const entry = activeWordsTab === 'names' ? v1 : [v1, v2];
    const next = [entry].concat(items);
    wordsInput1.value = '';
    wordsInput2.value = '';
    wordsSnippetBody.value = '';
    if (activeWordsTab === 'corrections') playCorrectionAnim(v1, v2);
    act('saveWords', { kind: activeWordsTab, items: next });
    wordsInput1.focus();
  }
  $('btnWordsAdd').addEventListener('click', addWordItem);
  wordsInput1.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      if (activeWordsTab === 'names' || activeWordsTab === 'apart') addWordItem();
      else (activeWordsTab === 'snippets' ? wordsSnippetBody : wordsInput2).focus();
    }
  });
  wordsInput2.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') addWordItem();
  });

  // ---------------- STYLE (APPS, EXCEPTIONS, CLEAN-UP, FOUR AI REWRITES) ----------------
  const stylePreview = $('stylePreview');
  const styleAppsGrid = $('styleAppsGrid');
  const styleApartChoice = $('styleApartChoice');
  const styleApartList = $('styleApartList');
  const rewritesGrid = $('rewritesGrid');
  const rewritesStatus = $('rewritesStatus');

  let rewriteDrafts = [['', ''], ['', ''], ['', ''], ['', '']];

  const CLEAN_LABELS = {
    clean: 'Leave out "uh", "um" and stutters',
    roman: 'Write Hindi and Marathi in English letters',
    grammar: 'Fix English grammar',
    marks: 'Say "comma", "full stop", "new line"',
    guess_names: 'Fix misheard names from context',
    paragraphs: 'Split long dictations into paragraphs',
    fit: 'Fit spaces and capitals into sentence',
    code: 'Code editor variable and file names'
  };

  function readRewritesFromInputs() {
    const out = [];
    for (let i = 0; i < 4; i++) {
      const a = $('rewriteName' + i);
      const b = $('rewriteBody' + i);
      out.push([
        a ? a.value.trim() : (rewriteDrafts[i][0] || ''),
        b ? b.value.trim() : (rewriteDrafts[i][1] || '')
      ]);
    }
    return out;
  }

  function saveRewritesNow() {
    const items = readRewritesFromInputs();
    rewriteDrafts = items;
    act('saveRewrites', { items });
    setStatus(rewritesStatus, 'Saved', 'rewrites');
  }

  function renderStyle() {
    const choices = Array.isArray(state.styleChoices) ? state.styleChoices : [];
    const apps = Array.isArray(state.styleApps) ? state.styleApps : [];
    const styles = state.styles || {};

    // Preview shows the chosen default/first style description dynamically (no invented names)
    const firstStyleId = apps.length ? (styles[apps[0].id] || '') : '';
    const firstChoice = choices.find((c) => c.id === firstStyleId) || choices[0];
    if (firstChoice) {
      stylePreview.textContent = firstChoice.name + (firstChoice.about ? ' — ' + firstChoice.about : '');
      if (firstChoice.id === 'formal') {
        stylePreview.style.fontWeight = '400';
        stylePreview.style.letterSpacing = '0.01em';
      } else if (firstChoice.id === 'light') {
        stylePreview.style.fontWeight = '700';
        stylePreview.style.letterSpacing = '-0.01em';
      } else if (firstChoice.id === 'small') {
        stylePreview.style.fontWeight = '600';
        stylePreview.style.letterSpacing = '0';
      } else {
        stylePreview.style.fontWeight = '800';
        stylePreview.style.letterSpacing = '-0.02em';
      }
    } else {
      stylePreview.textContent = 'Choose how your words look in each kind of app.';
    }

    clearEl(styleAppsGrid);
    apps.forEach((appObj) => {
      const row = el('div', 'style-app-row');
      const head = el('div', 'style-app-head');
      head.appendChild(el('span', 'style-app-name', appObj.name));
      if (appObj.about) head.appendChild(el('span', 'hint-text on-dark', appObj.about));
      row.appendChild(head);

      const chipRow = el('div', 'btn-row');
      choices.forEach((c) => {
        const isAct = (styles[appObj.id] || '') === c.id;
        const b = el('button', 'style-chip' + (isAct ? ' active' : ''), c.name);
        b.type = 'button';
        b.title = c.about || '';
        b.setAttribute('aria-pressed', String(isAct));
        b.addEventListener('click', () => act('saveStyle', { app: appObj.id, id: c.id }));
        chipRow.appendChild(b);
      });
      row.appendChild(chipRow);
      styleAppsGrid.appendChild(row);
    });

    // Clean-up toggles for whichever style settings exist in state.settings
    const cleanWrap = $('styleCleanSwitches');
    clearEl(cleanWrap);
    let hasClean = false;
    Object.keys(CLEAN_LABELS).forEach((key) => {
      if (Object.prototype.hasOwnProperty.call(state.settings || {}, key)) {
        hasClean = true;
        const b = el('button', 'act-btn compact');
        b.type = 'button';
        toggleBoolBtn(b, CLEAN_LABELS[key], state.settings[key]);
        b.addEventListener('click', () => act('set', { name: key, value: !state.settings[key] }));
        cleanWrap.appendChild(b);
      }
    });
    $('styleCleanSection').hidden = !hasClean;

    // Exceptions dropdown + list (uses STATE.styleKinds, NOT styleChoices)
    const kinds = Array.isArray(state.styleKinds) ? state.styleKinds : [];
    if (document.activeElement !== styleApartChoice) {
      clearEl(styleApartChoice);
      kinds.forEach((k) => {
        const opt = document.createElement('option');
        opt.value = k.id;
        opt.textContent = k.name;
        styleApartChoice.appendChild(opt);
      });
    }

    const apart = Array.isArray(state.styleApart) ? state.styleApart : [];
    clearEl(styleApartList);
    apart.forEach((pair, idx) => {
      const row = el('div', 'style-apart-row');
      const kindObj = kinds.find((k) => k.id === pair[1]);
      row.appendChild(el('span', 'shortcut-what', pair[0] + '  →  ' + (kindObj ? kindObj.name : (pair[1] || ''))));
      const btns = el('div', 'btn-row');
      const sel = el('select', 'field-select dark-select');
      sel.setAttribute('aria-label', 'Lekhani treats ' + pair[0] + ' as');
      kinds.forEach((k) => {
        const opt = document.createElement('option');
        opt.value = k.id;
        opt.textContent = k.name;
        sel.appendChild(opt);
      });
      sel.value = pair[1] || '';
      sel.addEventListener('change', () => {
        const next = apart.slice();
        next[idx] = [pair[0], sel.value];
        act('saveStyleApart', { items: next });
      });
      const bDel = el('button', 'act-btn compact', 'Remove');
      bDel.type = 'button';
      bDel.addEventListener('click', () => {
        const next = apart.filter((_, i) => i !== idx);
        act('saveStyleApart', { items: next });
      });
      btns.appendChild(sel);
      btns.appendChild(bDel);
      row.appendChild(btns);
      styleApartList.appendChild(row);
    });

    // Four AI rewrites (build once or update non-focused inputs)
    const incoming = Array.isArray(state.rewrites) ? state.rewrites : [];
    for (let i = 0; i < 4; i++) {
      if (incoming[i]) rewriteDrafts[i] = [String(incoming[i][0] || ''), String(incoming[i][1] || '')];
    }
    if (!rewritesGrid.children.length) {
      for (let i = 0; i < 4; i++) {
        const slot = el('div', 'rewrite-slot');
        slot.appendChild(el('div', 'rewrite-key', 'Ctrl+Shift+Alt+' + (i + 1)));
        const nameIn = el('input', 'field-input light-box');
        nameIn.type = 'text';
        nameIn.id = 'rewriteName' + i;
        nameIn.placeholder = 'Name';
        nameIn.setAttribute('aria-label', 'Rewrite ' + (i + 1) + ' name');
        const bodyIn = el('textarea', 'field-textarea light-box');
        bodyIn.id = 'rewriteBody' + i;
        bodyIn.rows = 3;
        bodyIn.placeholder = 'Instruction';
        bodyIn.setAttribute('aria-label', 'Rewrite ' + (i + 1) + ' instruction');
        const onEdit = () => scheduleAutosave('rewrites', saveRewritesNow);
        nameIn.addEventListener('input', onEdit);
        bodyIn.addEventListener('input', onEdit);
        slot.appendChild(nameIn);
        slot.appendChild(bodyIn);
        rewritesGrid.appendChild(slot);
      }
    }
    if (!hasPendingAutosave('rewrites')) {
      for (let i = 0; i < 4; i++) {
        const nameIn = $('rewriteName' + i);
        const bodyIn = $('rewriteBody' + i);
        if (nameIn && document.activeElement !== nameIn) nameIn.value = rewriteDrafts[i][0];
        if (bodyIn && document.activeElement !== bodyIn) bodyIn.value = rewriteDrafts[i][1];
      }
    }
  }

  $('btnAddStyleApart').addEventListener('click', () => {
    const appName = $('styleApartApp').value.trim();
    if (!appName) { $('styleApartApp').focus(); return; }
    const apart = Array.isArray(state.styleApart) ? state.styleApart.slice() : [];
    const filtered = apart.filter((p) => String(p[0]).toLowerCase() !== appName.toLowerCase());
    filtered.unshift([appName, styleApartChoice.value || '']);
    $('styleApartApp').value = '';
    act('saveStyleApart', { items: filtered });
  });

  $('btnSaveRewrites').addEventListener('click', () => {
    const flushed = flushAutosave('rewrites');
    if (!flushed) saveRewritesNow();
  });

  // ---------------- INSIGHTS (VOICE RINGS FROM state.numbers) ----------------
  const ringsGrid = $('ringsGrid');
  const insightsUnroll = $('insightsUnroll');
  const insightWaveCanvas = $('insightWaveCanvas');
  const statWords = $('statWords');
  const statSpeed = $('statSpeed');
  const statSaved = $('statSaved');

  function getNumbersSummary() {
    const n = state.numbers;
    if (!n || typeof n !== 'object') return null;
    const days = Array.isArray(n.days) ? n.days : [];
    return {
      today: n.today !== undefined ? n.today : n.words,
      total: n.total !== undefined ? n.total : null,
      speed: n.speed !== undefined ? n.speed : 0,
      saved: n.savedMinutes !== undefined ? n.savedMinutes : (n.saved !== undefined ? n.saved : 0),
      streak: n.streak !== undefined ? n.streak : 0,
      days,
      perApp: n.perApp || null
    };
  }

  function drawRingCanvas(canvas, words, seed, maxWords, isActive) {
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;
    const cx = w / 2;
    const cy = h / 2;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = isActive ? '#F04E23' : '#16181D';
    ctx.lineWidth = words > 0 ? 1.8 : 1.1;
    const ratio = maxWords > 0 ? Math.max(0.12, Math.min(1, words / maxWords)) : 0.12;
    const loops = words > 0 ? Math.max(2, Math.round(2 + ratio * 4)) : 1;

    for (let loop = 0; loop < loops; loop++) {
      const baseR = 14 + loop * 9;
      ctx.beginPath();
      for (let s = 0; s <= 48; s++) {
        const a = (s / 48) * Math.PI * 2;
        const wobble = words > 0
          ? (Math.sin(a * 3 + seed + loop) * (1.8 + ratio * 2) + Math.cos(a * 5 - seed * 0.7) * 1.2)
          : 0;
        const r = baseR + wobble;
        const x = cx + Math.cos(a) * r;
        const y = cy + Math.sin(a) * r;
        if (s === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.stroke();
    }
  }

  function drawUnrollWave(dayObj, summary, seed) {
    const ctx = insightWaveCanvas.getContext('2d');
    const w = insightWaveCanvas.width;
    const h = insightWaveCanvas.height;
    const targetWords = Number(dayObj.words) || 0;
    const speedVal = Number(summary.speed) || 0;
    const savedVal = Number(summary.saved) || 0;

    function paint(ease) {
      ctx.clearRect(0, 0, w, h);
      const bars = 68;
      const stepX = w / bars;
      ctx.strokeStyle = '#16181D';
      ctx.lineWidth = 3;
      ctx.lineCap = 'round';
      const maxBars = Math.floor(bars * ease);
      for (let i = 0; i < maxBars; i++) {
        const x = i * stepX + stepX * 0.5;
        const amp = (targetWords > 0 ? (0.2 + 0.72 * Math.abs(Math.sin(i * 0.37 + seed) * Math.cos(i * 0.14))) : 0.06) * (h * 0.42);
        ctx.beginPath();
        ctx.moveTo(x, h / 2 - amp);
        ctx.lineTo(x, h / 2 + amp);
        ctx.stroke();
      }
      statWords.textContent = String(Math.round(targetWords * ease));
      statSpeed.textContent = String(Math.round(speedVal * ease));
      statSaved.textContent = String(Math.round(savedVal * ease));
    }

    if (prefersReduced() || document.hidden) {
      paint(1);
      return;
    }
    if (rafIds.wave !== null) cancelAnimationFrame(rafIds.wave);
    const t0 = performance.now();

    function step(now) {
      if (document.hidden) {
        paint(1);
        rafIds.wave = null;
        return;
      }
      const p = Math.min(1, (now - t0) / 380);
      const ease = 1 - Math.pow(1 - p, 3);
      paint(ease);
      if (p < 1) rafIds.wave = requestAnimationFrame(step);
      else rafIds.wave = null;
    }
    rafIds.wave = requestAnimationFrame(step);
  }

  function renderInsights() {
    const summary = getNumbersSummary();
    if (!summary || (!summary.days.length && !summary.today && !summary.total)) {
      $('insightsEmpty').hidden = false;
      $('insightsBody').hidden = true;
      return;
    }
    $('insightsEmpty').hidden = true;
    $('insightsBody').hidden = false;

    const totals = $('insightsTotals');
    clearEl(totals);
    const addStat = (label, val) => {
      const box = el('div');
      box.appendChild(el('div', 'stat-label', label));
      box.appendChild(el('div', 'tabular-nums stat-val', String(val)));
      totals.appendChild(box);
    };
    if (summary.today !== undefined && summary.today !== null) addStat('Words', summary.today);
    if (summary.total !== null) addStat('Total words', summary.total);
    addStat('Speed (wpm)', summary.speed);
    addStat('Time saved (min)', summary.saved);
    addStat('Streak (days)', summary.streak);

    const days = summary.days;
    const maxWords = days.reduce((m, d) => Math.max(m, Number(d.words) || 0), 0);
    clearEl(ringsGrid);
    days.forEach((d, idx) => {
      const isAct = activeRingDay === d.day;
      const btn = el('button', 'ring-btn' + (isAct ? ' unrolled' : ''));
      btn.type = 'button';
      btn.setAttribute('aria-pressed', String(isAct));
      const cv = document.createElement('canvas');
      cv.width = 144;
      cv.height = 144;
      drawRingCanvas(cv, Number(d.words) || 0, idx * 1.13 + 0.7, maxWords, isAct);
      btn.appendChild(cv);
      btn.appendChild(el('span', 'ring-day', shortDay(d.day)));
      btn.appendChild(el('span', 'ring-count', String(d.words || 0)));
      btn.addEventListener('click', () => {
        if (activeRingDay === d.day) {
          activeRingDay = '';
          insightsUnroll.classList.remove('open');
          $('insightsHint').textContent = 'Click a voice ring to unroll';
        } else {
          activeRingDay = d.day;
          insightsUnroll.classList.add('open');
          $('insightsHint').textContent = niceDay(d.day) + ' — click again to roll up';
          $('insightDayLabel').textContent = niceDay(d.day);
          drawUnrollWave(d, summary, idx * 1.13 + 0.7);
        }
        renderInsights();
      });
      ringsGrid.appendChild(btn);
    });

    if (activeRingDay) {
      const found = days.find((d) => d.day === activeRingDay);
      if (found) {
        insightsUnroll.classList.add('open');
      } else {
        activeRingDay = '';
        insightsUnroll.classList.remove('open');
      }
    }

    // Per-app stats if provided
    const perAppWrap = $('insightsPerApp');
    const perAppList = $('insightsPerAppList');
    clearEl(perAppList);
    if (summary.perApp) {
      const entries = Array.isArray(summary.perApp)
        ? summary.perApp.map((x) => [x.app || x.name || '', x.words !== undefined ? x.words : x.count])
        : Object.keys(summary.perApp).map((k) => [k, summary.perApp[k]]);
      if (entries.length) {
        perAppWrap.hidden = false;
        entries.forEach(([k, v]) => {
          const item = el('div', 'simple-item');
          item.appendChild(el('span', '', String(k)));
          item.appendChild(el('span', 'tabular-nums', String(v)));
          perAppList.appendChild(item);
        });
      } else {
        perAppWrap.hidden = true;
      }
    } else {
      perAppWrap.hidden = true;
    }
  }

  $('btnInsightsEmpty').addEventListener('click', () => btnSpeak.click());

  // ---------------- SETTINGS ----------------
  const settingsSections = document.querySelectorAll('.settings-section');
  const micLevelCanvas = $('micLevelCanvas');
  const lookInkCanvas = $('lookInkCanvas');

  function scrollSettingsSectionToTop(sec) {
    if (!sec) return;
    requestAnimationFrame(() => {
      sec.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' });
    });
  }

  function expandSettingsSection(skey) {
    let target = null;
    settingsSections.forEach((sec) => {
      const on = sec.dataset.skey === skey;
      sec.classList.toggle('expanded', on);
      const head = sec.querySelector('.settings-word');
      if (head) head.setAttribute('aria-expanded', String(on));
      if (on) target = sec;
    });
    if (target) scrollSettingsSectionToTop(target);
  }

  settingsSections.forEach((sec) => {
    const head = sec.querySelector('.settings-word');
    head.addEventListener('click', () => {
      const wasExpanded = sec.classList.contains('expanded');
      settingsSections.forEach((s) => {
        s.classList.remove('expanded');
        const h = s.querySelector('.settings-word');
        if (h) h.setAttribute('aria-expanded', 'false');
      });
      if (!wasExpanded) {
        sec.classList.add('expanded');
        head.setAttribute('aria-expanded', 'true');
        scrollSettingsSectionToTop(sec);
      }
    });
  });

  function drawMicMeter(level) {
    const ctx = micLevelCanvas.getContext('2d');
    const w = micLevelCanvas.width;
    const h = micLevelCanvas.height;
    ctx.clearRect(0, 0, w, h);
    const isLight = !effectiveDark();
    ctx.strokeStyle = isLight ? 'rgba(22, 24, 29, 0.28)' : 'rgba(246, 243, 236, 0.32)';
    ctx.lineWidth = 4;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(4, h / 2);
    ctx.lineTo(w - 4, h / 2);
    ctx.stroke();

    const lvl = Math.max(0, Math.min(1, Number(level) || 0));
    if (lvl > 0.01) {
      ctx.strokeStyle = '#F04E23';
      ctx.beginPath();
      ctx.moveTo(4, h / 2);
      ctx.lineTo(4 + (w - 8) * lvl, h / 2);
      ctx.stroke();
    }
  }

  function formatCapturedShortcut(e) {
    if (e.key === 'Tab') return null;
    if (e.key === 'Backspace' || e.key === 'Delete') return '';
    if (['Control', 'Shift', 'Alt', 'Meta'].indexOf(e.key) !== -1) return undefined;
    if (e.metaKey) return undefined;
    const parts = [];
    if (e.ctrlKey) parts.push('Ctrl');
    if (e.shiftKey) parts.push('Shift');
    if (e.altKey) parts.push('Alt');
    if (parts.length < 2) return undefined;
    let key = e.key;
    if (key.length === 1) key = key.toUpperCase();
    else if (/^F([1-9]|1[0-2])$/i.test(key)) key = key.toUpperCase();
    else return undefined;
    if (e.ctrlKey && e.shiftKey && e.altKey && /^[1-4]$/.test(key)) {
      showToast('Ctrl+Shift+Alt+1 to 4 are reserved for AI rewrites.', { bad: true });
      return undefined;
    }
    parts.push(key);
    return parts.join('+');
  }

  function renderSettings() {
    const s = state.settings || {};
    const lists = state.lists || {};
    const mo = state.meetingOptions || {};

    // Speaking
    const modeSel = $('setModeSelect');
    if (document.activeElement !== modeSel) {
      clearEl(modeSel);
      (state.modes || []).forEach((m) => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = m.name;
        modeSel.appendChild(opt);
      });
      if (state.mode) modeSel.value = state.mode;
    }

    const micSel = $('micSelect');
    if (document.activeElement !== micSel) {
      clearEl(micSel);
      const mics = Array.isArray(lists.mics) ? lists.mics : [];
      mics.forEach((m) => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = m.name;
        micSel.appendChild(opt);
      });
      if (s.mic !== undefined) micSel.value = s.mic;
    }

    const mic = state.mic || { testing: false, text: '' };
    $('btnTestMic').disabled = !!mic.testing;
    $('btnTestMic').textContent = mic.testing ? 'Testing…' : 'Test';
    $('btnTestMic').classList.toggle('is-busy', !!mic.testing);
    $('micTestText').textContent = mic.text || '';
    drawMicMeter(mic.testing ? currentLevel : 0);

    toggleBoolBtn($('swLiveWords'), 'Show words while speaking', s.live);
    toggleBoolBtn($('swPressEnter'), 'Say "press enter"', s.say_enter);
    toggleBoolBtn($('swQuietApps'), 'Mute other sound', s.quiet);

    // Server
    $('serverChoiceRow').hidden = !lists.hasServer;
    $('btnServerCloud').classList.toggle('solid', !s.only_here);
    $('btnServerLocal').classList.toggle('solid', !!s.only_here);
    $('serverDesc').textContent = lists.hasServer && !s.only_here
      ? 'Uses your server when reachable, and falls back to this laptop offline.'
      : (lists.hasServer
        ? lists.strong ? 'Speech stays on this laptop, with the accurate model.' : 'Speech stays on this laptop. Only Try again sends that one recording to your server.'
        : 'Speech stays on this laptop and works without internet.');
    if (document.activeElement !== $('setIdleMinutes') && s.idle_minutes !== undefined) {
      $('setIdleMinutes').value = String(s.idle_minutes);
    }

    // Look
    const curTheme = s.theme || '';
    document.querySelectorAll('[data-look]').forEach((b) => {
      b.classList.toggle('solid', b.dataset.look === curTheme);
      b.setAttribute('aria-pressed', String(b.dataset.look === curTheme));
    });

    // Pill and startup
    toggleBoolBtn($('swShowPill'), 'Keep pill on screen', s.show_pill);
    toggleBoolBtn($('swSounds'), 'Beep when listening', s.sounds);
    toggleBoolBtn($('swStartup'), 'Start with Windows', s.startup);

    // Shortcuts
    const keySel = $('setKeySelect');
    if (document.activeElement !== keySel) {
      clearEl(keySel);
      (lists.keys || []).forEach((k) => {
        const opt = document.createElement('option');
        opt.value = k;
        opt.textContent = k;
        keySel.appendChild(opt);
      });
      if (s.key) keySel.value = s.key;
    }

    const recBtn = $('btnRecordKey');
    const recording = !!state.recordingKey;
    if (recBtn.classList.contains('is-recording') && !recording) keyRecordedAt = performance.now();
    recBtn.textContent = recording ? 'Press it now (Esc stops)' : 'Press a key...';
    recBtn.setAttribute('aria-pressed', String(recording));
    recBtn.classList.toggle('is-recording', recording);

    const scList = $('shortcutsList');
    if (!scList.contains(document.activeElement)) {
      clearEl(scList);
      (state.shortcuts || []).forEach((sc) => {
        const row = el('div', 'shortcut-row');
        const cap = el('input', 'shortcut-capture' + (sc.taken ? ' is-taken' : ''));
        cap.type = 'text';
        cap.readOnly = true;
        cap.value = sc.keys || 'Off';
        cap.setAttribute('aria-label', sc.what + ' shortcut');
        cap.title = 'Click and press the new keys (at least two of Ctrl, Alt, Shift plus a key). Backspace clears.';
        cap.addEventListener('keydown', (e) => {
          if (e.key === 'Escape') { cap.blur(); return; }
          const combo = formatCapturedShortcut(e);
          if (combo === null) return;
          e.preventDefault();
          if (combo !== undefined) {
            act('setShortcut', { action: sc.action, keys: combo });
            cap.blur();
          }
        });
        row.appendChild(cap);
        row.appendChild(el('span', 'shortcut-what', sc.what + (sc.taken ? ' (taken by another app)' : '')));
        if (sc.changed) {
          const defBtn = el('button', 'act-btn compact', 'Default');
          defBtn.type = 'button';
          defBtn.title = sc.standard || '';
          defBtn.addEventListener('click', () => act('resetShortcut', { action: sc.action }));
          row.appendChild(defBtn);
        }
        scList.appendChild(row);
      });
    }

    const fkList = $('fixedKeysList');
    clearEl(fkList);
    (state.fixedKeys || []).forEach((fk) => {
      const row = el('div', 'shortcut-row');
      row.appendChild(el('span', 'shortcut-key-badge', fk.keys));
      row.appendChild(el('span', 'shortcut-what', fk.what));
      fkList.appendChild(row);
    });

    // Meetings and Drive
    const drv = state.drive || { connected: false, text: '' };
    $('settingsDriveText').textContent = drv.text || '';
    $('btnDriveConnect').textContent = drv.connected ? 'Google Drive settings' : 'Connect Google Drive';
    const autoLabel = s.auto_meeting === 'start' ? 'Auto' : s.auto_meeting === 'ask' ? 'Remind' : 'Off';
    $('swSettingsAutoMeeting').textContent = 'Call notes: ' + autoLabel;
    $('swSettingsAutoMeeting').setAttribute('aria-pressed', String(s.auto_meeting === 'start'));
    toggleBoolBtn($('swSettingsMeetingPc'), 'Write down PC sound', s.meeting_pc);
    $('swSettingsDriveSave').hidden = !mo.drive;
    toggleBoolBtn($('swSettingsDriveSave'), 'Save notes to Drive', s.drive);
    $('swSettingsDriveAll').hidden = !mo.drive;
    toggleBoolBtn($('swSettingsDriveAll'), 'Save dictations & notes to Drive', s.drive_all);
    $('swSettingsTelegram').hidden = !mo.telegram;
    toggleBoolBtn($('swSettingsTelegram'), 'Send notes to Telegram', s.telegram);
    $('settingsFolderText').textContent = mo.folder ? ('Copy folder: ' + mo.folder) : 'No extra copy in a folder.';
    $('btnSettingsNoFolder').hidden = !mo.folder;
    toggleBoolBtn($('swSettingsLearnVoice'), 'Know my voice', s.learn_voice);
    $('btnSettingsForgetVoice').hidden = !(s.learn_voice || mo.voiceKnown);

    // Data and about
    $('settingsPrivacy').textContent = state.privacy || '';
    toggleBoolBtn($('swKeepHistory'), 'Keep dictations on this PC', state.keepHistory !== false && s.keep_history !== false);
    const sv = $('settingsVersion');
    sv.textContent = state.version ? ('Version ' + state.version) : '';
    sv.hidden = !state.version;
    const creditsWrap = $('settingsCredits');
    clearEl(creditsWrap);
    (state.credits || []).forEach((line) => creditsWrap.appendChild(el('p', '', line)));
  }

  // Settings listeners
  $('setModeSelect').addEventListener('change', (e) => act('mode', { id: e.target.value }));
  $('micSelect').addEventListener('change', (e) => act('set', { name: 'mic', value: e.target.value }));
  $('btnTestMic').addEventListener('click', () => act('micTest'));
  $('swLiveWords').addEventListener('click', () => act('set', { name: 'live', value: !state.settings.live }));
  $('swPressEnter').addEventListener('click', () => act('set', { name: 'say_enter', value: !state.settings.say_enter }));
  $('swQuietApps').addEventListener('click', () => act('set', { name: 'quiet', value: !state.settings.quiet }));
  $('btnServerCloud').addEventListener('click', () => act('set', { name: 'only_here', value: false }));
  $('btnServerLocal').addEventListener('click', () => act('set', { name: 'only_here', value: true }));
  $('setIdleMinutes').addEventListener('change', (e) => act('set', { name: 'idle_minutes', value: Number(e.target.value) }));

  document.querySelectorAll('[data-look]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const nextTheme = btn.dataset.look;
      const targetDark = nextTheme === 'dark' ? true : nextTheme === 'light' ? false : !!darkSchemeMQ.matches;
      const bgTarget = targetDark ? '#16181D' : '#F6F3EC';
      act('set', { name: 'theme', value: nextTheme });

      if (prefersReduced() || document.hidden) return;
      const ctx = lookInkCanvas.getContext('2d');
      const w = window.innerWidth;
      const h = window.innerHeight;
      lookInkCanvas.width = w;
      lookInkCanvas.height = h;
      const rBtn = btn.getBoundingClientRect();
      const ox = rBtn.left + rBtn.width / 2;
      const oy = rBtn.top + rBtn.height / 2;
      const maxR = Math.hypot(w, h);
      const t0 = performance.now();

      function step(now) {
        if (document.hidden) {
          ctx.clearRect(0, 0, w, h);
          rafIds.look = null;
          return;
        }
        const p = Math.max(0, Math.min(1, (now - t0) / 340));
        const ease = 1 - Math.pow(1 - p, 3);
        ctx.clearRect(0, 0, w, h);
        ctx.fillStyle = bgTarget;
        ctx.beginPath();
        ctx.arc(ox, oy, 12 + ease * maxR, 0, Math.PI * 2);
        ctx.fill();
        if (p < 1) rafIds.look = requestAnimationFrame(step);
        else {
          ctx.clearRect(0, 0, w, h);
          rafIds.look = null;
        }
      }
      if (rafIds.look !== null) cancelAnimationFrame(rafIds.look);
      rafIds.look = requestAnimationFrame(step);
    });
  });

  // Pill preview drag
  const pillStage = $('pillStage');
  const smallBarPill = $('smallBarPill');
  let pillDragging = false;
  let pillOffX = 0;
  let pillOffY = 0;
  smallBarPill.addEventListener('pointerdown', (e) => {
    pillDragging = true;
    const r = smallBarPill.getBoundingClientRect();
    pillOffX = e.clientX - r.left;
    pillOffY = e.clientY - r.top;
    try { smallBarPill.setPointerCapture(e.pointerId); } catch (_) {}
  });
  smallBarPill.addEventListener('pointermove', (e) => {
    if (!pillDragging) return;
    const stageR = pillStage.getBoundingClientRect();
    const pillR = smallBarPill.getBoundingClientRect();
    const nx = Math.max(6, Math.min(stageR.width - pillR.width - 6, e.clientX - stageR.left - pillOffX));
    const ny = Math.max(6, Math.min(stageR.height - pillR.height - 6, e.clientY - stageR.top - pillOffY));
    smallBarPill.style.left = nx + 'px';
    smallBarPill.style.top = ny + 'px';
  });
  smallBarPill.addEventListener('pointerup', () => { pillDragging = false; });

  $('swShowPill').addEventListener('click', () => act('set', { name: 'show_pill', value: !state.settings.show_pill }));
  $('swSounds').addEventListener('click', () => act('set', { name: 'sounds', value: !state.settings.sounds }));
  $('swStartup').addEventListener('click', () => act('startup', { on: !state.settings.startup }));
  $('setKeySelect').addEventListener('change', (e) => act('set', { name: 'key', value: e.target.value }));
  $('btnRecordKey').addEventListener('click', () => {
    if (state.recordingKey) act('recordKeyStop');
    else act('recordKey');
  });

  let keyRecordedAt = -1000;
  function blockMouseDuringKeyRecord(e) {
    if (!state.recordingKey) return;
    if (e.button === 1 || e.button === 3 || e.button === 4) {
      e.preventDefault();
      e.stopPropagation();
    }
  }
  window.addEventListener('mousedown', blockMouseDuringKeyRecord, true);
  window.addEventListener('mouseup', blockMouseDuringKeyRecord, true);
  window.addEventListener('auxclick', blockMouseDuringKeyRecord, true);
  $('btnDriveConnect').addEventListener('click', () => act('driveSetup'));
  $('btnSettingsGoMeetings').addEventListener('click', () => goToPage(PAGE_ID_TO_IDX.meetings));
  $('swSettingsAutoMeeting').addEventListener('click', () => {
    const order = ['off', 'ask', 'start'];
    const cur = state.settings.auto_meeting || 'off';
    const next = order[(order.indexOf(cur) + 1) % order.length];
    act('set', { name: 'auto_meeting', value: next });
  });
  $('swSettingsMeetingPc').addEventListener('click', () => act('set', { name: 'meeting_pc', value: !state.settings.meeting_pc }));
  $('swSettingsDriveSave').addEventListener('click', () => act('set', { name: 'drive', value: !state.settings.drive }));
  $('swSettingsDriveAll').addEventListener('click', () => act('set', { name: 'drive_all', value: !state.settings.drive_all }));
  $('swSettingsTelegram').addEventListener('click', () => act('set', { name: 'telegram', value: !state.settings.telegram }));
  $('btnSettingsChooseFolder').addEventListener('click', () => act('chooseFolder'));
  $('btnSettingsNoFolder').addEventListener('click', () => act('noFolder'));
  $('swSettingsLearnVoice').addEventListener('click', () => act('set', { name: 'learn_voice', value: !state.settings.learn_voice }));
  $('btnSettingsForgetVoice').addEventListener('click', () => {
    openConfirm('Delete my voice?', 'What was learned about your voice is deleted and this switches off.', 'Delete my voice', () => act('forgetVoice'));
  });

  $('swKeepHistory').addEventListener('click', () => {
    const currentlyOn = state.keepHistory !== false && state.settings.keep_history !== false;
    if (currentlyOn && state.history && state.history.length > 0) {
      openConfirm('Stop keeping dictations?', 'This also deletes all dictations saved on this PC, for good.', 'Turn off and delete', () => {
        act('keepHistory', { on: false });
      });
    } else {
      act('keepHistory', { on: !currentlyOn });
    }
  });
  $('btnForgetHistory').addEventListener('click', () => {
    openConfirm('Delete all history?', 'All saved dictations are deleted for good. Meetings and notes stay.', 'Delete all', () => {
      lastDeletedEntry = null;
      act('forgetHistory');
    });
  });
  $('btnBackupSave').addEventListener('click', () => act('backupSave'));
  $('btnBackupLoad').addEventListener('click', () => {
    openConfirm('Load a backup?', 'Your settings will be replaced by the backup. Dictionary, corrections, snippets and leave-out lists will be merged.', 'Load backup', () => {
      act('backupLoad');
    });
  });
  $('btnShowGuide').addEventListener('click', () => act('guide'));

  // ---------------- PAGE DISPATCH ----------------
  function renderCurrentPage() {
    switch (currentPage) {
      case 0: renderHome(); break;
      case 1: renderToday(); break;
      case 2: renderMeetings(); break;
      case 3: renderNotes(); break;
      case 4: renderWords(); break;
      case 5: renderStyle(); break;
      case 6: renderInsights(); break;
      case 7: renderSettings(); break;
    }
  }

  // ---------------- ESC KEY LAYERED CLOSE ----------------
  window.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (state.recordingKey || performance.now() - keyRecordedAt < 600) {  // the app hears Esc too, often before the page does
      e.preventDefault();
      return;
    }
    if (!confirmOverlay.hidden) { closeConfirm(false); e.preventDefault(); return; }
    if (menuOpen) { closeMenu(); e.preventDefault(); return; }
    if (speakOpen) {
      speakRequestedFromPage = false;
      awaitingNewEntry = false;
      act('cancel');
      e.preventDefault();
      return;
    }
    if (missSheetOpen) {
      missSheetOpen = false;
      missSheet.hidden = true;
      missSheet.setAttribute('aria-hidden', 'true');
      e.preventDefault();
      return;
    }
    if (noteEditorOpen) { closeNoteEditor(true); e.preventDefault(); return; }
    if (currentPage === PAGE_ID_TO_IDX.home && (homeCorrectMode || homeFullEditOpen || homeRetryOpen)) {
      homeCorrectMode = false;
      homeFullEditOpen = false;
      homeRetryOpen = false;
      renderHome();
      e.preventDefault();
      return;
    }
    if (currentPage === PAGE_ID_TO_IDX.today && (todayCorrectOpen || todayRetryOpen)) {
      todayCorrectOpen = false;
      todayRetryOpen = false;
      renderTodayDetailOnly();
      e.preventDefault();
      return;
    }
    if (currentPage === PAGE_ID_TO_IDX.meetings) {
      if (missChoicesOpen) { missChoicesOpen = false; $('missChoicesBar').hidden = true; e.preventDefault(); return; }
      if (meetingRenameTarget) { meetingRenameTarget = null; $('speakerRenameBar').hidden = true; e.preventDefault(); return; }
      if (meetingFolderBarOpen) { meetingFolderBarOpen = false; $('meetingFolderBar').hidden = true; e.preventDefault(); return; }
      if (meetingAgainOpen) { meetingAgainOpen = false; $('meetingAgainBar').hidden = true; e.preventDefault(); return; }
      if (meetingAskOpen) { meetingAskOpen = false; $('meetingAskRow').hidden = true; e.preventDefault(); return; }
      if (meetingOptionsOpen) { meetingOptionsOpen = false; meetingOptionsPanel.hidden = true; btnMeetingOptions.setAttribute('aria-expanded', 'false'); e.preventDefault(); return; }
      if (state.meeting) { flushAllAutosaves(); act('openMeeting', { id: '' }); e.preventDefault(); return; }
    }
    if (currentPage === PAGE_ID_TO_IDX.words && editingWordRow) {
      editingWordRow = null;
      renderWords();
      e.preventDefault();
      return;
    }
    if (currentPage === PAGE_ID_TO_IDX.settings) {
      const expanded = document.querySelector('.settings-section.expanded');
      if (expanded) {
        expanded.classList.remove('expanded');
        const h = expanded.querySelector('.settings-word');
        if (h) h.setAttribute('aria-expanded', 'false');
        e.preventDefault();
      }
    }
  });

  // Stop animations when hidden; re-sync cleanly when visible
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      cancelAllRafs();
    } else {
      syncSpeakUI();
      if (speakOpen) drawSpeakCanvas();
      renderCurrentPage();
    }
  });

  window.addEventListener('resize', () => {
    if (menuOpen) runMenuInkDrop();
    if (speakOpen) drawSpeakCanvas();
    if (currentPage === PAGE_ID_TO_IDX.today && todayViewMode === 'clock' && !todaySearch.value.trim()) drawDayClock();
  });

  if (darkSchemeMQ && typeof darkSchemeMQ.addEventListener === 'function') {
    darkSchemeMQ.addEventListener('change', () => {
      if (!state.settings || !state.settings.theme) applyPagePalette();
    });
  }

  // ---------------- INCOMING MESSAGE HANDLER ----------------
  function handleMessage(msg) {
    if (!msg || typeof msg !== 'object') return;

    if (msg.state && typeof msg.state === 'object') {
      Object.keys(msg.state).forEach((k) => {
        state[k] = msg.state[k];
      });
      applyPagePalette();
      syncSpeakUI();
      renderCurrentPage();
      // Also update home badge/update buttons even when on another page
      $('btnUpdateHome').hidden = !state.update;
      $('btnUpdateSettings').hidden = !state.update;
    }

    if (typeof msg.level === 'number') {
      currentLevel = Math.max(0, Math.min(1, msg.level));
      if (!document.hidden) {
        if (speakOpen && speakFloodProgress >= 0.99 && (state.phase === 'recording' || state.phase === 'free')) {
          drawSpeakCanvas();
        }
        if (currentPage === PAGE_ID_TO_IDX.settings && state.mic && state.mic.testing) {
          drawMicMeter(currentLevel);
          if (micDecayTimer) clearTimeout(micDecayTimer);
          micDecayTimer = setTimeout(() => drawMicMeter(0), 220);
        }
      }
    }

    if (typeof msg.live === 'string') {
      liveWords = msg.live;
      if (speakOpen) speakLive.textContent = liveWords;
    }

    if (typeof msg.tell === 'string' && msg.tell) {
      showToast(msg.tell, { bad: !!msg.bad });
    }

    if (typeof msg.go === 'string') {
      const idx = PAGE_ID_TO_IDX[msg.go];
      if (idx !== undefined) {
        if (menuOpen) closeMenu();
        goToPage(idx);
        if (msg.id) {
          if (msg.go === 'meetings') {
            act('openMeeting', { id: msg.id });
          } else if (msg.go === 'notes') {
            const shouldTalk = awaitingNewNoteForTalk;
            awaitingNewNoteForTalk = false;
            awaitingNewNote = false;
            openNoteEditor(msg.id, { focusBody: shouldTalk });
            if (shouldTalk) waitForBodyFocusAndTalk(msg.id);
          } else if (msg.go === 'settings') {
            expandSettingsSection(msg.id);
          }
        }
      }
    }

    if (Object.prototype.hasOwnProperty.call(msg, 'answer')) {
      const ans = String(msg.answer || '');
      const about = String(msg.about || '');
      if (about) {
        if (!ans) {
          $('meetingAnswerBox').hidden = true;
          $('meetingAskAnswer').textContent = '';
          missSheetOpen = false;
          missSheet.hidden = true;
        } else if (state.meeting && state.meeting.id === about && (state.meeting.running || (state.recordingMeeting && state.recordingMeeting.id === about && state.recordingMeeting.state === 'listening'))) {
          missBody.textContent = ans;
          missSheetOpen = true;
          missSheet.hidden = false;
          missSheet.setAttribute('aria-hidden', 'false');
        } else {
          $('meetingAskAnswer').textContent = ans;
          $('meetingAnswerBox').hidden = false;
        }
      } else {
        if (!ans) {
          askAllResult.hidden = true;
          btnClearAskAll.hidden = true;
          askAllAnswer.textContent = '';
          askAllPassages.value = '';
          clearEl(askAllSources);
        } else {
          askAllResult.hidden = false;
          btnClearAskAll.hidden = false;
          askAllAnswer.textContent = ans;
          const passages = String(msg.passages || '');
          askAllPassages.value = passages;
          askAllPassages.hidden = !passages;
          clearEl(askAllSources);
          (Array.isArray(msg.sources) ? msg.sources : []).forEach((src) => {
            const b = el('button', 'act-btn compact', (src.title || 'Meeting') + (src.date ? ' (' + src.date + ')' : ''));
            b.type = 'button';
            b.addEventListener('click', () => act('openMeeting', { id: src.id }));
            askAllSources.appendChild(b);
          });
        }
      }
    }
  }

  window.chrome.webview.addEventListener('message', (e) => {
    handleMessage(e && e.data);
  });

  // Initial paint (empty clean state) + signal readiness
  applyPagePalette();
  renderCurrentPage();
  syncSpeakUI();
  send('ready');
})();
