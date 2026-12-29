// テンプレート/抽出定義の「保存済み一覧」表示（選択・名前変更・削除）。
import { byId, appendLog, state } from "./state.js";
import { PREFIX_TEMPLATE, PREFIX_CONFIG, listItems, deleteItem, renameItem } from "./storage.js";
import { rowsFromConfig, renderEditor } from "./config-editor.js";
import { updateSectionStatus } from "./sections.js";

async function modifySavedItem(operation) {
    try { await operation(); }
    catch (error) { appendLog(error.message); alert(error.message); }
}

export function renderSavedTemplates(items) {
    const target = byId("templateSavedList");
    target.innerHTML = items.length ? "" : "<p class=field-note>保存済みテンプレートなし</p>";
    for (const item of items) {
        const row = document.createElement("div"); row.className = "saved-item";
        const select = document.createElement("button"); select.type = "button"; select.className = "saved-select"; select.textContent = item.slot;
        select.addEventListener("click", () => {
            state.template = item.content;
            byId("templateName").value = item.content.name;
            byId("templateSlot").value = item.slot;
            updateSectionStatus("template", "選択済み", item.content.name);
            appendLog(`保存済みExcelテンプレートを選択しました: ${item.slot}`);
        });
        const rename = document.createElement("button"); rename.type = "button"; rename.className = "btn-mini"; rename.textContent = "名前変更";
        rename.addEventListener("click", () => modifySavedItem(async () => { const next = prompt("新しい保存名", item.slot); if (next) { await renameItem(PREFIX_TEMPLATE, item.slot, next); await refreshSavedTemplates(); } }));
        const remove = document.createElement("button"); remove.type = "button"; remove.className = "btn-mini btn-mini-danger"; remove.textContent = "削除";
        remove.addEventListener("click", () => modifySavedItem(async () => { await deleteItem(PREFIX_TEMPLATE, item.slot); await refreshSavedTemplates(); }));
        row.append(select, rename, remove); target.appendChild(row);
    }
}

export async function refreshSavedTemplates() { renderSavedTemplates(await listItems(PREFIX_TEMPLATE)); }

export function renderSavedConfigs(items) {
    const target = byId("configSavedList");
    target.innerHTML = items.length ? "" : "<p class=field-note>保存済み定義なし</p>";
    for (const item of items) {
        const row = document.createElement("div"); row.className = "saved-item";
        const select = document.createElement("button"); select.type = "button"; select.className = "saved-select"; select.textContent = item.slot;
        select.addEventListener("click", () => {
            byId("configSlot").value = item.slot;
            rowsFromConfig(item.content); renderEditor();
            updateSectionStatus("config", "選択済み", item.slot);
        });
        const rename = document.createElement("button"); rename.type = "button"; rename.className = "btn-mini"; rename.textContent = "名前変更";
        rename.addEventListener("click", () => modifySavedItem(async () => { const next = prompt("新しい保存名", item.slot); if (next) { await renameItem(PREFIX_CONFIG, item.slot, next); await refreshSavedConfigs(); } }));
        const remove = document.createElement("button"); remove.type = "button"; remove.className = "btn-mini btn-mini-danger"; remove.textContent = "削除";
        remove.addEventListener("click", () => modifySavedItem(async () => { await deleteItem(PREFIX_CONFIG, item.slot); await refreshSavedConfigs(); }));
        row.append(select, rename, remove); target.appendChild(row);
    }
}

export async function refreshSavedConfigs() { renderSavedConfigs(await listItems(PREFIX_CONFIG)); }
