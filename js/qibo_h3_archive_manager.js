// QIBO H3 接力存档管理器
// 「QIBO H3 存档管理」节点上出现「🗂 存档管理」按钮，点击弹出面板：
//   - 目录栏：可直接输入路径 / 上级 / 跳到快捷位置或子目录，浏览任意目录的存档
//   - 列出该目录全部 .pt 存档（文件名 / 大小 / 保存时间）
//   - 勾选批量删除
//   - 每行可一键「设为二采」：把当前图里所有 QIBO H3 接力存档·加载 节点
//     的 filename 切到该存档（非默认目录时写绝对路径，加载节点原生支持）
// 服务端 API：GET/POST /qibo/h3_archives（见 qibo_h3_archive_api.py）
import { app } from "/scripts/app.js";

const MANAGER_NODE = "QIBO_H3_ARCHIVE_MANAGER";
const LOAD_NODE = "QIBO_H3_SELFLIFT_RELAY_LOAD";

function loadNodes() {
    const g = app.graph;
    const nodes = (g && g._nodes) || [];
    return nodes.filter((n) => n.type === LOAD_NODE);
}

function loadFilenameWidget(node) {
    return (node.widgets || []).find((w) => w.name === "filename");
}

function normalizePath(p) {
    return String(p || "").replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
}

function syncLoadCombos(removeValues, preferred) {
    // 删除后同步 LOAD 节点下拉：移除被删项；值被删的节点切到 preferred 或第一项
    for (const node of loadNodes()) {
        const w = loadFilenameWidget(node);
        if (!w) continue;
        if (w.options && Array.isArray(w.options.values)) {
            w.options.values = w.options.values.filter((v) => !removeValues.includes(v));
        }
        if (removeValues.includes(w.value)) {
            const opts = (w.options && w.options.values) || [];
            w.value = preferred && opts.includes(preferred) ? preferred
                : (opts.length ? opts[0] : w.value);
        }
        if (preferred) w.value = preferred;
        node.setDirtyCanvas?.(true, true);
    }
}

async function getJson(url) {
    const res = await fetch(url);
    let data = {};
    try {
        data = await res.json();
    } catch (e) {
        data = {};
    }
    return { ok: res.ok, data: data || {} };
}

function fetchArchives(dir) {
    const q = dir ? "?dir=" + encodeURIComponent(dir) : "";
    return getJson("/qibo/h3_archives" + q);
}

function fetchBrowse(dir) {
    const q = dir ? "?path=" + encodeURIComponent(dir) : "";
    return getJson("/qibo/h3_archives/browse" + q);
}

export function openArchiveManager(node) {
    const dirWidget = node && (node.widgets || []).find((w) => w.name === "archive_dir");
    let currentDir = (dirWidget && dirWidget.value) || "";
    let effectiveDir = "";
    let defaultDir = "";
    let parentDir = "";

    const overlay = document.createElement("div");
    overlay.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:99999;" +
        "display:flex;align-items:center;justify-content:center;";
    const panel = document.createElement("div");
    panel.style.cssText = "background:#1e1e24;color:#e8e8ee;border-radius:10px;min-width:720px;" +
        "max-width:900px;max-height:84vh;display:flex;flex-direction:column;" +
        "box-shadow:0 12px 48px rgba(0,0,0,.6);font-family:sans-serif;";
    overlay.appendChild(panel);

    panel.innerHTML = `
        <div style="padding:12px 16px;border-bottom:1px solid #38383f;display:flex;align-items:center;gap:10px;">
            <b style="font-size:15px;">🗂 QIBO H3 接力存档管理</b>
            <span style="flex:1;"></span>
            <button id="qam-refresh" style="cursor:pointer;">刷新</button>
            <button id="qam-close" style="cursor:pointer;">关闭</button>
        </div>
        <div style="padding:8px 12px;border-bottom:1px solid #38383f;display:flex;gap:8px;align-items:center;">
            <button id="qam-up" title="上一级目录" style="cursor:pointer;">↑</button>
            <input id="qam-path" type="text" spellcheck="false" placeholder="存档目录（留空=output/qibo_h3，可填绝对路径）"
                style="flex:1;min-width:260px;background:#141418;color:#e8e8ee;border:1px solid #38383f;border-radius:4px;padding:5px 7px;font-size:12px;">
            <button id="qam-go" style="cursor:pointer;">打开</button>
            <select id="qam-jump" title="跳到快捷位置或子目录" style="max-width:230px;font-size:12px;">
                <option value="">跳到…</option>
            </select>
        </div>
        <div id="qam-list" style="flex:1;overflow:auto;padding:6px 12px;"></div>
        <div style="padding:10px 16px;border-top:1px solid #38383f;display:flex;gap:10px;align-items:center;">
            <button id="qam-all">全选 / 全不选</button>
            <button id="qam-del" style="color:#ff8080;">删除选中</button>
            <span id="qam-status" style="flex:1;font-size:12px;color:#9a9aa5;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></span>
        </div>`;
    document.body.appendChild(overlay);

    const $ = (id) => panel.querySelector(id);
    const listEl = $("#qam-list"), statusEl = $("#qam-status");
    const pathEl = $("#qam-path"), jumpEl = $("#qam-jump"), upBtn = $("#qam-up");
    let archives = [];
    const checked = new Set();

    const setStatus = (t, warn) => {
        statusEl.textContent = t;
        statusEl.title = t;
        statusEl.style.color = warn ? "#ff9a9a" : "#9a9aa5";
    };

    function navigate(p) {
        if (!p) return;
        currentDir = p;
        reload();
    }

    function fillJump(info) {
        jumpEl.innerHTML = "";
        const add = (label, val) => {
            const o = document.createElement("option");
            o.value = val;
            o.textContent = label;
            jumpEl.appendChild(o);
        };
        add("跳到…", "");
        for (const s of info.shortcuts || []) add("★ " + s.name, s.path);
        for (const d of info.dirs || []) add("📁 " + d.name, d.path);
        jumpEl.selectedIndex = 0;
    }

    async function reload() {
        setStatus("加载中…");
        try {
            const queryDir = currentDir;
            const [infoR, listR] = await Promise.all([fetchBrowse(queryDir), fetchArchives(queryDir)]);
            const info = infoR.data, data = listR.data;
            if (!info.dir && !data.dir && (info.error || data.error)) {
                throw new Error(info.error || data.error);
            }
            effectiveDir = info.dir || data.dir || queryDir;
            defaultDir = info.default_dir || data.default_dir || "";
            currentDir = effectiveDir;
            parentDir = info.parent || "";
            const isDefault = normalizePath(effectiveDir) === normalizePath(defaultDir);
            const storedDir = isDefault ? "" : currentDir;
            if (dirWidget && dirWidget.value !== storedDir) {
                dirWidget.value = storedDir;
                node.setDirtyCanvas?.(true, true);
            }
            pathEl.value = currentDir;
            upBtn.disabled = !parentDir;
            upBtn.style.opacity = parentDir ? "1" : "0.4";
            fillJump(info);
            archives = data.archives || [];
            render();
            if (info.error) setStatus(info.error, true);
            else setStatus(archives.length
                ? `共 ${archives.length} 个存档 @ ${currentDir}`
                : `该目录没有 .pt 存档 @ ${currentDir}`);
        } catch (e) {
            setStatus("读取失败: " + e.message, true);
        }
    }

    function makeRow(a) {
        const row = document.createElement("label");
        row.style.cssText = "display:flex;align-items:center;gap:10px;padding:7px 8px;border-radius:6px;cursor:pointer;";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.style.cursor = "pointer";
        cb.dataset.name = a.name;
        cb.onchange = () => {
            if (cb.checked) checked.add(a.name);
            else checked.delete(a.name);
        };
        const name = document.createElement("span");
        name.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
        name.textContent = a.name;
        name.title = a.path || a.name;
        const size = document.createElement("span");
        size.style.cssText = "color:#9a9aa5;font-size:12px;width:70px;text-align:right;";
        size.textContent = a.size_mb + " MB";
        const mtime = document.createElement("span");
        mtime.style.cssText = "color:#9a9aa5;font-size:12px;width:140px;";
        mtime.textContent = a.mtime;
        const use = document.createElement("button");
        use.textContent = "设为二采";
        use.style.cssText = "cursor:pointer;font-size:12px;";
        use.onclick = (ev) => {
            ev.preventDefault();
            useArchive(a);
        };
        row.append(cb, name, size, mtime, use);
        return row;
    }

    function render() {
        checked.clear();
        listEl.innerHTML = "";
        if (!archives.length) {
            const empty = document.createElement("div");
            empty.style.cssText = "padding:24px;text-align:center;color:#777;";
            empty.textContent = "（该目录没有存档）";
            listEl.appendChild(empty);
            return;
        }
        for (const a of archives) listEl.appendChild(makeRow(a));
    }

    function useArchive(a) {
        const nodes = loadNodes();
        if (!nodes.length) {
            setStatus("当前图里没有「QIBO H3 接力存档·加载」节点", true);
            return;
        }
        const sameAsDefault = normalizePath(effectiveDir) === normalizePath(defaultDir);
        const target = sameAsDefault ? a.name : (a.path || a.name);
        let n = 0;
        for (const nd of nodes) {
            const w = loadFilenameWidget(nd);
            if (!w) continue;
            const vals = w.options && w.options.values;
            if (Array.isArray(vals) && !vals.includes(target)) vals.push(target);
            w.value = target;
            n += 1;
            nd.setDirtyCanvas?.(true, true);
        }
        setStatus(`✅ 已把 ${n} 个加载节点切换到存档「${target}」，直接排队即可二采`);
    }

    $("#qam-refresh").onclick = () => {
        const typed = pathEl.value.trim();
        if (typed && typed !== currentDir) navigate(typed);
        else reload();
    };
    $("#qam-close").onclick = () => overlay.remove();
    overlay.onclick = (e) => { if (e.target === overlay) overlay.remove(); };

    upBtn.onclick = () => navigate(parentDir);
    $("#qam-go").onclick = () => navigate(pathEl.value.trim());
    pathEl.onkeydown = (e) => {
        if (e.key === "Enter") {
            e.preventDefault();
            navigate(pathEl.value.trim());
        }
    };
    jumpEl.onchange = () => {
        const v = jumpEl.value;
        if (v) navigate(v);
        jumpEl.selectedIndex = 0;
    };

    $("#qam-all").onclick = () => {
        const cbs = [...listEl.querySelectorAll("input[type=checkbox]")];
        const allOn = cbs.length && cbs.every((c) => c.checked);
        checked.clear();
        cbs.forEach((c) => {
            c.checked = !allOn;
            if (c.checked) checked.add(c.dataset.name || "");
        });
    };

    $("#qam-del").onclick = async () => {
        if (!checked.size) { setStatus("先勾选要删除的存档", true); return; }
        if (!confirm(`确定删除选中的 ${checked.size} 个存档？此操作不可恢复。`)) return;
        const names = [...checked];
        const removedPaths = archives.filter((a) => checked.has(a.name) && a.path).map((a) => a.path);
        const delDir = effectiveDir;
        try {
            const res = await fetch("/qibo/h3_archives/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ names, dir: delDir }),
            });
            const data = await res.json();
            const removed = data.deleted || [];
            if (data.errors?.length) setStatus("部分删除失败: " + data.errors.join("; "), true);
            else setStatus(`已删除 ${removed.length} 个存档`);
            syncLoadCombos([...names, ...removedPaths]);
            reload();
        } catch (e) {
            setStatus("删除请求失败: " + e.message, true);
        }
    };

    reload();
}

app.registerExtension({
    name: "QIBO.H3ArchiveManager",
    beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== MANAGER_NODE) return;
        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const r = onNodeCreated?.apply(this, arguments);
            const el = document.createElement("div");
            el.style.cssText = "display:flex;padding:4px;gap:6px;";
            const btn = document.createElement("button");
            btn.textContent = "🗂 存档管理（浏览目录 / 删除 / 选择二采）";
            btn.style.cssText = "flex:1;cursor:pointer;font-size:12px;padding:5px 8px;";
            btn.onclick = () => openArchiveManager(this);
            el.appendChild(btn);
            this.addDOMWidget("archive_manager", "button", el);
            return r;
        };
    },
});
