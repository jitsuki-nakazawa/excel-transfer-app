// AD認証済み利用者の保存情報をサーバーAPIで管理する。
import { apiFetch } from "./state.js";

export const PREFIX_TEMPLATE = "template:";
export const PREFIX_CONFIG = "config:";
export const PREFIX_PREFERENCES = "preferences:";

async function modify(action, prefix, slot, extra = {}) {
    const response = await apiFetch("/api/saved-items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, prefix, slot, ...extra }),
    });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.error || "保存情報の変更に失敗しました。");
}

export function saveItem(prefix, slot, content) {
    return modify("save", prefix, slot, { content });
}

export async function listItems(prefix) {
    const response = await apiFetch(`/api/saved-items?prefix=${encodeURIComponent(prefix)}`);
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.error || "保存情報の取得に失敗しました。");
    return body.items;
}

export function deleteItem(prefix, slot) {
    return modify("delete", prefix, slot);
}

export function renameItem(prefix, slot, newSlot) {
    return modify("rename", prefix, slot, { newSlot });
}

export function bytesToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    for (let index = 0; index < bytes.length; index += 0x8000) {
        binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
    }
    return btoa(binary);
}

export function fileStem(fileName) {
    return String(fileName || "").replace(/\.(xlsx|xlsm|json)$/i, "");
}
