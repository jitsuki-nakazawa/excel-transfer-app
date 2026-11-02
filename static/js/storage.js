// IndexedDBによるテンプレート/抽出定義の保存と、AI回答のlocalStorageキー。
export const DB_NAME = "report-transfer-flask";
export const STORE_NAME = "items";
export const PREFIX_TEMPLATE = "template:";
export const PREFIX_CONFIG = "config:";
export const AI_ANSWER_KEY = "report-transfer-ai-answer";

export function openDb() {
    return new Promise((resolve, reject) => {
        const request = indexedDB.open(DB_NAME, 1);
        request.onupgradeneeded = () => request.result.createObjectStore(STORE_NAME, { keyPath: "id" });
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
    });
}

export function storeId(prefix, slot) { return `${prefix}${slot.trim().toLowerCase()}`; }

export async function saveItem(prefix, slot, content) {
    const name = String(slot || "").trim();
    if (!name) throw new Error("保存名を入力してください。");
    const db = await openDb();
    return new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).put({ id: storeId(prefix, name), prefix, slot: name, content, updatedAt: new Date().toISOString() });
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); reject(tx.error); };
    });
}

export async function listItems(prefix) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
        const request = db.transaction(STORE_NAME, "readonly").objectStore(STORE_NAME).getAll();
        request.onsuccess = () => { db.close(); resolve(request.result.filter((item) => item.prefix === prefix).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))); };
        request.onerror = () => { db.close(); reject(request.error); };
    });
}

export async function deleteItem(prefix, slot) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).delete(storeId(prefix, slot));
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); reject(tx.error); };
    });
}

export async function renameItem(prefix, oldSlot, newSlot) {
    const next = String(newSlot || "").trim();
    if (!next || next.toLowerCase() === oldSlot.toLowerCase()) return;
    const db = await openDb();
    return new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, "readwrite");
        const store = tx.objectStore(STORE_NAME);
        const getRequest = store.get(storeId(prefix, oldSlot));
        getRequest.onsuccess = () => {
            const item = getRequest.result;
            if (!item) { reject(new Error("対象の保存データが見つかりません。")); return; }
            store.delete(item.id);
            store.put({ ...item, id: storeId(prefix, next), slot: next, updatedAt: new Date().toISOString() });
        };
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); reject(tx.error); };
    });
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
