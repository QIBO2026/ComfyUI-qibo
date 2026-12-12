import { app } from "/scripts/app.js";

const NODE_NAME = "QIBOMultiAudioLoader";
const MAX_AUDIOS = 8;

const AUTOGROW_GROUPS = ["ref_audios"];
const MODE_OPTIONS = ["自动", "关闭"];
const MODE_AUTO = 0;
const MODE_OFF = MODE_OPTIONS.length - 1;

const ROW_H = 64;
const ROW_GAP = 8;
const COLS = 1;
const START_X = 20;
const HEADER_H = 62;
const GRID_ROWS = MAX_AUDIOS + 1;
const GRID_H = GRID_ROWS * ROW_H + (GRID_ROWS - 1) * ROW_GAP;
const SLOT_DOT_W = 12;
const SLOT_LABEL_W = 62;
const RIGHT_PAD = SLOT_DOT_W + SLOT_LABEL_W;
const NODE_W = 440;
const DRAG_THRESHOLD = 8;

const LONG_REF_AUDIO_SEC = 15;

function rowWidthOf(node) {
  const w = node?.size?.[0] ?? NODE_W;
  return Math.max(160, w - START_X * 2 - RIGHT_PAD);
}

const rowX = () => START_X;
const rowY = (i) => HEADER_H + i * (ROW_H + ROW_GAP);

const WIDGET_TOP_GAP = HEADER_H + GRID_H;
const WIDGET_H = 34;
const NODE_H = WIDGET_TOP_GAP + WIDGET_H + 10;
const BAR_H = 24;
const BAR_GAP = 6;
const BOTTOM_BLOCK_H = BAR_H + BAR_GAP * 2;
const MIN_NODE_W = 320;

function minHeightFor(node) {
  const n = (node?._audios || []).length;
  const used = Math.max(1, n < MAX_AUDIOS ? n + 1 : n);
  const listH = used * ROW_H + (used - 1) * ROW_GAP;
  return HEADER_H + listH + BOTTOM_BLOCK_H;
}

function bottomLayout(nodeH) {
  return { modeY: nodeH - BAR_H - BAR_GAP };
}

function clampNodeSize(node) {
  const s = node?.size;
  if (!s) return node;
  if (!(s[0] >= MIN_NODE_W)) s[0] = MIN_NODE_W;
  const minH = minHeightFor(node);
  if (!(s[1] >= minH)) s[1] = minH;
  return node;
}

function getWidget(node, name) {
  return node?.widgets?.find((w) => w.name === name) || null;
}

function isCollapsed(node) {
  return node?.flags?.collapsed === true || node?.collapsed === true;
}

function getMode(node) {
  const w = getWidget(node, "auto_link");
  if (!w) return MODE_AUTO;
  let idx = w.value;
  if (typeof idx === "string") {
    idx = MODE_OPTIONS.indexOf(idx);
    if (idx === -1) idx = MODE_AUTO;
  }
  return typeof idx === "number" && idx >= 0 && idx < MODE_OPTIONS.length ? idx : MODE_AUTO;
}

function getAudioFiles(node) {
  const w = getWidget(node, "audio_files");
  if (!w) return [];
  try {
    const parsed = JSON.parse(w.value || "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x) => typeof x === "string" && x.length > 0);
  } catch {
    return [];
  }
}

function truncateName(name, n) {
  const s = String(name || "");
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

function growOutputSlots(node, count) {
  if (typeof node.addOutput !== "function") return;
  const target = Math.max(1, Math.min(count, MAX_AUDIOS));
  try {
    while (node.outputs.length < target) {
      const idx = node.outputs.length;
      node.addOutput(`audio_${idx + 1}`, "AUDIO");
    }
  } catch (e) {
    console.warn("[QIBOMultiAudio] 扩展输出槽失败", e);
  }
}

function syncOutputSlots(node, count) {
  if (typeof node.addOutput !== "function" || typeof node.removeOutput !== "function") return;
  const want = Math.max(1, Math.min(count, MAX_AUDIOS));
  const linked = (node.outputs || []).filter((o) => (o.links || []).length > 0).length;
  const target = Math.max(want, linked);

  growOutputSlots(node, target);
  try {
    while (node.outputs.length > target) {
      node.removeOutput(node.outputs.length - 1);
    }
  } catch (e) {
    console.warn("[QIBOMultiAudio] 调整输出槽失败", e);
  }
  node.setDirtyCanvas?.(true, true);
}

function readTrims(node) {
  const w = getWidget(node, "trims");
  const names = node._audios || [];
  const out = new Array(names.length).fill(null);
  if (!w) return out;
  let raw;
  try {
    raw = JSON.parse(w.value || "[]");
  } catch {
    return out;
  }
  if (!Array.isArray(raw)) return out;
  raw.forEach((it, i) => {
    if (it && typeof it === "object" && typeof it.n === "string") {
      const idx = names.indexOf(it.n);
      if (idx >= 0 && out[idx] === null) out[idx] = normTrim(it);
      return;
    }
    if (i < out.length) out[i] = normTrim(it);
  });
  return out;
}

function normTrim(it) {
  if (!it || typeof it !== "object") return null;
  let s = Number(it.s);
  if (!Number.isFinite(s) || s < 0) s = 0;
  let e = it.e == null ? null : Number(it.e);
  if (e != null && (!Number.isFinite(e) || e <= s)) e = null;
  return s <= 0 && e == null ? null : { s, e };
}

function writeTrims(node, arr) {
  const w = getWidget(node, "trims");
  if (!w) return;
  w.value = JSON.stringify(arr.slice(0, (node._audios || []).length));
}

function trimAt(node, index) {
  return readTrims(node)[index] || { s: 0, e: null };
}

function setTrim(node, index, start, end, duration) {
  const dur = duration && duration > 0 ? duration : null;
  let s = Math.max(0, Number(start) || 0);
  let e = end == null ? null : Number(end);
  if (dur) s = Math.min(s, dur);
  if (e != null) {
    e = Math.max(0, e);
    if (dur) e = Math.min(e, dur);
    if (e <= s) {
      e = dur != null && s + 0.05 < dur ? s + 0.05 : dur;
      if (e != null && e <= s) e = null;
    }
  }
  const arr = readTrims(node);
  while (arr.length <= index) arr.push(null);
  arr[index] = s <= 0 && e == null ? null : { s, e };
  writeTrims(node, arr);
  node.setDirtyCanvas?.(true, true);
  return { s, e };
}

function realignTrims(oldNames, newNames, oldTrims) {
  const out = new Array(newNames.length).fill(null);
  const taken = new Array(oldNames.length).fill(false);
  const filled = new Array(newNames.length).fill(false);
  for (let i = 0; i < Math.min(oldNames.length, newNames.length); i++) {
    if (oldNames[i] === newNames[i]) {
      out[i] = oldTrims[i] ?? null;
      filled[i] = true;
      taken[i] = true;
    }
  }
  for (let i = 0; i < newNames.length; i++) {
    if (filled[i]) continue;
    for (let j = 0; j < oldNames.length; j++) {
      if (!taken[j] && oldNames[j] === newNames[i]) {
        out[i] = oldTrims[j] ?? null;
        filled[i] = true;
        taken[j] = true;
        break;
      }
    }
  }
  return out;
}

function pruneTrims(node, oldNamesArg, oldTrimsArg) {
  const w = getWidget(node, "trims");
  if (!w) return;
  const oldNames = oldNamesArg ?? node._prevAudios ?? [];
  const newNames = node._audios || [];
  const oldTrims = oldTrimsArg ?? readTrims(node);
  writeTrims(node, realignTrims(oldNames, newNames, oldTrims));
}

function setAudios(node, files) {
  const list = files.slice(0, MAX_AUDIOS);
  const oldNames = (node._audios || []).slice();
  const oldTrims = readTrims(node);
  node._prevAudios = oldNames;
  const w = getWidget(node, "audio_files");
  if (w) w.value = JSON.stringify(list);
  node._audios = list.slice();
  const minH = minHeightFor(node);
  if (node.size && node.size[1] < minH) node.size[1] = minH;
  if (node.size && node.size[0] < MIN_NODE_W) node.size[0] = MIN_NODE_W;
  pruneTrims(node, oldNames, oldTrims);
  (list || []).forEach((n) => {
    getAudioBuffer(node, n);
  });
  node.setDirtyCanvas(true, true);
}

function durOf(node, name) {
  const b = node?._bufs?.[name];
  if (b && typeof b.duration === "number" && b.duration > 0) return b.duration;
  const d = node?._durations?.[name];
  return typeof d === "number" && d > 0 ? d : 0;
}

function exactDurOf(node, name) {
  const b = node?._bufs?.[name];
  return b && typeof b.duration === "number" && b.duration > 0 ? b.duration : 0;
}

function getDuration(node, name) {
  const cache = (node._durations ||= {});
  if (cache[name] != null) return Promise.resolve(cache[name]);
  return new Promise((resolve) => {
    const el = new Audio();
    let done = false;
    const finish = (v) => {
      if (done) return;
      done = true;
      cache[name] = v;
      el.src = "";
      node.setDirtyCanvas?.(true, true);
      resolve(v);
    };
    el.preload = "metadata";
    el.onloadedmetadata = () => {
      const d = el.duration;
      finish(Number.isFinite(d) && d > 0 ? d : null);
    };
    el.onerror = () => finish(null);
    setTimeout(() => finish(cache[name] ?? null), 2000);
    el.src = audioUrl(name);
  });
}

function audioUrl(name) {
  return `/api/view?filename=${encodeURIComponent(name)}&type=input`;
}

let _audioCtx = null;
function ensureAudioCtx() {
  if (!_audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    _audioCtx = new AC();
  }
  if (_audioCtx.state === "suspended") _audioCtx.resume().catch(() => {});
  return _audioCtx;
}

function getAudioBuffer(node, name) {
  const cache = (node._bufs ||= {});
  if (cache[name] != null) {
    if (cache[name]?.duration && node._durations) {
      node._durations[name] = cache[name].duration;
    }
    return Promise.resolve(cache[name]);
  }
  const ctx = ensureAudioCtx();
  if (!ctx) {
    getDuration(node, name);
    return Promise.resolve(null);
  }
  return fetch(audioUrl(name))
    .then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.arrayBuffer();
    })
    .then((ab) => ctx.decodeAudioData(ab))
    .then((buf) => {
      cache[name] = { buffer: buf, duration: buf.duration };
      if (node._durations) node._durations[name] = buf.duration;
      node.setDirtyCanvas?.(true, true);
      return cache[name];
    })
    .catch(() => {
      cache[name] = null;
      getDuration(node, name);
      return null;
    });
}

function cutBuffer(ctx, src, start, end) {
  const sr = src.sampleRate;
  const total = src.length;
  let i0 = Math.round(start * sr);
  let i1 = end == null ? total : Math.round(end * sr);
  i0 = Math.max(0, Math.min(total - 1, i0));
  i1 = Math.max(i0 + 1, Math.min(total, i1));
  const len = i1 - i0;
  if (!(len > 0)) return null;
  const out = ctx.createBuffer(src.numberOfChannels, len, sr);
  for (let c = 0; c < src.numberOfChannels; c++) {
    out.getChannelData(c).set(src.getChannelData(c).subarray(i0, i1));
  }
  return out;
}

function waveformPeaks(buf, outW) {
  const n = Math.max(1, Math.floor(outW));
  const out = new Float32Array(n);
  const data = buf.getChannelData(0);
  const step = data.length / n;
  for (let i = 0; i < n; i++) {
    const s = Math.floor(i * step);
    const e = Math.min(data.length, Math.floor((i + 1) * step));
    let peak = 0;
    for (let j = s; j < e; j++) {
      const v = Math.abs(data[j]);
      if (v > peak) peak = v;
    }
    out[i] = peak;
  }
  let max = 0;
  for (let i = 0; i < n; i++) if (out[i] > max) max = out[i];
  if (max > 0) for (let i = 0; i < n; i++) out[i] /= max;
  return out;
}

function formatRulerSec(v) {
  const r = Math.round(v * 10) / 10;
  return Number.isInteger(r) ? String(r) : r.toFixed(1);
}

function pickRulerStep(dur, _width) {
  if (!(dur > 0)) return 1;
  if (dur < 1) {
    for (const c of [0.5, 0.2, 0.1]) {
      if (c <= dur) return c;
    }
    return 0.1;
  }
  return 1;
}

function pickLabelStep(dur, width) {
  if (!(dur > 0) || !(width > 0)) return 5;
  const MIN_PX = 44;
  const mult5 = [5, 10, 15, 30, 60, 120, 300, 600];
  for (const c of mult5) {
    if (c > dur) break;
    if ((c / dur) * width >= MIN_PX) return c;
  }
  for (const c of [2, 1]) {
    if ((c / dur) * width >= MIN_PX) return c;
  }
  return 1;
}

let previewing = null;

function togglePreview(node, index, name) {
  const t = trimAt(node, index);
  if (previewing && previewing.name === name && previewing.index === index) {
    stopPreview();
    return false;
  }
  stopPreview();

  const dur = durOf(node, name) || t.e || 0;
  const startSec = Math.max(0, t.s);
  const endSec = t.e != null ? t.e : dur;
  if (!(endSec > startSec)) return false;

  const ctx = ensureAudioCtx();
  const entry = {
    name, index, start: startSec, end: endSec,
    src: null, buffer: null, timer: null, mode: null, t0: 0,
  };
  previewing = entry;

  getAudioBuffer(node, name).then((info) => {
    if (previewing !== entry || !info) return;
    const full = info.buffer;
    const endClamped = Math.min(entry.end, full.duration);
    if (!(endClamped > entry.start)) {
      stopPreview();
      return;
    }
    entry.end = endClamped;

    const cut = cutBuffer(ctx, full, entry.start, entry.end);
    if (!cut) {
      stopPreview();
      return;
    }
    entry.buffer = cut;
    entry.fullBuffer = full;
    entry.cutStart = entry.start;
    entry.cutEnd = entry.end;

    const src = ctx.createBufferSource();
    src.buffer = cut;
    src.connect(ctx.destination);
    entry.src = src;
    entry.mode = "webaudio";
    entry.t0 = ctx.currentTime;
    src.start(0);
    src.onended = () => {
      if (previewing === entry) stopPreview();
    };
    node._playing = name;
    node._playingIndex = index;
    node.setDirtyCanvas?.(true, true);
  });

  return true;
}

function previewPosition() {
  if (!previewing || previewing.mode !== "webaudio" || !_audioCtx) return null;
  const el = _audioCtx.currentTime - previewing.t0 + previewing.start;
  return Math.min(el, previewing.end ?? el);
}

function stopPreview() {
  if (!previewing) return;
  const e = previewing;
  previewing = null;
  if (e.timer) {
    clearInterval(e.timer);
    e.timer = null;
  }
  try {
    e.src?.stop?.();
    e.src?.disconnect?.();
  } catch {
    /* 忽略 */
  }
  const g = window.app?.graph;
  if (g?._nodes) {
    for (const n of g._nodes) {
      if (n._playing || n._playingIndex != null) {
        n._playing = null;
        n._playingIndex = null;
        n.setDirtyCanvas?.(true, true);
      }
    }
  }
}

function findAudioAutogrow(node, onlyGroups = null) {
  const ag = node?.comfyDynamic?.autogrow;
  if (!ag) return null;
  const wanted = onlyGroups && onlyGroups.length ? onlyGroups : AUTOGROW_GROUPS;

  for (const prefix of wanted) {
    const info = ag[prefix];
    if (!info) continue;
    const specs = info?.inputSpecs || [];
    if (!specs.length) continue;
    if (!specs.some((s) => String(s.type).toUpperCase().includes("AUDIO"))) continue;
    return { prefix, info };
  }
  return null;
}

function getLink(graph, id) {
  if (!graph || id == null) return null;
  const links = graph.links;
  if (!links) return null;
  if (typeof links.get === "function") return links.get(id) ?? null;
  return links[id] ?? null;
}

function targetIdOf(link) {
  return link?.target_id ?? link?.targetNode?.id ?? null;
}

function isGroupSlot(groupPrefix, fullName) {
  return typeof fullName === "string" && fullName.startsWith(groupPrefix + ".");
}

function slotLocalName(groupPrefix, info, ordinal) {
  const names = info?.names;
  if (Array.isArray(names) && names.length) {
    return names[ordinal] ?? `${info?.inputSpecs?.[0]?.name ?? "audio"}_${ordinal + 1}`;
  }
  const p = info?.prefix;
  const base = typeof p === "string" && p.length
    ? p
    : `${(info?.inputSpecs?.[0]?.name ?? groupPrefix)}_`;
  const start = (info?.min ?? 0) > 0 ? info.min : 0;
  return `${base}${start + ordinal}`;
}

function findAutogrowSlot(node, groupPrefix, info, ordinal) {
  const want = `${groupPrefix}.${slotLocalName(groupPrefix, info, ordinal)}`;
  for (let i = 0; i < node.inputs.length; i++) {
    if (node.inputs[i].name === want) return i;
  }
  return -1;
}

function findLastAutogrowSlot(node, groupPrefix) {
  for (let i = node.inputs.length - 1; i >= 0; i--) {
    if (isGroupSlot(groupPrefix, node.inputs[i].name)) return i;
  }
  return -1;
}

function ordinalOfSlot(groupPrefix, info, fullName) {
  if (!isGroupSlot(groupPrefix, fullName)) return null;
  const names = info?.names;
  const local = fullName.slice(groupPrefix.length + 1);
  if (Array.isArray(names) && names.length) {
    const i = names.indexOf(local);
    if (i !== -1) return i;
  }
  for (let ord = 0; ord < (info?.max ?? 16) + 1; ord++) {
    if (slotLocalName(groupPrefix, info, ord) === local) return ord;
  }
  return null;
}

function linksIntoSlot(graph, nodeId, slotIndex) {
  const out = [];
  const links = graph?.links;
  if (!links) return out;
  const visit = (l) => {
    if (!l) return;
    const tid = l.target_id ?? l.targetNode?.id;
    const ts = l.target_slot ?? l.targetSlot;
    if (tid === nodeId && ts === slotIndex) out.push(l);
  };
  if (typeof links.forEach === "function") {
    links.forEach((v, k) => visit(v ?? (typeof links.get === "function" ? links.get(k) : null)));
  } else {
    for (const k in links) visit(links[k]);
  }
  return out;
}

function removeLinkHard(graph, link) {
  if (!graph || !link) return false;
  let gone = false;
  try {
    if (typeof link.disconnect === "function") {
      link.disconnect(graph);
      gone = getLink(graph, link.id) == null;
    }
  } catch (e) {
    /* 走兜底 */
  }
  if (!gone) {
    try {
      if (typeof graph.removeLink === "function") {
        graph.removeLink(link);
        gone = getLink(graph, link.id) == null;
      }
    } catch (e) {
      /* 继续兜底 */
    }
  }
  if (!gone) {
    try {
      if (typeof graph.links?.delete === "function") graph.links.delete(link.id);
      else if (graph.links) delete graph.links[link.id];
      graph.incrementVersion?.();
      gone = true;
    } catch (e) {
      console.warn("[QIBOMultiAudio] 清理残留连线失败", e);
    }
  }
  if (!gone) return false;
  const origin = graph.getNodeById?.(link.origin_id);
  const target = graph.getNodeById?.(link.target_id);
  const arr = origin?.outputs?.[link.origin_slot]?.links;
  if (Array.isArray(arr)) {
    const at = arr.indexOf(link.id);
    if (at !== -1) arr.splice(at, 1);
  }
  const tin = target?.inputs?.[link.target_slot];
  if (tin && (tin.link === link.id || tin.link == null)) tin.link = null;
  return true;
}

function disconnectSlot(node, slotIndex) {
  const graph = node.graph || app.graph;
  const inp = node.inputs?.[slotIndex];
  if (!graph || !inp) return;

  const doomed = linksIntoSlot(graph, node.id, slotIndex);
  if (typeof node.disconnectInput === "function") {
    try {
      node.disconnectInput(slotIndex, true);
    } catch (e) {
      console.warn("[QIBOMultiAudio] 断开失败", e);
    }
  }
  for (const link of doomed) {
    if (getLink(graph, link.id)) removeLinkHard(graph, link);
  }
  if (inp.link != null && !getLink(graph, inp.link)) inp.link = null;
  node.setDirtyCanvas?.(true, true);
}

function connectSlot(srcNode, outSlot, dstNode, dstSlotIndex) {
  const inp = dstNode.inputs?.[dstSlotIndex];
  if (!inp || !srcNode.outputs?.[outSlot]) return false;

  const graph = srcNode.graph || app.graph;
  const existing = linksIntoSlot(graph, dstNode.id, dstSlotIndex);
  if (existing.length) {
    const sameOrigin =
      existing.length === 1 &&
      (existing[0].origin_id ?? null) === srcNode.id &&
      (existing[0].origin_slot ?? null) === outSlot;
    if (sameOrigin) return true;
    disconnectSlot(dstNode, dstSlotIndex);
  }

  if (typeof srcNode.connect === "function") {
    try {
      srcNode.connect(outSlot, dstNode, dstSlotIndex);
      if (inp.link != null) return true;
    } catch (e) {
      console.warn("[QIBOMultiAudio] connect 失败", e);
    }
  }
  if (typeof srcNode.connectSlots === "function") {
    try {
      srcNode.connectSlots(srcNode.outputs[outSlot], inp, dstNode);
      if (inp.link != null) return true;
    } catch (e) {
      console.warn("[QIBOMultiAudio] connectSlots 失败", e);
    }
  }
  console.warn("[QIBOMultiAudio] 建链未生效", outSlot, "->", dstNode.type, inp.name);
  return false;
}

function pruneDanglingOutputLinks(node) {
  const graph = node.graph || app.graph;
  const links = graph?.links;
  if (!links) return 0;
  const n = (node.outputs || []).length;

  const bad = [];
  const visit = (l) => {
    if (!l) return;
    if ((l.origin_id ?? null) !== node.id) return;
    if ((l.origin_slot ?? 0) >= n) bad.push(l);
  };
  if (typeof links.forEach === "function") {
    links.forEach((v, k) => visit(v ?? links.get?.(k)));
  } else {
    for (const k in links) visit(links[k]);
  }

  let removed = 0;
  for (const l of bad) {
    if (removeLinkHard(graph, l)) removed++;
  }
  if (removed) {
    console.warn(`[QIBOMultiAudio] 清理了 ${removed} 条悬空连线`);
  }
  return removed;
}

let graphLoadDepth = 0;
let loadWatchdog = null;

function graphBusy() {
  return graphLoadDepth > 0;
}

function beginGraphLoad() {
  graphLoadDepth++;
  if (loadWatchdog) clearTimeout(loadWatchdog);
  loadWatchdog = setTimeout(() => {
    loadWatchdog = null;
    if (graphLoadDepth > 0) {
      console.warn("[QIBOMultiAudio] 未收到载入结束信号，强制解除载入保护");
      graphLoadDepth = 0;
    }
    scheduleSettle();
  }, 15000);
}

function endGraphLoad() {
  graphLoadDepth = Math.max(0, graphLoadDepth - 1);
  if (graphLoadDepth === 0) {
    if (loadWatchdog) {
      clearTimeout(loadWatchdog);
      loadWatchdog = null;
    }
    scheduleSettle();
  }
}

let settleTimer = null;
let settlePass = 0;

function scheduleSettle() {
  if (settleTimer) clearTimeout(settleTimer);
  settlePass = 0;
  const NEXT = [260, 900, 2200];
  const step = () => {
    settleTimer = null;
    if (graphBusy()) return;
    const g = app?.graph;
    if (!g) return;
    for (const n of g._nodes || []) {
      if (n.type !== NODE_NAME) continue;
      try {
        settleLoader(n);
      } catch (e) {
        console.warn("[QIBOMultiAudio] 载入后收口失败", e);
      }
    }
    settlePass++;
    if (settlePass < NEXT.length + 1) {
      settleTimer = setTimeout(step, NEXT[settlePass - 1] ?? 900);
    }
  };
  settleTimer = setTimeout(step, 50);
}

function settleLoader(node) {
  const graph = node.graph || app.graph;
  if (!graph) return;
  if (!(graph._nodes || []).includes(node)) return;

  const files = getAudioFiles(node);
  pruneDanglingOutputLinks(node);

  if (files.length === 0) return;
  syncConnections(node, { force: true });
  pruneDanglingOutputLinks(node);
}

function collectTargets(node) {
  const graph = node.graph || app.graph;
  if (!graph) return [];

  const mode = getMode(node);
  if (mode === MODE_OFF) return [];

  const candidates = (graph._nodes || []).filter(
    (n) => n.type !== NODE_NAME && findAudioAutogrow(n)
  );
  if (candidates.length === 0) return [];

  const linked = new Set();
  for (const out of node.outputs || []) {
    for (const lid of out.links || []) {
      const tid = targetIdOf(getLink(graph, lid));
      if (tid != null) linked.add(tid);
    }
  }
  return [...candidates].sort((a, b) => Number(linked.has(b.id)) - Number(linked.has(a.id)));
}

function syncOneTarget(node, target, count) {
  const graph = node.graph || app.graph;
  if (!graph) return;

  const ag = findAudioAutogrow(target);
  if (!ag) return;
  const { prefix, info } = ag;
  const cap = Math.min(count, info?.max ?? MAX_AUDIOS, MAX_AUDIOS);

  for (let i = 0; i < cap; i++) {
    let idx = findAutogrowSlot(target, prefix, info, i);
    if (idx === -1) continue;
    connectSlot(node, i, target, idx);
  }

  const snapshot = target.inputs.slice();
  for (const inp of snapshot) {
    if (!isGroupSlot(prefix, inp.name)) continue;
    const ord = ordinalOfSlot(prefix, info, inp.name);
    if (ord === null || ord < cap) continue;
    const idx = target.inputs.indexOf(inp);
    if (idx !== -1) disconnectSlot(target, idx);
  }

  target.setDirtyCanvas?.(true, true);
}

function syncConnections(node, opts = {}) {
  if (!opts.force && graphBusy()) {
    node.__qiboNeedSettle = true;
    return;
  }
  const files = getAudioFiles(node);
  if (files.length === 0) {
    const graph = node.graph || app.graph;
    const targets = collectTargets(node);
    for (const t of targets) {
      const ag = findAudioAutogrow(t);
      if (!ag) continue;
      for (const inp of t.inputs?.slice() || []) {
        if (!isGroupSlot(ag.prefix, inp.name)) continue;
        const idx = t.inputs.indexOf(inp);
        if (idx === -1) continue;
        const mine = linksIntoSlot(graph, t.id, idx).some(
          (l) => (l.origin_id ?? null) === node.id
        );
        if (mine || inp.link != null) disconnectSlot(t, idx);
      }
    }
    syncOutputSlots(node, 1);
    return;
  }

  const targets = collectTargets(node);
  if (targets.length === 0) {
    syncOutputSlots(node, files.length);
    return;
  }

  growOutputSlots(node, files.length);
  for (const t of targets) syncOneTarget(node, t, files.length);
  syncOutputSlots(node, files.length);
}

function syncAllLoaders() {
  const graph = app.graph;
  if (!graph) return;
  if (graphBusy()) {
    scheduleSettle();
    return;
  }
  for (const n of graph._nodes || []) {
    if (n.type !== NODE_NAME) continue;
    if (getAudioFiles(n).length === 0) continue;
    syncConnections(n);
  }
}

async function uploadOne(file) {
  const fd = new FormData();
  fd.append("image", file);
  fd.append("type", "input");
  const res = await fetch("/upload/image", { method: "POST", body: fd });
  if (!res.ok) throw new Error(await res.text());
  const data = await res.json();
  return data.subfolder ? `${data.subfolder}/${data.name}` : data.name;
}

function identityOrder(count) {
  const o = [];
  for (let i = 0; i < count; i++) o.push(i);
  return o;
}

function computeOrder(count, from, to) {
  if (to == null || to < 0 || to >= count || to === from) return null;
  return applyMove(identityOrder(count), from, to);
}

function applyMove(order, from, to) {
  const o = order.slice();
  o.splice(to, 0, o.splice(from, 1)[0]);
  return o;
}

function reorderList(list, from, to) {
  const next = list.slice();
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

app.registerExtension({
  name: "QIBO.MultiAudioUI",

  beforeConfigureGraph() {
    beginGraphLoad();
  },

  afterConfigureGraph() {
    endGraphLoad();
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_NAME) {
      const origTargetCreated = nodeType.prototype.onNodeCreated;
      nodeType.prototype.onNodeCreated = function () {
        const r = origTargetCreated ? origTargetCreated.apply(this, arguments) : undefined;
        setTimeout(() => {
          if (findAudioAutogrow(this)) syncAllLoaders();
        }, 80);
        return r;
      };
      return;
    }

    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = origCreated ? origCreated.apply(this, arguments) : undefined;
      this._audios = [];
      this._gridPos = null;
      this._hoverCell = -1;
      this._press = null;
      this._drag = null;
      this._anim = null;
      this._shownOrder = null;
      this._animRaf = null;

      this.size[0] = NODE_W;
      this.size[1] = NODE_H;

      syncOutputSlots(this, getAudioFiles(this).length || 1);

      const modeWidget = getWidget(this, "auto_link");
      if (modeWidget && typeof modeWidget.value === "number" && !MODE_OPTIONS[modeWidget.value]) {
        modeWidget.value = MODE_AUTO;
      }

      const hideWidget = (name) => {
        const w = getWidget(this, name);
        if (!w) return;
        w.dontHide = true;
        w.hidden = true;
        w.computeSize = () => [0, 0];
        w.draw = () => {};
      };
      hideWidget("audio_files");
      hideWidget("trims");
      if (modeWidget) {
        modeWidget.hidden = true;
        modeWidget.computeSize = () => [0, 0];
        modeWidget.draw = () => {};
      }

      (this._audios || []).forEach((n) => getAudioBuffer(this, n));

      return r;
    };

    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const r = origConfigure ? origConfigure.apply(this, arguments) : undefined;

      const w = getWidget(this, "audio_files");
      if ((!w || !w.value || w.value === "[]") && this.properties?.audio_files) {
        if (w) w.value = this.properties.audio_files;
      }
      this._audios = getAudioFiles(this).slice();
      this._prevAudios = this._audios.slice();

      const tw = getWidget(this, "trims");
      if ((!tw || !tw.value || tw.value === "[]") && this.properties?.trims) {
        if (tw) tw.value = this.properties.trims;
      }
      this._durations = {};
      (this._audios || []).forEach((n) => getAudioBuffer(this, n));

      if (!graphBusy()) {
        const linkedCount = (this.outputs || []).filter((o) => (o.links || []).length > 0).length;
        syncOutputSlots(this, Math.max(this._audios.length, linkedCount));
      }

      clampNodeSize(this);
      if (this.size[0] < NODE_W) this.size[0] = NODE_W;
      this.setDirtyCanvas?.(true, true);

      if (graphBusy()) {
        this.__qiboNeedSettle = true;
      } else {
        setTimeout(() => syncConnections(this), 0);
      }
      return r;
    };

    const origResize = nodeType.prototype.onResize;
    nodeType.prototype.onResize = function (size) {
      const r = origResize ? origResize.apply(this, arguments) : undefined;
      clampNodeSize(this);
      this.setDirtyCanvas?.(true, true);
      return r;
    };

    const origSerialize = nodeType.prototype.onSerialize;
    nodeType.prototype.onSerialize = function () {
      if (this.properties) {
        this.properties.audio_files = getWidget(this, "audio_files")?.value ?? "[]";
        this.properties.trims = getWidget(this, "trims")?.value ?? "[]";
      }
      return origSerialize ? origSerialize.apply(this, arguments) : this;
    };

    const origMenu = nodeType.prototype.getNodeMenuItems;
    nodeType.prototype.getNodeMenuItems = function (opts) {
      const items = origMenu ? origMenu.apply(this, arguments) : [];

      items.push({
        content: "🔗 重新自动连线",
        callback: () => {
          syncConnections(this);
          this.setDirtyCanvas(true, true);
        },
      });

      const trimsNow = readTrims(this);
      const trimmedIdx = trimsNow.findIndex((t) => t !== null);
      if (trimmedIdx >= 0) {
        items.push({
          content: "↺ 重置所有裁剪区间（恢复整段）",
          callback: () => {
            writeTrims(this, []);
            this.setDirtyCanvas(true, true);
          },
        });
        const trimmedList = (this._audios || [])
          .map((n, i) => ({ n, i }))
          .filter((x) => trimsNow[x.i] !== null);
        if (trimmedList.length) {
          items.push({
            content: "✂ 重置某条音频的裁剪区间",
            callback: () =>
              items.push(
                ...trimmedList.map((x) => ({
                  content: `　#${x.i + 1} ${truncateName(x.n, 16)}`,
                  callback: () => {
                    const arr = readTrims(this);
                    arr[x.i] = null;
                    writeTrims(this, arr);
                    this.setDirtyCanvas(true, true);
                  },
                }))
              ),
          });
        }
      }

      items.push({
        content: "⛓ 断开本节点的全部连线",
        callback: () => {
          const graph = this.graph || app.graph;
          for (const out of this.outputs || []) {
            for (const lid of [...(out.links || [])]) {
              const link = getLink(graph, lid);
              if (!link) continue;
              const tid = targetIdOf(link);
              const tnode = tid != null ? graph.getNodeById(tid) : null;
              if (tnode && tnode.inputs) {
                const idx = tnode.inputs.findIndex((x) => x.link === lid);
                if (idx !== -1) disconnectSlot(tnode, idx);
              }
            }
          }
          this.setDirtyCanvas(true, true);
        },
      });
      return items;
    };

    const GRID = { rowH: ROW_H, gap: ROW_GAP, cols: COLS, startX: START_X, startY: HEADER_H };

    const origDraw = nodeType.prototype.onDrawForeground;
    nodeType.prototype.onDrawForeground = function (ctx) {
      origDraw?.apply(this, arguments);

      if (isCollapsed(this)) return;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, this.size[0], this.size[1]);
      ctx.clip();

      const audios = this._audios || [];
      const { rowH, gap, startX, startY } = GRID;
      const rowW = rowWidthOf(this);
      this._gridPos = { ...GRID, rowW };

      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";

      let linked = 0;
      const graph = this.graph || app.graph;
      for (const out of this.outputs || []) {
        const hasLive = (out.links || []).some((lid) => getLink(graph, lid));
        if (hasLive) linked++;
      }

      const centerX = startX + rowW / 2;

      ctx.fillStyle = "#8fd0ff";
      ctx.font = "bold 13px Arial";
      ctx.fillText(`参考音频 ${audios.length}/${MAX_AUDIOS}   已连线 ${linked}`, centerX, startY - 34);

      const dragging = !!this._drag;
      ctx.fillStyle = dragging
        ? "#ffd479"
        : linked === audios.length && audios.length > 0
          ? "#8fe08f"
          : "#c8c8c8";
      ctx.font = "12px Arial";
      ctx.fillText(
        audios.length === 0
          ? `点击下方 + 添加音频（可多选，最多 ${MAX_AUDIOS} 个）`
          : dragging
            ? "松开放置 · 顺序改变后连线会自动跟随"
            : linked === audios.length
              ? `✓ 已连接多音频节点 · 可拖动音频调顺序`
              : `还有 ${audios.length - linked} 个未连接`,
        centerX,
        startY - 16
      );

      const count = audios.length;
      const drag = this._drag;
      const targetOrder =
        (drag ? computeOrder(count, drag.from, drag.to) : null) || identityOrder(count);
      const anim = this._anim;
      const fromOrder = anim ? anim.fromOrder : targetOrder;
      const toOrder = anim ? anim.toOrder : targetOrder;
      const t = anim ? anim.t : 1;

      const cx = () => startX;
      const cy = (i) => startY + i * (rowH + gap);

      for (let i = 0; i < count; i++) {
        const slotFrom = fromOrder.indexOf(i);
        const slotTo = toOrder.indexOf(i);
        const x = cx();
        const y = cy(slotFrom) + (cy(slotTo) - cy(slotFrom)) * t;

        const isHover = this._hoverCell === i;
        const isGrabbed = !!drag && drag.from === i;
        const isShifted = slotFrom !== slotTo;

        ctx.fillStyle = isGrabbed ? "rgba(20,26,34,0.5)" : isShifted ? "#223244" : isHover ? "#3a3a3a" : "#1d2530";
        ctx.beginPath();
        ctx.roundRect(x, y, rowW, rowH, 6);
        ctx.fill();
        ctx.strokeStyle = isGrabbed
          ? "#6f7c88"
          : isShifted
            ? "#5fe08f"
            : isHover
              ? "#7fbfff"
              : "#4a7fb5";
        ctx.lineWidth = isShifted || isHover ? 2 : 1;
        if (isGrabbed) ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);

        const name = audios[i];
        const tr = trimAt(this, i);
        const dur = exactDurOf(this, name);
        const playing = this._playingIndex === i;

        const TOPBAR_H = 16;
        const RULER_H = 13;
        const FILEBAR_H = 14;
        const waveTop = y + TOPBAR_H;
        const waveH = rowH - TOPBAR_H - RULER_H - FILEBAR_H;
        const waveX = x + 8;
        const waveW = rowW - 16;
        const rulerY = waveTop + waveH;

        ctx.fillStyle = "rgba(220,230,240,0.85)";
        ctx.font = "11px Arial";
        ctx.textAlign = "left";
        ctx.fillText(truncateName(name, 60), x + 8, y + rowH - 4);

        ctx.fillStyle = "rgba(255,255,255,0.05)";
        ctx.beginPath();
        ctx.roundRect(waveX, waveTop, waveW, waveH, 3);
        ctx.fill();

        const bufInfo = (this._bufs || {})[name];
        if (bufInfo?.buffer) {
          const peaks = waveformPeaks(bufInfo.buffer, Math.round(waveW));
          const mid = waveTop + waveH / 2;
          const half = waveH / 2 - 1;
          ctx.strokeStyle = "rgba(150,200,240,0.85)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          const nCols = peaks.length;
          for (let i = 0; i < nCols; i++) {
            const px = waveX + (i / Math.max(1, nCols)) * waveW;
            const h = Math.max(0.5, peaks[i] * half);
            ctx.moveTo(px, mid - h);
            ctx.lineTo(px, mid + h);
          }
          ctx.stroke();
        }

        if (dur > 0) {
          const sx = waveX + (tr.s / dur) * waveW;
          const ex = tr.e != null ? waveX + (tr.e / dur) * waveW : waveX + waveW;

          ctx.fillStyle = "rgba(0,0,0,0.45)";
          ctx.fillRect(waveX, waveTop, Math.max(0, sx - waveX), waveH);
          ctx.fillRect(Math.min(ex, waveX + waveW), waveTop, Math.max(0, waveX + waveW - ex), waveH);
          ctx.fillStyle = "rgba(143,224,143,0.16)";
          ctx.fillRect(sx, waveTop, Math.max(0, ex - sx), waveH);

          const dragStart = this._dragTrim?.index === i && this._dragTrim.which === "s";
          const dragEnd = this._dragTrim?.index === i && this._dragTrim.which === "e";

          ctx.strokeStyle = dragStart ? "#ffd479" : "#8fe08f";
          ctx.lineWidth = dragStart ? 3 : 2;
          ctx.beginPath();
          ctx.moveTo(sx, waveTop);
          ctx.lineTo(sx, waveTop + waveH);
          ctx.stroke();
          ctx.fillStyle = dragStart ? "#ffd479" : "#8fe08f";
          ctx.beginPath();
          ctx.moveTo(sx, waveTop);
          ctx.lineTo(sx - 5, waveTop - 7);
          ctx.lineTo(sx + 5, waveTop - 7);
          ctx.closePath();
          ctx.fill();

          ctx.strokeStyle = dragEnd ? "#ffd479" : "#8fd0ff";
          ctx.lineWidth = dragEnd ? 3 : 2;
          ctx.beginPath();
          ctx.moveTo(ex, waveTop);
          ctx.lineTo(ex, waveTop + waveH);
          ctx.stroke();
          ctx.fillStyle = dragEnd ? "#ffd479" : "#8fd0ff";
          ctx.beginPath();
          ctx.moveTo(ex, waveTop + waveH);
          ctx.lineTo(ex - 5, waveTop + waveH + 7);
          ctx.lineTo(ex + 5, waveTop + waveH + 7);
          ctx.closePath();
          ctx.fill();

          if (playing && previewing) {
            const t = previewPosition();
            if (t != null) {
              const span = Math.max(0.001, (tr.e ?? dur) - tr.s);
              const px = sx + ((t - tr.s) / span) * (ex - sx);
              if (px >= sx && px <= ex) {
                ctx.fillStyle = "#ffd479";
                ctx.fillRect(px - 1, waveTop, 2, waveH);
              }
            }
          }
        } else {
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillStyle = "rgba(150,170,190,0.75)";
          ctx.font = "11px Arial";
          ctx.fillText("读取中…", x + rowW / 2, waveTop + waveH / 2);
          ctx.textBaseline = "alphabetic";
        }

        ctx.fillStyle = "rgba(255,255,255,0.55)";
        ctx.font = "bold 11px Arial";
        ctx.textAlign = "left";
        ctx.fillText(String(i + 1), x + 8, y + 11);
        if (dur > 0) {
          if (playing && previewing) {
            const cur = previewPosition();
            if (cur != null) {
              ctx.fillStyle = "#ffd479";
              ctx.font = "bold 10px Arial";
              ctx.textAlign = "center";
              ctx.fillText(`▶ ${formatRulerSec(cur)}秒`, x + rowW / 2, y + 11);
            }
          }
          if (!(playing && previewing && previewPosition() != null)) {
            const tooLong = dur > LONG_REF_AUDIO_SEC;
            ctx.fillStyle = tooLong ? "#ff9d5c" : "rgba(160,185,210,0.9)";
            ctx.font = tooLong ? "bold 10px Arial" : "10px Arial";
            ctx.textAlign = "center";
            ctx.fillText(
              tooLong ? `${formatRulerSec(dur)}秒 ⚠` : `${formatRulerSec(dur)}秒`,
              x + rowW / 2,
              y + 11
            );
          }
          const seg =
            tr.e != null
              ? `${tr.s.toFixed(2)}秒 → ${tr.e.toFixed(2)}秒`
              : tr.s > 0
                ? `${tr.s.toFixed(2)}秒 → 结尾`
                : "整段";
          ctx.fillStyle = tr.e != null || tr.s > 0 ? "#8fe08f" : "#7d8894";
          ctx.font = "10px Arial";
          ctx.textAlign = "right";
          ctx.fillText(seg, x + rowW - 8, y + 11);
        }

        if (dur > 0) {
          const tickStep = pickRulerStep(dur, waveW);
          const labelStep = pickLabelStep(dur, waveW);
          const ticks = Math.floor(dur / tickStep + 1e-6);
          const labelEvery = Math.max(1, Math.round(labelStep / tickStep));

          ctx.font = "8px Arial";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";

          const drawTick = (sec, labeled, isEnd, skipLine = false) => {
            const px = waveX + (sec / dur) * waveW;
            if (!skipLine) {
              ctx.strokeStyle = labeled ? "rgba(165,190,215,0.9)" : "rgba(115,135,155,0.35)";
              ctx.lineWidth = 1;
              ctx.beginPath();
              ctx.moveTo(px, rulerY + 1);
              ctx.lineTo(px, rulerY + (labeled ? 5 : 2.5));
              ctx.stroke();
            }
            if (!labeled) return;
            const lx = isEnd ? Math.min(px, x + rowW - 16) : px;
            ctx.fillStyle = "rgba(205,220,235,0.95)";
            ctx.fillText(`${formatRulerSec(sec)}秒`, lx, rulerY + 9);
          };

          for (let k = 0; k < ticks; k++) {
            const sec = k * tickStep;
            drawTick(sec, k % labelEvery === 0, false);
          }
          const lastPx = ticks > 0 ? waveX + ((ticks * tickStep) / dur) * waveW : -1;
          const endPx = waveX + waveW;
          drawTick(dur, true, true, Math.abs(endPx - lastPx) < 1);
          ctx.textBaseline = "alphabetic";
        }

        if (!drag) {
          const bx = x + rowW - 14;
          const by = y + 12;
          ctx.fillStyle = "#e04b4b";
          ctx.beginPath();
          ctx.arc(bx, by, 9, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = "#fff";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(bx - 4, by - 4);
          ctx.lineTo(bx + 4, by + 4);
          ctx.moveTo(bx + 4, by - 4);
          ctx.lineTo(bx - 4, by + 4);
          ctx.stroke();
        }
      }

      if (count < MAX_AUDIOS) {
        const ax = cx();
        const ay = cy(count);
        const isHover = this._hoverCell === count;
        ctx.fillStyle = isHover ? "#3a3a3a" : "#2a2a2a";
        ctx.beginPath();
        ctx.roundRect(ax, ay, rowW, rowH, 6);
        ctx.fill();
        ctx.strokeStyle = isHover ? "#7fbfff" : "#4a4a4a";
        ctx.lineWidth = isHover ? 2 : 1;
        ctx.stroke();
        ctx.strokeStyle = isHover ? "#8fd0ff" : "#666";
        ctx.lineWidth = 3;
        const cxm = ax + rowW / 2;
        const cym = ay + rowH / 2;
        const r = 14;
        ctx.beginPath();
        ctx.moveTo(cxm - r, cym);
        ctx.lineTo(cxm + r, cym);
        ctx.moveTo(cxm, cym - r);
        ctx.lineTo(cxm, cym + r);
        ctx.stroke();
        ctx.fillStyle = "#888";
        ctx.font = "12px Arial";
        ctx.textAlign = "left";
        ctx.fillText("添加音频", cxm + r + 10, cym + 4);
      }

      const bw = Math.max(80, this.size[0] - 24);
      const bh = BAR_H;
      const bx = 12;
      const by = bottomLayout(this.size[1]).modeY;
      this._modeBar = { x: bx, y: by, w: bw, h: bh };

      const hovering = this._hoverBar === true;
      ctx.fillStyle = hovering ? "#3d4a58" : "#2a2f36";
      ctx.beginPath();
      ctx.roundRect(bx, by, bw, bh, 5);
      ctx.fill();
      ctx.strokeStyle = hovering ? "#8fd0ff" : "#4a5560";
      ctx.lineWidth = 1;
      ctx.stroke();

      const label = `auto_link：${MODE_OPTIONS[getMode(this)]}`;
      ctx.fillStyle = hovering ? "#eaf6ff" : "#c8d2dc";
      ctx.font = "12px Arial";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, bx + bw / 2, by + bh / 2 + 1);
      ctx.fillStyle = hovering ? "#8fd0ff" : "#7d8894";
      ctx.beginPath();
      ctx.moveTo(bx + bw - 20, by + bh / 2 - 4);
      ctx.lineTo(bx + bw - 10, by + bh / 2 - 4);
      ctx.lineTo(bx + bw - 15, by + bh / 2 + 3);
      ctx.closePath();
      ctx.fill();
      ctx.textBaseline = "alphabetic";

      ctx.restore();
    };

    const withinNode = function (node, pos) {
      if (isCollapsed(node)) return false;
      const w = node?.size?.[0] ?? 0;
      const h = node?.size?.[1] ?? 0;
      return pos[0] >= 0 && pos[0] <= w && pos[1] >= 0 && pos[1] <= h;
    };

    const barAt = function (node, pos) {
      const b = node._modeBar;
      if (!b || !withinNode(node, pos)) return false;
      return pos[0] >= b.x && pos[0] <= b.x + b.w && pos[1] >= b.y && pos[1] <= b.y + b.h;
    };

    const hitTrim = function (node, pos) {
      if (node._drag) return null;
      const { rowH, gap, startX, startY } = GRID;
      const audios = node._audios || [];
      const i = cellAt(node, pos);
      if (i < 0 || i >= audios.length) return null;

      const name = audios[i];
      const dur = exactDurOf(node, name);
      if (!(dur > 0)) return null;

      const x = startX;
      const y = startY + i * (rowH + gap);
      const rowW = rowWidthOf(node);
      const TOPBAR_H = 16, RULER_H = 13, FILEBAR_H = 14;
      const waveTop = y + TOPBAR_H;
      const waveH = rowH - TOPBAR_H - RULER_H - FILEBAR_H;
      if (pos[1] < waveTop - 8 || pos[1] > waveTop + waveH + 8) return null;

      const waveX = x + 8;
      const waveW = rowW - 16;
      const tr = trimAt(node, i);
      const sx = waveX + (tr.s / dur) * waveW;
      const ex = tr.e != null ? waveX + (tr.e / dur) * waveW : waveX + waveW;

      const ds = Math.abs(pos[0] - sx);
      const de = Math.abs(pos[0] - ex);
      const TOL = 6;
      if (ds <= TOL && (ds <= de || de > TOL)) return { index: i, which: "s", name, dur };
      if (de <= TOL) return { index: i, which: "e", name, dur };
      return null;
    };

    const xToSeconds = function (node, pos, index, dur) {
      const { rowH, gap, startX, startY } = GRID;
      const rowW = rowWidthOf(node);
      const waveX = startX + 8;
      const waveW = rowW - 16;
      const ratio = (pos[0] - waveX) / waveW;
      return Math.max(0, Math.min(dur, ratio * dur));
    };

    const cellAt = function (node, pos) {
      if (!withinNode(node, pos)) return -1;
      const { rowH, gap, startX, startY } = GRID;
      const rowW = rowWidthOf(node);
      const audios = node._audios || [];
      const totalRows = audios.length + (audios.length < MAX_AUDIOS ? 1 : 0);
      for (let i = 0; i < totalRows; i++) {
        const x = startX;
        const y = startY + i * (rowH + gap);
        if (pos[0] >= x && pos[0] <= x + rowW && pos[1] >= y && pos[1] <= y + rowH) {
          return i;
        }
      }
      return -1;
    };

    const origMove = nodeType.prototype.onMouseMove;
    nodeType.prototype.onMouseMove = function (e, pos) {
      if (isCollapsed(this)) return origMove?.apply(this, arguments);

      if (this._dragTrim) {
        const { index, which, dur } = this._dragTrim;
        const sec = xToSeconds(this, pos, index, dur);
        const tr = trimAt(this, index);
        if (which === "s") {
          setTrim(this, index, sec, tr.e, dur);
        } else {
          setTrim(this, index, tr.s, sec, dur);
        }
        this.setDirtyCanvas(true, true);
        return true;
      }

      if (this._press) {
        const dx = pos[0] - this._press.startPos[0];
        const dy = pos[1] - this._press.startPos[1];
        if (dx * dx + dy * dy > DRAG_THRESHOLD * DRAG_THRESHOLD) {
          this._drag = { from: this._press.cell, to: null };
          this._press = null;
        }
      }

      if (this._drag) {
        const audios = this._audios || [];
        const target = cellAt(this, pos);
        if (target >= 0 && target < audios.length && target !== this._drag.from) {
          this._drag.to = target;
        } else {
          this._drag.to = null;
        }
        this.setDirtyCanvas(true, true);
        return true;
      }

      const hov = cellAt(this, pos);
      if (hov !== this._hoverCell) {
        this._hoverCell = hov;
        this.setDirtyCanvas(true, true);
      }
      const onBar = barAt(this, pos);
      if (onBar !== this._hoverBar) {
        this._hoverBar = onBar;
        this.setDirtyCanvas(true, true);
      }

      if (!this._dragTrim) {
        const onTrim = !!hitTrim(this, pos);
        if (onTrim !== this._hoverTrim) {
          this._hoverTrim = onTrim;
          const c = this.canvas;
          if (c) c.style.cursor = onTrim ? "ew-resize" : "";
        }
      }
      return origMove?.apply(this, arguments);
    };

    const origUp = nodeType.prototype.onMouseUp;
    nodeType.prototype.onMouseUp = function (e, pos) {
      if (this._dragTrim) {
        this._dragTrim = null;
        if (this.canvas) this.canvas.style.cursor = "";
        this.setDirtyCanvas(true, true);
        return true;
      }

      if (this._press) {
        this._press = null;
        return true;
      }

      if (this._drag) {
        const { from, to } = this._drag;
        const audios = this._audios || [];
        const willReorder = to != null && to >= 0 && to < audios.length && to !== from;
        this._drag = null;
        if (willReorder) {
          setAudios(this, reorderList(audios, from, to));
          syncConnections(this);
        }
        return true;
      }

      return origUp?.apply(this, arguments);
    };

    const origDown = nodeType.prototype.onMouseDown;
    nodeType.prototype.onMouseDown = function (e, pos) {
      if (isCollapsed(this)) return origDown?.apply(this, arguments);

      if (barAt(this, pos)) {
        const w = getWidget(this, "auto_link");
        if (w) w.value = getMode(this) === MODE_OFF ? MODE_AUTO : MODE_OFF;
        syncConnections(this);
        this.setDirtyCanvas(true, true);
        return true;
      }

      const i = cellAt(this, pos);
      if (i === -1) return origDown?.apply(this, arguments);

      const audios = this._audios || [];
      const { rowH, gap, startX, startY } = GRID;
      const rowW = rowWidthOf(this);
      const x = startX;
      const y = startY + i * (rowH + gap);

      if (i < audios.length) {
        const bx = x + rowW - 14;
        const by = y + 12;
        const dx = pos[0] - bx;
        const dy = pos[1] - by;
        if (dx * dx + dy * dy < 10 * 10) {
          const next = audios.slice();
          next.splice(i, 1);
          setAudios(this, next);
          syncConnections(this);
          return true;
        }

        const hit = hitTrim(this, pos);
        if (hit && (e?.button === 0 || e?.button == null)) {
          this._dragTrim = { name: hit.name, which: hit.which, index: hit.index, dur: hit.dur };
          this._press = null;
          this.setDirtyCanvas(true, true);
          return true;
        }

        if (e?.button === 0 || e?.button == null) {
          togglePreview(this, i, audios[i]);
          return true;
        }
      } else {
        if (audios.length >= MAX_AUDIOS) return true;
      }

      const insertAt = audios.length;
      const input = document.createElement("input");
      input.type = "file";
      input.accept = "audio/*";
      input.multiple = true;
      input.onchange = async () => {
        const picked = Array.from(input.files || []);
        if (picked.length === 0) return;
        const uploaded = [];
        for (const f of picked) {
          try {
            uploaded.push(await uploadOne(f));
          } catch (err) {
            console.error("[QIBOMultiAudio] 上传失败:", f.name, err);
          }
        }
        if (uploaded.length === 0) return;
        const next = audios.slice();
        uploaded.forEach((nm, k) => {
          next[insertAt + k] = nm;
        });
        setAudios(this, next.filter(Boolean).slice(0, MAX_AUDIOS));
        syncConnections(this);
      };
      input.click();
      return true;
    };
  },
});