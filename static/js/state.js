// 画面全体で共有する状態と、DOM取得・ログ出力の共通ヘルパー。
export const state = {
    template: null,
    editor: { single: [], array: [] },
    activeTab: "single",
    resultItems: [],
    resultData: null,
};

export const byId = (id) => document.getElementById(id);

export function appendLog(message) {
    const area = byId("logArea");
    if (!area) return;
    const stamp = new Date().toLocaleTimeString("ja-JP");
    area.textContent += `\n[${stamp}] > ${message}`;
    area.scrollTop = area.scrollHeight;
}
