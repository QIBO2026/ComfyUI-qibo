import { app } from "/scripts/app.js";

const NODE_TYPE = "QIBOMusicAutoSplitNode";

const COL_BG = "#1e1e22";
const COL_PANEL = "#25252b";
const COL_BORDER = "#3c3c44";
const COL_FG = "#e6e6e6";
const COL_DIM = "#9a9aa2";
const COL_ACCENT = "#4caf50";
const COL_BTN = "#2d2d34";
const COL_BTN_HOVER = "#3a3a44";
const COL_INPUT = "#1c1e24";
const COL_INPUT_FOCUS = "#22252d";
const COL_DANGER = "#e05555";

const STYLE_ID = "qibo-mse-style";

function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const s = document.createElement("style");
    s.id = STYLE_ID;
    s.textContent = `
.qibo-mse {
    display: flex; flex-direction: column; width: 100%; height: 100%;
    box-sizing: border-box; border-radius: 4px; overflow: hidden;
    background: ${COL_BG}; color: ${COL_FG};
    font-family: 12px/1.5 ui-monospace, Consolas, 'Segoe UI', sans-serif;
}
.qibo-mse-toolbar {
    flex: 0 0 auto; display: flex; gap: 6px; padding: 6px 8px;
    background: ${COL_PANEL}; border-bottom: 1px solid ${COL_BORDER};
    align-items: center; flex-wrap: wrap;
}
.qibo-mse-status {
    color: ${COL_DIM}; font-size: 11px; margin-left: auto;
}
.qibo-mse-btn {
    background: ${COL_BTN}; color: ${COL_FG}; border: 1px solid ${COL_BORDER};
    border-radius: 3px; padding: 3px 10px; font-size: 12px; cursor: pointer;
    font-family: inherit; white-space: nowrap;
}
.qibo-mse-btn:hover { background: ${COL_BTN_HOVER}; }
.qibo-mse-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.qibo-mse-btn.primary { border-color: #35506a; color: #b9ddf6; }
.qibo-mse-btn.primary:hover { border-color: #3f6f95; background: #1d2a36; }
.qibo-mse-list {
    flex: 1 1 auto; overflow-y: auto; min-height: 0; padding: 0;
}
.qibo-mse-seg {
    border-bottom: 1px solid ${COL_BORDER}; padding: 6px 8px;
}
.qibo-mse-seg-head {
    display: flex; align-items: center; gap: 6px; margin-bottom: 4px;
}
.qibo-mse-seg-num {
    font-weight: 600; color: ${COL_ACCENT}; font-size: 12px;
    min-width: 36px;
}
.qibo-mse-seg-time {
    color: ${COL_DIM}; font-size: 11px;
}
.qibo-mse-prompt {
    width: 100%; box-sizing: border-box; padding: 4px 6px;
    background: ${COL_INPUT}; color: ${COL_FG}; border: 1px solid ${COL_BORDER};
    border-radius: 3px; font-size: 12px; font-family: inherit;
    resize: vertical; min-height: 28px; max-height: 100px;
    outline: none;
}
.qibo-mse-prompt:focus {
    border-color: #6b7ce0; background: ${COL_INPUT_FOCUS};
}
.qibo-mse-imgs {
    display: flex; gap: 12px; margin-top: 4px; align-items: center;
}
.qibo-mse-img-group {
    display: flex; align-items: center; gap: 4px;
}
.qibo-mse-img-label {
    font-size: 11px; color: ${COL_DIM}; white-space: nowrap;
}
.qibo-mse-img-thumb {
    width: 36px; height: 36px; border-radius: 3px; object-fit: cover;
    border: 1px solid ${COL_BORDER}; background: #0f1013; cursor: pointer;
    display: block;
}
.qibo-mse-img-thumb.empty {
    display: flex; align-items: center; justify-content: center;
    color: ${COL_DIM}; font-size: 16px; border-style: dashed;
}
.qibo-mse-img-btns {
    display: flex; gap: 2px;
}
.qibo-mse-img-btn {
    background: ${COL_BTN}; color: ${COL_FG}; border: 1px solid ${COL_BORDER};
    border-radius: 2px; padding: 1px 5px; font-size: 10px; cursor: pointer;
    font-family: inherit; line-height: 1.4;
}
.qibo-mse-img-btn:hover { background: ${COL_BTN_HOVER}; }
.qibo-mse-img-btn.clear { color: ${COL_DIM}; border-color: transparent; background: transparent; }
.qibo-mse-img-btn.clear:hover { color: ${COL_DANGER}; }
.qibo-mse-empty {
    padding: 20px; color: ${COL_DIM}; text-align: center; font-size: 12px;
}

.qibo-mse-picker-overlay {
    position: fixed; inset: 0; background: rgba(0,0,0,0.6); z-index: 10000;
    display: flex; align-items: center; justify-content: center;
}
.qibo-mse-picker {
    background: ${COL_BG}; border: 1px solid ${COL_BORDER}; border-radius: 8px;
    padding: 12px; max-width: 600px; max-height: 500px; overflow: hidden;
    display: flex; flex-direction: column; gap: 8px;
}
.qibo-mse-picker-title {
    font-size: 14px; font-weight: 600; color: ${COL_FG};
    display: flex; align-items: center; gap: 8px;
}
.qibo-mse-picker-grid {
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px;
    overflow-y: auto; max-height: 380px; padding: 4px;
}
.qibo-mse-picker-cell {
    position: relative; border-radius: 4px; overflow: hidden;
    border: 1px solid ${COL_BORDER}; cursor: pointer;
    aspect-ratio: 1;
}
.qibo-mse-picker-cell img {
    width: 100%; height: 100%; object-fit: cover; display: block;
}
.qibo-mse-picker-cell:hover {
    border-color: ${COL_ACCENT};
}
.qibo-mse-picker-cell.selected {
    border-color: ${COL_ACCENT}; box-shadow: 0 0 0 2px ${COL_ACCENT};
}
.qibo-mse-picker-name {
    position: absolute; bottom: 0; left: 0; right: 0;
    background: rgba(0,0,0,0.7); color: #fff; font-size: 9px;
    padding: 1px 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.qibo-mse-picker-actions {
    display: flex; gap: 8px; justify-content: flex-end;
}
`;
    document.head.appendChild(s);
}

function inputImageUrl(filename) {
    return `/view?filename=${encodeURIComponent(filename)}&type=input`;
}


function serializeSegData(segData) {
    return JSON.stringify(segData);
}

function parseSegData(raw) {
    if (!raw || !raw.trim()) return null;
    try {
        const data = JSON.parse(raw);
        if (Array.isArray(data)) return data;
    } catch (e) {}
    return null;
}

app.registerExtension({
    name: "QIBO.MusicSegmentEditor",

    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData?.name !== NODE_TYPE) return;

        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const result = onNodeCreated?.apply(this, arguments);
            const node = this;

            ensureStyle();

            let segments = [];
            let segData = [];
            let imageList = [];
            let pickerCallback = null;

            const container = document.createElement("div");
            container.className = "qibo-mse";

            const toolbar = document.createElement("div");
            toolbar.className = "qibo-mse-toolbar";
            container.appendChild(toolbar);

            const btnRefresh = document.createElement("button");
            btnRefresh.className = "qibo-mse-btn primary";
            btnRefresh.textContent = "🔄 刷新分段";
            toolbar.appendChild(btnRefresh);

            const btnUpload = document.createElement("button");
            btnUpload.className = "qibo-mse-btn";
            btnUpload.textContent = "📤 上传图片";
            toolbar.appendChild(btnUpload);

            const statusSpan = document.createElement("span");
            statusSpan.className = "qibo-mse-status";
            toolbar.appendChild(statusSpan);

            const listWrap = document.createElement("div");
            listWrap.className = "qibo-mse-list";
            container.appendChild(listWrap);

            const pickerOverlay = document.createElement("div");
            pickerOverlay.className = "qibo-mse-picker-overlay";
            pickerOverlay.style.display = "none";
            container.appendChild(pickerOverlay);

            const pickerBox = document.createElement("div");
            pickerBox.className = "qibo-mse-picker";
            pickerOverlay.appendChild(pickerBox);

            const pickerTitle = document.createElement("div");
            pickerTitle.className = "qibo-mse-picker-title";
            pickerBox.appendChild(pickerTitle);

            const pickerGrid = document.createElement("div");
            pickerGrid.className = "qibo-mse-picker-grid";
            pickerBox.appendChild(pickerGrid);

            const pickerActions = document.createElement("div");
            pickerActions.className = "qibo-mse-picker-actions";
            pickerBox.appendChild(pickerActions);

            const pickerCancel = document.createElement("button");
            pickerCancel.className = "qibo-mse-btn";
            pickerCancel.textContent = "取消";
            pickerActions.appendChild(pickerCancel);

            function setStatus(text) {
                statusSpan.textContent = text;
            }

            function getSegConfigWidget() {
                return node.widgets?.find(w => w.name === "segment_config");
            }

            function syncToWidget() {
                const w = getSegConfigWidget();
                if (w) {
                    w.value = serializeSegData(segData);
                }
            }

            function syncFromWidget() {
                const w = getSegConfigWidget();
                if (!w) return;
                const parsed = parseSegData(w.value);
                if (parsed && Array.isArray(parsed)) {
                    segData = parsed;
                    renderSegments();
                }
            }

            function hideSegConfigWidget() {
                const w = getSegConfigWidget();
                if (!w) return;
                let el = w.element || w.inputEl;
                if (!el) {
                    requestAnimationFrame(() => hideSegConfigWidget());
                    return;
                }
                let containerEl = el.closest(".litegraph-widget") || el.parentElement;
                while (containerEl && containerEl !== node.domEl) {
                    if (containerEl.classList?.contains("litegraph-widget")) {
                        containerEl.style.display = "none";
                        break;
                    }
                    containerEl = containerEl.parentElement;
                }
                if (!containerEl || !containerEl.classList?.contains("litegraph-widget")) {
                    el.style.display = "none";
                }
            }

            function openImagePicker(title, onSelect) {
                pickerTitle.textContent = title;
                pickerGrid.innerHTML = "";

                if (imageList.length === 0) {
                    const empty = document.createElement("div");
                    empty.style.cssText = `grid-column: 1/-1; padding: 20px; color: ${COL_DIM}; text-align: center;`;
                    empty.textContent = "input 目录暂无图片，请先上传";
                    pickerGrid.appendChild(empty);
                }

                for (const filename of imageList) {
                    const cell = document.createElement("div");
                    cell.className = "qibo-mse-picker-cell";
                    cell.title = filename;

                    const img = document.createElement("img");
                    img.src = inputImageUrl(filename);
                    img.alt = filename;
                    cell.appendChild(img);

                    const name = document.createElement("div");
                    name.className = "qibo-mse-picker-name";
                    name.textContent = filename;
                    cell.appendChild(name);

                    cell.addEventListener("click", () => {
                        onSelect(filename);
                        closeImagePicker();
                    });

                    pickerGrid.appendChild(cell);
                }

                pickerOverlay.style.display = "flex";
                pickerCallback = onSelect;
            }

            function closeImagePicker() {
                pickerOverlay.style.display = "none";
                pickerCallback = null;
            }

            pickerCancel.addEventListener("click", closeImagePicker);
            pickerOverlay.addEventListener("click", (e) => {
                if (e.target === pickerOverlay) closeImagePicker();
            });

            function renderSegments() {
                listWrap.innerHTML = "";

                if (segments.length === 0) {
                    const empty = document.createElement("div");
                    empty.className = "qibo-mse-empty";
                    empty.textContent = "点击「刷新分段」按钮，根据音频时长自动生成分段列表";
                    listWrap.appendChild(empty);
                    return;
                }

                for (let i = 0; i < segments.length; i++) {
                    const seg = segments[i];
                    const data = segData[i] || {};

                    while (segData.length <= i) segData.push({ prompt: "", image: "", ref_image: "" });
                    segData[i] = {
                        prompt: data.prompt || "",
                        image: data.image || "",
                        ref_image: data.ref_image || "",
                    };

                    const segDiv = document.createElement("div");
                    segDiv.className = "qibo-mse-seg";

                    const head = document.createElement("div");
                    head.className = "qibo-mse-seg-head";

                    const num = document.createElement("span");
                    num.className = "qibo-mse-seg-num";
                    num.textContent = `段${seg.index}`;
                    head.appendChild(num);

                    const time = document.createElement("span");
                    time.className = "qibo-mse-seg-time";
                    time.textContent = `${seg.start_label} → ${seg.end_label} (${seg.frames}帧)`;
                    head.appendChild(time);

                    segDiv.appendChild(head);

                    const promptInput = document.createElement("textarea");
                    promptInput.className = "qibo-mse-prompt";
                    promptInput.rows = 2;
                    promptInput.value = segData[i].prompt;
                    promptInput.placeholder = `第 ${seg.index} 段画面提示词`;
                    promptInput.addEventListener("input", () => {
                        segData[i].prompt = promptInput.value;
                        syncToWidget();
                    });
                    segDiv.appendChild(promptInput);

                    const imgsRow = document.createElement("div");
                    imgsRow.className = "qibo-mse-imgs";

                    function makeImgGroup(label, key) {
                        const group = document.createElement("div");
                        group.className = "qibo-mse-img-group";

                        const lbl = document.createElement("span");
                        lbl.className = "qibo-mse-img-label";
                        lbl.textContent = label;
                        group.appendChild(lbl);

                        const thumb = document.createElement("div");
                        thumb.className = "qibo-mse-img-thumb";
                        function updateThumb() {
                            const val = segData[i][key];
                            if (val) {
                                thumb.classList.remove("empty");
                                thumb.innerHTML = "";
                                const imgEl = document.createElement("img");
                                imgEl.src = inputImageUrl(val);
                                imgEl.style.cssText = "width:100%;height:100%;object-fit:cover;border-radius:2px;";
                                thumb.appendChild(imgEl);
                                thumb.title = val;
                            } else {
                                thumb.classList.add("empty");
                                thumb.innerHTML = "＋";
                                thumb.title = `选择${label}`;
                            }
                        }
                        updateThumb();

                        thumb.addEventListener("click", () => {
                            openImagePicker(`选择${label} - 段${seg.index}`, (filename) => {
                                segData[i][key] = filename;
                                updateThumb();
                                syncToWidget();
                            });
                        });

                        group.appendChild(thumb);

                        const btns = document.createElement("div");
                        btns.className = "qibo-mse-img-btns";

                        const selBtn = document.createElement("button");
                        selBtn.className = "qibo-mse-img-btn";
                        selBtn.textContent = "选";
                        selBtn.title = `从 input 目录选择${label}`;
                        selBtn.addEventListener("click", () => {
                            openImagePicker(`选择${label} - 段${seg.index}`, (filename) => {
                                segData[i][key] = filename;
                                updateThumb();
                                syncToWidget();
                            });
                        });
                        btns.appendChild(selBtn);

                        const clrBtn = document.createElement("button");
                        clrBtn.className = "qibo-mse-img-btn clear";
                        clrBtn.textContent = "×";
                        clrBtn.title = `清除${label}`;
                        clrBtn.addEventListener("click", () => {
                            segData[i][key] = "";
                            updateThumb();
                            syncToWidget();
                        });
                        btns.appendChild(clrBtn);

                        group.appendChild(btns);
                        return group;
                    }

                    imgsRow.appendChild(makeImgGroup("画面图", "image"));
                    imgsRow.appendChild(makeImgGroup("参考图", "ref_image"));

                    segDiv.appendChild(imgsRow);
                    listWrap.appendChild(segDiv);
                }

                syncToWidget();
            }

            async function refreshSegments() {
                const audioFileWidget = node.widgets?.find(w => w.name === "audio_file");
                const audioPathWidget = node.widgets?.find(w => w.name === "audio_path");
                const segSecWidget = node.widgets?.find(w => w.name === "segment_seconds");
                const startSecWidget = node.widgets?.find(w => w.name === "start_seconds");
                const maxSegWidget = node.widgets?.find(w => w.name === "max_segments");

                const audio_file = audioFileWidget?.value || "";
                const audio_path = audioPathWidget?.value || "";
                const segment_seconds = segSecWidget?.value ?? 10;
                const start_seconds = startSecWidget?.value ?? 0;
                const max_segments = maxSegWidget?.value ?? 0;

                if (!audio_file && !audio_path) {
                    setStatus("请先选择音频文件");
                    return;
                }

                setStatus("⏳ 计算分段中...");
                btnRefresh.disabled = true;

                try {
                    const params = new URLSearchParams({
                        audio_file, audio_path,
                        segment_seconds: String(segment_seconds),
                        start_seconds: String(start_seconds),
                        max_segments: String(max_segments),
                    });
                    const r = await fetch(`/qibo/music_segments?${params}`, { cache: "no-store" });
                    const j = await r.json();

                    if (j.error) {
                        setStatus(`❌ ${j.error}`);
                        return;
                    }

                    const newSegments = j.segments || [];
                    const oldData = segData.slice();
                    segments = newSegments;
                    segData = [];

                    for (let i = 0; i < newSegments.length; i++) {
                        const old = oldData[i] || {};
                        const oldPrompt = old.prompt || "";
                        segData.push({
                            prompt: oldPrompt,
                            image: old.image || "",
                            ref_image: old.ref_image || "",
                        });
                    }

                    setStatus(`共 ${j.count} 段 · 音频 ${j.duration}s`);
                    renderSegments();
                } catch (e) {
                    setStatus(`❌ ${e}`);
                } finally {
                    btnRefresh.disabled = false;
                }
            }

            async function refreshImageList() {
                try {
                    const r = await fetch("/qibo/input_image_list", { cache: "no-store" });
                    const j = await r.json();
                    imageList = j.files || [];
                } catch (e) {
                    imageList = [];
                }
            }

            function uploadImages() {
                const input = document.createElement("input");
                input.type = "file";
                input.accept = "image/*";
                input.multiple = true;
                input.onchange = async () => {
                    const files = Array.from(input.files || []);
                    if (!files.length) return;

                    setStatus(`⏳ 上传 ${files.length} 张图片...`);

                    try {
                        const formData = new FormData();
                        for (const f of files) {
                            formData.append("image", f);
                        }
                        const r = await fetch("/upload/image", {
                            method: "POST",
                            body: formData,
                        });
                        const j = await r.json();

                        await refreshImageList();
                        setStatus(`✅ 上传完成，input 目录共 ${imageList.length} 张图片`);
                    } catch (e) {
                        setStatus(`❌ 上传失败: ${e}`);
                    }
                };
                input.click();
            }

            btnRefresh.addEventListener("click", () => {
                refreshSegments();
                refreshImageList();
            });
            btnUpload.addEventListener("click", uploadImages);

            const w = node.addDOMWidget("qibo_music_seg_editor", "div", container, {
                serialize: false,
                hideOnZoom: false,
                getHeight: () => Math.max(200, (node.size[1] || 400) - 70),
            });

            if (!node.size || node.size[0] < 480) {
                node.size = [520, 560];
            }

            const origResize = node.onResize || function () {};
            node.onResize = function () {
                origResize.apply(this, arguments);
                const h = Math.max(200, (node.size[1] || 400) - 70);
                container.style.height = h + "px";
                if (node.graph) node.setDirtyCanvas(true, true);
            };
            container.style.height = Math.max(200, (node.size[1] || 400) - 70) + "px";

            node.__qiboMseSyncFromWidget = syncFromWidget;
            node.__qiboMseHideSegConfig = hideSegConfigWidget;

            requestAnimationFrame(() => {
                hideSegConfigWidget();
                syncFromWidget();
                refreshImageList();
            });

            return result;
        };

        const origConfigure = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function () {
            const r = origConfigure?.apply(this, arguments);
            const node = this;
            requestAnimationFrame(() => {
                if (node.__qiboMseHideSegConfig) node.__qiboMseHideSegConfig();
                if (node.__qiboMseSyncFromWidget) node.__qiboMseSyncFromWidget();
            });
            return r;
        };
    },
});