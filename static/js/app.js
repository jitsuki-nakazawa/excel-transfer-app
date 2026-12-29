// エントリーポイント：各モジュールを読み込み、画面のイベント配線のみを担当する。
import { state, byId, appendLog, apiFetch } from "./state.js";
import { initSectionToggles, updateSectionStatus } from "./sections.js";
import { PREFIX_TEMPLATE, PREFIX_CONFIG, PREFIX_PREFERENCES, saveItem, listItems, bytesToBase64, fileStem } from "./storage.js";
import { configFromRows, rowsFromConfig, renderEditor, syncConfig } from "./config-editor.js";
import { refreshSavedTemplates, refreshSavedConfigs, renderSavedTemplates, renderSavedConfigs } from "./saved-items.js";
import { copyPrompt, saveAiAnswer, clearAiAnswer, updateResultPreview, syncResultToInput } from "./result-preview.js";
import {
    refreshUserRegistrationPanel, refreshUsageSummary, clearSignedInUser, trySignIn,
    applySignedInUser, restoreSession, signOut,
} from "./account.js";
import { openOutputWithoutNavigation, renderTransferDetails, decodeTransferDetails, downloadTransferResult } from "./transfer.js";

let storageGeneration = 0;

function resetUserData() {
    storageGeneration++;
    state.template = null;
    state.resultData = null;
    state.resultItems = [];
    for (const id of ["template", "configFile", "templateName", "templateBase64", "templateSlot", "configSlot", "ai_json"]) {
        byId(id).value = "";
    }
    rowsFromConfig({ single_fields: {}, array_fields: {} });
    renderEditor();
    updateResultPreview("");
    renderSavedTemplates([]);
    renderSavedConfigs([]);
    byId("settingExperimentReportUrl").checked = false;
    byId("useExperimentReportUrlRules").value = "";
    byId("answerSaveStatus").textContent = "";
    byId("configSaveStatus").textContent = "";
    byId("logTableBody").replaceChildren();
    byId("logArea").textContent = "";
    updateSectionStatus("template", "未選択");
    updateSectionStatus("config", "未選択");
    updateSectionStatus("prompt", "未実施");
    updateSectionStatus("transfer", "未実施");
}

async function loadUserData() {
    resetUserData();
    const generation = storageGeneration;
    try {
        const [templates, configs, preferences] = await Promise.all([
            listItems(PREFIX_TEMPLATE), listItems(PREFIX_CONFIG), listItems(PREFIX_PREFERENCES),
        ]);
        if (generation !== storageGeneration) return;
        renderSavedTemplates(templates);
        renderSavedConfigs(configs);
        const savedAnswer = preferences.find((item) => item.slot === "ai-answer")?.content || "";
        byId("ai_json").value = savedAnswer;
        if (savedAnswer) {
            updateResultPreview(savedAnswer);
            updateSectionStatus("prompt", "実施済み", "サーバー保存済みAI回答");
        }
        const enabled = preferences.find((item) => item.slot === "experiment-report-url")?.content === true;
        byId("settingExperimentReportUrl").checked = enabled;
        byId("useExperimentReportUrlRules").value = enabled ? "1" : "";
    } catch (error) {
        if (generation !== storageGeneration) return;
        appendLog(`保存情報の読込エラー: ${error.message}`);
        alert(`保存情報を読み込めませんでした: ${error.message}`);
    }
}

function initSettingsModal() {
    const settingsModal = byId("settingsModal");
    const experimentReportCheckbox = byId("settingExperimentReportUrl");
    const experimentReportHiddenInput = byId("useExperimentReportUrlRules");
    const applyExperimentReportSetting = (enabled) => {
        experimentReportCheckbox.checked = enabled;
        experimentReportHiddenInput.value = enabled ? "1" : "";
    };
    applyExperimentReportSetting(false);
    experimentReportCheckbox.addEventListener("change", async () => {
        const enabled = experimentReportCheckbox.checked;
        experimentReportCheckbox.disabled = true;
        try {
            await saveItem(PREFIX_PREFERENCES, "experiment-report-url", enabled);
            applyExperimentReportSetting(enabled);
        } catch (error) {
            applyExperimentReportSetting(!enabled);
            alert(error.message);
        } finally {
            experimentReportCheckbox.disabled = false;
        }
    });
    const openSettingsModal = () => {
        settingsModal.classList.remove("hidden");
        refreshUserRegistrationPanel().catch((error) => { byId("registerUserStatus").textContent = error.message; });
    };
    const closeSettingsModal = () => settingsModal.classList.add("hidden");
    byId("openSettings").addEventListener("click", openSettingsModal);
    byId("closeSettings").addEventListener("click", closeSettingsModal);
    byId("closeSettingsBottom").addEventListener("click", closeSettingsModal);
    settingsModal.addEventListener("click", (event) => { if (event.target === settingsModal) closeSettingsModal(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !settingsModal.classList.contains("hidden")) closeSettingsModal(); });

    byId("registerUser").addEventListener("click", async () => {
        const departmentId = byId("departmentSelect").value;
        const userName = byId("registerUserName").value.trim();
        if (!departmentId) { byId("registerUserStatus").textContent = "所属課を選択してください。"; return; }
        if (!userName) { byId("registerUserStatus").textContent = "利用者名を入力してください。"; return; }
        try {
            const response = await apiFetch("/api/users", { method: "POST", body: new URLSearchParams({ department_id: departmentId, user_name: userName }) });
            const body = await response.json();
            if (!body.ok) throw new Error(body.error || "利用者の登録に失敗しました。");
            byId("registerUserName").value = "";
            applySignedInUser(body.user);
            await refreshUserRegistrationPanel(departmentId);
            byId("registerUserStatus").textContent = `利用者「${body.user.user_name}」を登録してサインインしました。`;
        } catch (error) { byId("registerUserStatus").textContent = error.message; }
    });

    byId("updateUser").addEventListener("click", async () => {
        const departmentId = byId("myDepartmentSelect").value;
        const userName = byId("myUserName").value.trim();
        if (!departmentId) { byId("updateUserStatus").textContent = "所属課を選択してください。"; return; }
        if (!userName) { byId("updateUserStatus").textContent = "利用者名を入力してください。"; return; }
        try {
            const response = await apiFetch("/api/users/update", { method: "POST", body: new URLSearchParams({ department_id: departmentId, user_name: userName }) });
            const body = await response.json();
            if (!body.ok) throw new Error(body.error || "利用者情報の修正に失敗しました。");
            applySignedInUser(body.user);
            await refreshUserRegistrationPanel(departmentId);
            byId("updateUserStatus").textContent = "登録情報を更新しました。";
        } catch (error) { byId("updateUserStatus").textContent = error.message; }
    });
}

function initUsageModal() {
    const usageModal = byId("usageModal");
    const openUsageModal = (event) => {
        if (event) event.preventDefault();
        usageModal.classList.remove("hidden");
        refreshUsageSummary().catch((error) => { byId("usageSummaryBody").textContent = error.message; });
    };
    const closeUsageModal = () => usageModal.classList.add("hidden");
    byId("openUsageSummary").addEventListener("click", openUsageModal);
    byId("closeUsage").addEventListener("click", closeUsageModal);
    byId("closeUsageBottom").addEventListener("click", closeUsageModal);
    usageModal.addEventListener("click", (event) => { if (event.target === usageModal) closeUsageModal(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !usageModal.classList.contains("hidden")) closeUsageModal(); });
}

function initSignIn() {
    document.addEventListener("authentication-required", clearSignedInUser);
    byId("signOutButton").addEventListener("click", async () => {
        try { await signOut(); }
        catch (error) { appendLog(error.message); alert(error.message); }
    });
    byId("signInButton").addEventListener("click", async () => {
        const systemId = byId("signInSystemId").value.trim();
        const password = byId("signInPassword").value;
        if (!systemId || !password) { byId("signInStatus").textContent = "情報システムIDとADパスワードを入力してください。"; return; }
        byId("signInButton").disabled = true;
        byId("signInStatus").textContent = "AD認証中です…";
        try {
            await trySignIn(systemId, password);
            byId("signInStatus").textContent = "";
            byId("signInSystemId").value = "";
        } catch (error) { byId("signInStatus").textContent = error.message; }
        finally {
            byId("signInPassword").value = "";
            byId("signInButton").disabled = false;
        }
    });
    byId("signInPassword").addEventListener("keydown", (event) => {
        if (event.key === "Enter") byId("signInButton").click();
    });
    restoreSession().catch((error) => {
        clearSignedInUser();
        byId("signInStatus").textContent = error.message;
    });
}

function initTemplatePanel() {
    byId("template").addEventListener("change", async (event) => {
        const file = event.target.files[0]; if (!file) return;
        try {
            state.template = { name: file.name, data: bytesToBase64(await file.arrayBuffer()) };
            byId("templateSlot").value = fileStem(file.name);
            byId("templateName").value = file.name;
            await saveItem(PREFIX_TEMPLATE, fileStem(file.name), state.template);
            await refreshSavedTemplates();
            appendLog(`Excelテンプレートを読み込み、自動保存しました: ${file.name}`);
            updateSectionStatus("template", "選択済み", file.name);
        } catch (error) { appendLog(error.message); alert(error.message); }
    });
    byId("saveTemplate").addEventListener("click", async () => {
        if (!state.template) return alert("先にExcelテンプレートを選択してください。");
        try {
            await saveItem(PREFIX_TEMPLATE, byId("templateSlot").value, state.template); await refreshSavedTemplates();
        } catch (error) { appendLog(error.message); alert(error.message); }
    });
}

function initConfigPanel() {
    byId("saveConfig").addEventListener("click", async () => {
        const status = byId("configSaveStatus");
        status.textContent = "";
        try {
            syncConfig();
            const name = byId("configSlot").value.trim();
            await saveItem(PREFIX_CONFIG, name, configFromRows());
            await refreshSavedConfigs();
            status.textContent = `「${name}」をサーバーに保存しました。`;
        } catch (error) {
            status.textContent = `保存できませんでした: ${error.message}`;
        }
    });
    byId("configSlot").addEventListener("input", () => { byId("configSaveStatus").textContent = ""; });
    byId("config-section-body").addEventListener("input", (event) => {
        if (event.target.closest(".editor-pane")) byId("configSaveStatus").textContent = "";
    });
    byId("downloadConfig").addEventListener("click", () => {
        const config = configFromRows();
        const slot = byId("configSlot").value.trim().replace(/[\\/:*?"<>|]/g, "_").replace(/[. ]+$/g, "");
        const fileName = `${slot || "抽出定義"}.json`;
        const blob = new Blob([JSON.stringify(config, null, 2)], { type: "application/json;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = fileName;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    byId("configFile").addEventListener("change", async (event) => {
        const file = event.target.files[0]; if (!file) return;
        byId("configSlot").value = fileStem(file.name);
        try {
            const config = JSON.parse(await file.text());
            rowsFromConfig(config); renderEditor();
            await saveItem(PREFIX_CONFIG, fileStem(file.name), config);
            await refreshSavedConfigs();
            appendLog(`抽出定義を読み込み、自動保存しました: ${file.name}`);
            updateSectionStatus("config", "選択済み", file.name);
        }
        catch (error) { alert(`抽出定義の読込・保存に失敗しました: ${error.message}`); }
    });
    for (const type of ["single", "array"]) document.querySelector(`.add-row[data-type="${type}"]`).addEventListener("click", () => { state.editor[type].push({ key: "", prompt: "" }); renderEditor(); });
    byId("tabSingle").addEventListener("click", () => { state.activeTab = "single"; renderEditor(); });
    byId("tabArray").addEventListener("click", () => { state.activeTab = "array"; renderEditor(); });
}

function initPromptPanel() {
    byId("copyPrompt").addEventListener("click", copyPrompt);
    byId("saveAiAnswer").addEventListener("click", saveAiAnswer);
    byId("clearAiAnswer").addEventListener("click", clearAiAnswer);
    byId("ai_json").addEventListener("input", () => {
        updateSectionStatus("prompt", byId("ai_json").value.trim() ? "入力済み" : "未実施");
        updateResultPreview(byId("ai_json").value);
    });
}

function initTransferForm() {
    byId("openOutputFile").addEventListener("click", (event) => openOutputWithoutNavigation(event, "openOutputFile", "出力Excelを開きました。"));
    byId("openOutputFolder").addEventListener("click", (event) => openOutputWithoutNavigation(event, "openOutputFolder", "出力フォルダを開きました。"));
    document.querySelector("form").addEventListener("submit", async (event) => {
        event.preventDefault();
        syncConfig();
        syncResultToInput();
        if (!state.template) { appendLog("エラー: Excelテンプレートを選択または保存一覧から読み込んでください。"); alert("Excelテンプレートを選択または保存一覧から読み込んでください。"); return; }
        if (!byId("ai_json").value.trim()) { appendLog("エラー: AI回答JSONを貼り付けてください。"); alert("AI回答JSONを貼り付けてください。"); return; }
        const config = configFromRows();
        const fieldCount = Object.keys(config.single_fields).length + Object.keys(config.array_fields).length;
        appendLog(`転記を開始しました。定義項目: ${fieldCount}件、AI回答: ${byId("ai_json").value.trim().length}文字。`);
        appendLog("Excelファイルを作成しています。完了後にダウンロードされます。");
        byId("templateBase64").value = state.template.data;
        byId("templateName").value = state.template.name;
        const form = event.currentTarget;
        try {
            const response = await apiFetch(form.action, { method: "POST", body: new FormData(form) });
            if (!response.ok) {
                let message = `サーバーエラー（HTTP ${response.status}）`;
                try { const errorBody = await response.json(); if (errorBody.error) message += `: ${errorBody.error}`; } catch (_error) { }
                throw new Error(message);
            }
            const details = decodeTransferDetails(response.headers.get("X-Transfer-Details"));
            const counts = details.counts || { success: 0, fail: 0 };
            appendLog(`転記完了: 正常 ${counts.success}件 / 失敗 ${counts.fail}件`);
            updateSectionStatus("transfer", "完了", `${counts.success}件成功 / ${counts.fail}件失敗`);
            renderTransferDetails(details.details || []);
            downloadTransferResult(response, await response.blob());
            appendLog("転記済みExcelをダウンロードしました。");
        } catch (error) {
            appendLog(`転記エラー: ${error.message}`);
        }
    });
}

async function init() {
    rowsFromConfig({ single_fields: {}, array_fields: {} });
    renderEditor();
    initSectionToggles();
    initSettingsModal();
    initUsageModal();
    initTemplatePanel();
    initConfigPanel();
    initPromptPanel();
    initTransferForm();
    document.addEventListener("user-ready", loadUserData);
    document.addEventListener("user-cleared", resetUserData);
    initSignIn();
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
} else {
    init();
}
