// セクションの開閉（アコーディオン）と、閉じたときも見えるステータス表示。
import { byId } from "./state.js";

const STATUS_DONE_WORDS = ["選択済み", "実施済み", "完了", "入力済み"];

export function initSectionToggles() {
    document.querySelectorAll(".section-header").forEach((header) => {
        header.addEventListener("click", () => toggleSection(header));
    });
    document.querySelectorAll(".section-close").forEach((closeButton) => {
        closeButton.addEventListener("click", () => closeSection(closeButton.dataset.target));
    });
}

function headerFor(targetId) {
    return document.querySelector(`.section-header[data-target="${targetId}"]`);
}

function toggleSection(header) {
    const body = byId(header.dataset.target);
    const expanded = header.getAttribute("aria-expanded") === "true";
    header.setAttribute("aria-expanded", String(!expanded));
    if (body) body.classList.toggle("hidden", expanded);
}

export function openSection(targetId) {
    const body = byId(targetId);
    if (!body) return;
    const header = headerFor(targetId);
    if (header) header.setAttribute("aria-expanded", "true");
    body.classList.remove("hidden");
}

function closeSection(targetId) {
    const body = byId(targetId);
    if (!body) return;
    const header = headerFor(targetId);
    if (header) {
        header.setAttribute("aria-expanded", "false");
        header.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    body.classList.add("hidden");
}

export function updateSectionStatus(sectionKey, status, detail = "") {
    const el = byId(`${sectionKey}SectionStatus`);
    if (!el) return;
    el.textContent = detail ? `${status}：${detail}` : status;
    el.classList.toggle("status-done", STATUS_DONE_WORDS.includes(status));
}

