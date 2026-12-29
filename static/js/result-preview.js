// AI回答JSONのプレビュー・タグ編集（ドラッグ&ドロップでの並べ替え含む）。
import { state, byId, appendLog } from "./state.js";
import { PREFIX_PREFERENCES, saveItem } from "./storage.js";
import { openSection } from "./sections.js";

export function copyPrompt() {
    const text = byId("promptPreview").value;
    const onCopied = () => {
        const button = byId("copyPrompt"); const original = button.textContent; button.textContent = "コピーしました";
        appendLog("AIチャット用の質問文をコピーしました。");
        setTimeout(() => { button.textContent = original; }, 1200);
    };
    const fallbackCopy = () => {
        // http(非localhost)ではnavigator.clipboardが使えないため、execCommandで代替する。
        const textarea = document.createElement("textarea");
        textarea.value = text;
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.focus();
        textarea.select();
        let succeeded = false;
        try { succeeded = document.execCommand("copy"); } catch (_error) { succeeded = false; }
        document.body.removeChild(textarea);
        if (succeeded) onCopied();
        else appendLog("コピーに失敗しました。手動で選択してコピーしてください。");
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(onCopied).catch(fallbackCopy);
    } else {
        fallbackCopy();
    }
}

export async function saveAiAnswer() {
    const value = byId("ai_json").value.trim();
    if (!value) {
        byId("answerSaveStatus").textContent = "AI回答を入力してください。";
        return;
    }
    try {
        await saveItem(PREFIX_PREFERENCES, "ai-answer", value);
        byId("answerSaveStatus").textContent = "サーバーに保存しました。";
        appendLog(`AI回答JSONを保存しました（${value.length}文字）。`);
    } catch (error) {
        byId("answerSaveStatus").textContent = error.message;
    }
}

export async function clearAiAnswer() {
    try {
        await saveItem(PREFIX_PREFERENCES, "ai-answer", "");
    } catch (error) {
        byId("answerSaveStatus").textContent = error.message;
        return;
    }
    byId("ai_json").value = "";
    state.resultData = null;
    state.resultItems = [];
    renderResultPreview();
    byId("answerSaveStatus").textContent = "クリアしました。";
    appendLog("AI回答入力欄をクリアしました。");
}

export function parseAiResult(raw) {
    let text = String(raw || "").trim();
    const fenced = text.match(/```(?:json)?\s*([\s\S]*?)\s*```/i);
    if (fenced) text = fenced[1].trim();
    try { return JSON.parse(text); } catch (_error) {
        const start = text.indexOf("{");
        const end = text.lastIndexOf("}");
        if (start >= 0 && end > start) return JSON.parse(text.slice(start, end + 1));
        throw new Error("JSON形式を検出できませんでした。");
    }
}

function resultTags(value) {
    const clean = (items) => items.filter((item) => {
        return String(item ?? "").trim() !== "" && String(item ?? "").trim() !== "-";
    }).map((item) => String(item).replace(/\s*\(-\)\s*$/u, "").trim()).filter(Boolean);
    if (Array.isArray(value)) return clean(value.flatMap(resultTags));
    if (value && typeof value === "object") {
        const text = value.value ?? value.text ?? value.label ?? value.name ?? "";
        const url = value.url ?? value.href ?? value.link ?? "";
        if (String(text).trim() === "-") return clean(url ? [String(url)] : []);
        return clean([url ? `${text} (${url})` : String(text)]);
    }
    const text = value === null || value === undefined ? "" : String(value);
    return clean([text]);
}

export function renderResultPreview() {
    const body = byId("resultTableBody");
    body.innerHTML = "";
    if (!state.resultItems.length) {
        body.innerHTML = '<tr><td colspan="3" class="log-empty">AI回答JSONを貼り付けると表示されます。</td></tr>';
        return;
    }
    state.resultItems.forEach((item, index) => {
        const row = document.createElement("tr");
        const name = document.createElement("td"); name.textContent = item.name;
        const type = document.createElement("td");
        type.innerHTML = `<span class="result-type result-type-${item.type === "複" ? "multi" : "single"}">${item.type}</span>`;
        const value = document.createElement("td"); value.className = "result-content-cell";
        value.addEventListener("dragover", (event) => { event.preventDefault(); value.classList.add("is-drag-over"); });
        value.addEventListener("dragleave", () => value.classList.remove("is-drag-over"));
        value.addEventListener("drop", (event) => {
            event.preventDefault(); value.classList.remove("is-drag-over");
            const payload = JSON.parse(event.dataTransfer.getData("application/json"));
            const source = state.resultItems[payload.itemIndex];
            if (!source || payload.itemIndex === index && payload.tagIndex >= source.tags.length) return;
            const [moved] = source.tags.splice(payload.tagIndex, 1);
            state.resultItems[index].tags.push(moved);
            renderResultPreview();
            syncResultToInput();
        });
        for (const [tagIndex, text] of item.tags.entries()) {
            const tagWrap = document.createElement("span"); tagWrap.className = "result-tag-wrap";
            const tag = document.createElement("span"); tag.className = "result-tag"; tag.textContent = text; tag.draggable = true; tag.contentEditable = "true";
            tag.addEventListener("input", () => { item.tags[tagIndex] = tag.textContent.trim(); syncResultToInput(); });
            tag.addEventListener("dragstart", (event) => {
                event.dataTransfer.setData("application/json", JSON.stringify({ itemIndex: index, tagIndex }));
                tag.classList.add("is-dragging");
            });
            tag.addEventListener("dragend", () => tag.classList.remove("is-dragging"));
            tag.addEventListener("dragover", (event) => { event.preventDefault(); event.stopPropagation(); tag.classList.add("is-drag-over"); });
            tag.addEventListener("dragleave", () => tag.classList.remove("is-drag-over"));
            tag.addEventListener("drop", (event) => {
                event.preventDefault(); event.stopPropagation(); tag.classList.remove("is-drag-over");
                const payload = JSON.parse(event.dataTransfer.getData("application/json"));
                const source = state.resultItems[payload.itemIndex];
                if (!source) return;
                const [moved] = source.tags.splice(payload.tagIndex, 1);
                const destination = state.resultItems[index];
                let insertAt = tagIndex;
                if (payload.itemIndex === index && payload.tagIndex < tagIndex) insertAt -= 1;
                destination.tags.splice(insertAt, 0, moved);
                renderResultPreview();
                syncResultToInput();
            });
            const remove = document.createElement("button"); remove.type = "button"; remove.className = "result-tag-remove"; remove.textContent = "×"; remove.title = "この内容を削除";
            remove.addEventListener("click", () => { item.tags.splice(tagIndex, 1); renderResultPreview(); syncResultToInput(); });
            tagWrap.append(tag, remove); value.appendChild(tagWrap);
        }
        if (item.type === "複" || item.tags.length === 0) {
            const addButton = document.createElement("button"); addButton.type = "button"; addButton.className = "result-add-button"; addButton.textContent = "+"; addButton.title = "内容を追加";
            addButton.addEventListener("click", () => { const text = prompt("追加する内容"); if (!text || !text.trim()) return; item.tags.push(text.trim()); renderResultPreview(); syncResultToInput(); });
            value.appendChild(addButton);
        }
        row.append(name, type, value); body.appendChild(row);
    });
}

function configuredResultType(name) {
    const matches = (rows) => rows.some((row) => row.key.trim() === name);
    if (matches(state.editor.array)) return "複";
    if (matches(state.editor.single)) return "単";
    return null;
}

// 単複は抽出定義（設定）の分類を最優先し、未定義の項目は値が配列かどうかで判定する（サーバー側と同じ規則）。
function resolveResultType(name, sourceIsArray) {
    return configuredResultType(name) || (sourceIsArray ? "複" : "単");
}

export function refreshResultTypes() {
    let changed = false;
    for (const item of state.resultItems) {
        const type = resolveResultType(item.name, item.sourceIsArray);
        if (type !== item.type) { item.type = type; changed = true; }
    }
    if (changed) renderResultPreview();
}

export function updateResultPreview(raw) {
    try {
        const data = parseAiResult(raw);
        state.resultData = data;
        const hasGroups = Object.keys(data.single_fields || {}).length || Object.keys(data.array_fields || {}).length;
        const entries = hasGroups
            ? [...Object.entries(data.single_fields || {}), ...Object.entries(data.array_fields || {})]
            : Object.entries(data);
        state.resultItems = entries.map(([name, value]) => ({
            name,
            sourceIsArray: Array.isArray(value),
            type: resolveResultType(name, Array.isArray(value)),
            tags: resultTags(value),
        }));
        // AI回答の解析に成功したら、次の作業先である手修正タブを自動的に開く。
        if (state.resultItems.length) openSection("result-section-body");
    } catch (_error) { state.resultItems = []; }
    renderResultPreview();
}

export function syncResultToInput() {
    if (!state.resultData) return;
    const result = JSON.parse(JSON.stringify(state.resultData));
    const hasGroups = result.single_fields || result.array_fields;
    const target = hasGroups ? { ...(result.single_fields || {}), ...(result.array_fields || {}) } : result;
    for (const item of state.resultItems) {
        const original = target[item.name];
        target[item.name] = Array.isArray(original) || item.tags.length > 1 ? item.tags : (item.tags[0] || "");
    }
    if (hasGroups) {
        for (const item of state.resultItems) {
            if (Object.prototype.hasOwnProperty.call(result.single_fields || {}, item.name)) result.single_fields[item.name] = target[item.name];
            if (Object.prototype.hasOwnProperty.call(result.array_fields || {}, item.name)) result.array_fields[item.name] = target[item.name];
        }
    }
    byId("ai_json").value = JSON.stringify(result, null, 2);
}
