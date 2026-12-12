import { app } from "/scripts/app.js";
import { api } from "/scripts/api.js";

const NODE_NAME = "QIBOMusicAutoSplitNode";
const AUDIO_EXTS = [".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"];

function ensureStyle() {
    if (document.getElementById("qibo-music-upload-style")) return;
    const style = document.createElement("style");
    style.id = "qibo-music-upload-style";
    style.textContent = `
.qibo-music-upload-bar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 4px 0;
    margin-bottom: 2px;
}
.qibo-music-upload-btn {
    background: #39d0c8;
    color: #fff;
    border: none;
    border-radius: 4px;
    padding: 4px 10px;
    font-size: 12px;
    cursor: pointer;
    white-space: nowrap;
}
.qibo-music-upload-btn:hover { filter: brightness(1.2); }
.qibo-music-upload-btn:active { filter: brightness(0.9); }
.qibo-music-upload-btn.disabled {
    opacity: 0.5;
    cursor: not-allowed;
    pointer-events: none;
}
.qibo-music-upload-status {
    font-size: 11px;
    color: #aaa;
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.qibo-music-upload-status.error { color: #ff6b6b; }
.qibo-music-upload-status.success { color: #51cf66; }
`;
    document.head.appendChild(style);
}

async function uploadAudioFile(file) {
    const serverName = `qibo_audio_${Date.now()}_${Math.random().toString(36).slice(2, 7)}_${file.name.replace(/[^\w.()\-\u4e00-\u9fff]+/gu, "_")}`;
    const data = new FormData();
    data.append("image", file, serverName);
    data.append("type", "input");
    data.append("overwrite", "true");
    const resp = await api.fetchApi("/upload/image", { method: "POST", body: data });
    if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${resp.status}`);
    }
    return await resp.json();
}

async function refreshAudioChoices(node) {
    try {
        const resp = await api.fetchApi("/qibo/music_audio_list");
        if (!resp.ok) return;
        const data = await resp.json();
        const files = data.files || [];
        const widget = node.widgets?.find((w) => w.name === "audio_file");
        if (widget) {
            widget.options.values = files.length ? files : ["（输入目录暂无音频，请直接填 audio_path）"];
            if (files.length && !files.includes(widget.value)) {
                widget.value = files[0];
            }
        }
    } catch (e) {
        console.warn("[QIBO] 刷新音频列表失败", e);
    }
}

function buildUploadBar(node) {
    const bar = document.createElement("div");
    bar.className = "qibo-music-upload-bar";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "qibo-music-upload-btn";
    btn.textContent = "🎵 上传音频";

    const status = document.createElement("span");
    status.className = "qibo-music-upload-status";

    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "audio/*";
    fileInput.style.display = "none";

    bar.appendChild(btn);
    bar.appendChild(status);
    bar.appendChild(fileInput);

    const setStatus = (text, kind) => {
        status.textContent = text || "";
        status.classList.remove("error", "success");
        if (kind) status.classList.add(kind);
    };

    btn.onclick = () => {
        if (btn.classList.contains("disabled")) return;
        fileInput.value = "";
        fileInput.click();
    };

    fileInput.onchange = async () => {
        if (!fileInput.files || !fileInput.files.length) return;
        const file = fileInput.files[0];
        const ext = file.name.toLowerCase().match(/\.[^.]+$/)?.[0] || "";
        if (!AUDIO_EXTS.includes(ext)) {
            setStatus(`❌ 不支持的格式: ${ext}，仅支持 ${AUDIO_EXTS.join("/")}`, "error");
            setTimeout(() => setStatus(""), 4000);
            return;
        }
        btn.classList.add("disabled");
        setStatus(`上传中: ${file.name}`);
        try {
            await uploadAudioFile(file);
            setStatus(`✅ 已上传: ${file.name}`, "success");
            await refreshAudioChoices(node);
        } catch (e) {
            setStatus(`❌ 上传失败: ${e.message}`, "error");
        }
        btn.classList.remove("disabled");
        setTimeout(() => setStatus(""), 4000);
    };

    return bar;
}

app.registerExtension({
    name: "QIBO.MusicAudioUpload",
    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== NODE_NAME) return;

        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const result = onNodeCreated?.apply(this, arguments);
            ensureStyle();

            const bar = buildUploadBar(this);
            this.addDOMWidget("qibo_music_upload", "div", bar, {
                serialize: false,
                hideOnZoom: false,
            });

            return result;
        };
    },
});