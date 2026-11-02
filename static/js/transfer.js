// 転記結果の表示・ダウンロード処理、出力ファイル/フォルダを開くリンクの補助。
import { byId, appendLog, apiFetch } from "./state.js";

export async function openOutputWithoutNavigation(event, targetId, successMessage) {
    event.preventDefault();
    const scrollY = window.scrollY;
    try {
        const response = await apiFetch(event.currentTarget.href, { method: "POST", redirect: "follow" });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        appendLog(successMessage);
    } catch (error) {
        appendLog(`出力先を開けませんでした: ${error.message}`);
    } finally {
        window.scrollTo(0, scrollY);
    }
}

export function renderTransferDetails(details) {
    const body = byId("logTableBody");
    body.innerHTML = "";
    if (!details.length) {
        body.innerHTML = '<tr><td colspan="3" class="log-empty">転記対象がありません。</td></tr>';
        return;
    }
    for (const item of details) {
        const row = document.createElement("tr");
        const name = document.createElement("td");
        const status = document.createElement("td");
        const text = document.createElement("td");
        name.textContent = item.name || "";
        status.textContent = item.status === "success" ? "正常" : `失敗${item.reason ? `: ${item.reason}` : ""}`;
        status.className = item.status === "success" ? "log-success" : "log-error";
        text.textContent = item.value || "";
        row.append(name, status, text);
        body.appendChild(row);
    }
}

export function decodeTransferDetails(encoded) {
    const binary = atob(encoded || "");
    const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
    return JSON.parse(new TextDecoder("utf-8").decode(bytes));
}

export function downloadTransferResult(response, blob) {
    const disposition = response.headers.get("Content-Disposition") || "";
    const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const fileName = encodedName ? decodeURIComponent(encodedName[1]) : "転記後.xlsx";
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = fileName; document.body.appendChild(link); link.click(); link.remove();
    URL.revokeObjectURL(url);
}
