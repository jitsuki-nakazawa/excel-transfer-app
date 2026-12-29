// 抽出定義エディタ（single_fields / array_fields のテーブル編集とプロンプト生成）。
import { state, byId } from "./state.js";
import { refreshResultTypes } from "./result-preview.js";

export function configFromRows() {
    const result = { single_fields: {}, array_fields: {} };
    for (const type of ["single", "array"]) {
        for (const row of state.editor[type]) {
            const key = row.key.trim();
            if (key) result[`${type}_fields`][key] = row.prompt.trim();
        }
    }
    return result;
}

export function rowsFromConfig(config) {
    const source = config && typeof config === "object" ? config : {};
    state.editor.single = Object.entries(source.single_fields || {}).map(([key, prompt]) => ({ key, prompt: String(prompt ?? "") }));
    state.editor.array = Object.entries(source.array_fields || {}).map(([key, prompt]) => ({ key, prompt: String(prompt ?? "") }));
}

export function buildPrompt(config) {
    return [
        "以下の添付PDFから必要情報を抽出し、JSONのみで回答してください。",
        "説明文、前置き、Markdown、コードブロック記号は禁止です。",
        "存在しない値は '-' を入れてください。",
        "array_fields は [{\"value\":\"...\",\"url\":\"-\"}] 形式で返してください。",
        "JSONスキーマ定義(項目名と抽出条件)は以下です。", "", JSON.stringify(config, null, 2), ""
    ].join("\n");
}

export function syncConfig() {
    byId("config_json").value = JSON.stringify(configFromRows(), null, 2);
    byId("promptPreview").value = buildPrompt(configFromRows());
    // 抽出定義の単複分類が変わったら、抽出結果プレビューのラベルも追従させる。
    refreshResultTypes();
}

export function renderEditor() {
    for (const type of ["single", "array"]) {
        const body = byId(`${type}Body`);
        body.innerHTML = "";
        state.editor[type].forEach((row, index) => {
            const tr = document.createElement("tr");
            tr.className = "editor-row";
            tr.addEventListener("dragover", (event) => {
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
                tr.classList.add("is-drag-over");
            });
            tr.addEventListener("dragleave", () => tr.classList.remove("is-drag-over"));
            tr.addEventListener("drop", (event) => {
                event.preventDefault();
                tr.classList.remove("is-drag-over");
                const from = Number(event.dataTransfer.getData("text/plain"));
                if (!Number.isInteger(from) || from === index) return;
                const [moved] = state.editor[type].splice(from, 1);
                state.editor[type].splice(index, 0, moved);
                renderEditor();
            });
            const keyCell = document.createElement("td");
            const promptCell = document.createElement("td");
            const actionCell = document.createElement("td");
            const handleCell = document.createElement("td");
            handleCell.className = "drag-handle";
            handleCell.textContent = "⠿";
            handleCell.title = "ドラッグして並べ替え";
            // テキスト選択・コピー操作と競合しないよう、ドラッグの起点をハンドル列に限定する。
            handleCell.draggable = true;
            handleCell.addEventListener("dragstart", (event) => {
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", String(index));
                tr.classList.add("is-dragging");
            });
            handleCell.addEventListener("dragend", () => tr.classList.remove("is-dragging"));
            const key = document.createElement("input");
            const prompt = document.createElement("input");
            key.value = row.key; key.placeholder = "項目名";
            prompt.value = row.prompt; prompt.placeholder = "抽出プロンプト";
            key.addEventListener("input", () => { row.key = key.value; syncConfig(); });
            prompt.addEventListener("input", () => { row.prompt = prompt.value; syncConfig(); });
            keyCell.appendChild(key); promptCell.appendChild(prompt);
            const remove = document.createElement("button");
            remove.type = "button"; remove.className = "btn-mini btn-mini-danger"; remove.textContent = "削除";
            remove.addEventListener("click", () => { state.editor[type].splice(index, 1); renderEditor(); });
            actionCell.appendChild(remove);
            tr.append(keyCell, promptCell, actionCell, handleCell); body.appendChild(tr);
        });
        byId(`${type}Count`).textContent = state.editor[type].length;
    }
    byId("paneSingle").classList.toggle("hidden", state.activeTab !== "single");
    byId("paneArray").classList.toggle("hidden", state.activeTab !== "array");
    byId("tabSingle").classList.toggle("is-active", state.activeTab === "single");
    byId("tabArray").classList.toggle("is-active", state.activeTab === "array");
    syncConfig();
}
