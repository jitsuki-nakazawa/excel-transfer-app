// 画面全体で共有する状態と、DOM取得・ログ出力の共通ヘルパー。
export const state = {
    template: null,
    editor: { single: [], array: [] },
    activeTab: "single",
    resultItems: [],
    resultData: null,
};

export const byId = (id) => document.getElementById(id);

export async function apiFetch(url, options = {}) {
    if (typeof url === "string" && url.startsWith("/api/")) {
        url = document.querySelector('meta[name="app-root"]').content + url.slice(1);
    }
    const headers = new Headers(options.headers);
    if ((options.method || "GET").toUpperCase() === "POST") {
        headers.set("X-CSRF-Token", document.querySelector('meta[name="csrf-token"]').content);
    }
    const response = await fetch(url, { ...options, headers });
    if (response.status === 401) {
        document.dispatchEvent(new Event("authentication-required"));
    }
    return response;
}

export function appendLog(message) {
    const area = byId("logArea");
    if (!area) return;
    const stamp = new Date().toLocaleTimeString("ja-JP");
    area.textContent += `\n[${stamp}] > ${message}`;
    area.scrollTop = area.scrollHeight;
}
