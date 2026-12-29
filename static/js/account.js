// 所属課・利用者登録、サインイン、部門別利用状況（表とグラフ）。
import { byId, apiFetch } from "./state.js";

let authenticatedSystemId = null;
let readySystemId = null;
localStorage.removeItem("report-transfer-signed-in-system-id");

export async function loadDepartments() {
    const response = await apiFetch("/api/departments");
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "所属課の取得に失敗しました。");
    return body.departments;
}

function renderDepartmentOptions(departments, selectedId) {
    const select = byId("departmentSelect");
    select.innerHTML = "";
    for (const department of departments) {
        const option = document.createElement("option");
        option.value = String(department.id);
        option.textContent = department.name;
        select.appendChild(option);
    }
    if (selectedId) select.value = String(selectedId);
}

async function loadMyUser() {
    if (!authenticatedSystemId) return null;
    const response = await apiFetch("/api/users");
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "利用者情報の取得に失敗しました。");
    return body.users[0] || null;
}

function renderMyUser(user) {
    const editor = byId("myUserEditor");
    const empty = byId("myUserEmpty");
    if (!user) {
        editor.classList.add("hidden");
        empty.classList.remove("hidden");
        return;
    }
    editor.classList.remove("hidden");
    empty.classList.add("hidden");
    byId("myDepartmentSelect").value = String(user.department_id);
    byId("myUserName").value = user.user_name;
    byId("myUserSystemId").textContent = user.system_id;
}

export async function refreshUserRegistrationPanel(selectedDepartmentId) {
    if (!authenticatedSystemId) {
        byId("registerUserStatus").textContent = "先にAD認証でサインインしてください。";
        return;
    }
    const [departments, myUser] = await Promise.all([loadDepartments(), loadMyUser()]);
    renderDepartmentOptions(departments, selectedDepartmentId);
    const myDepartmentSelect = byId("myDepartmentSelect");
    myDepartmentSelect.innerHTML = byId("departmentSelect").innerHTML;
    if (myUser) myDepartmentSelect.value = String(myUser.department_id);
    renderMyUser(myUser);
}


async function loadUsageSummary() {
    const response = await apiFetch("/api/usage-summary");
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "部門別利用状況の取得に失敗しました。");
    return body.summary;
}

function renderUsageSummary(summary) {
    const body = byId("usageSummaryBody");
    body.innerHTML = "";
    if (!summary.length) {
        body.innerHTML = '<tr><td colspan="4" class="log-empty">部門データがありません。</td></tr>';
        return;
    }
    for (const row of summary) {
        const tr = document.createElement("tr");
        const name = document.createElement("td"); name.textContent = row.department_name;
        const userCount = document.createElement("td"); userCount.textContent = row.user_count;
        const usageCount = document.createElement("td"); usageCount.textContent = row.usage_count;
        const lastUsed = document.createElement("td"); lastUsed.textContent = row.last_used_at || "-";
        tr.append(name, userCount, usageCount, lastUsed);
        body.appendChild(tr);
    }
}

function renderUsageChart(summary) {
    const chart = byId("usageChart");
    chart.innerHTML = "";
    if (!summary.length) return;
    const maxCount = Math.max(1, ...summary.map((row) => row.usage_count));
    for (const row of summary) {
        const bar = document.createElement("div");
        bar.className = "usage-bar-row";
        const label = document.createElement("span"); label.className = "usage-bar-label"; label.textContent = row.department_name;
        const track = document.createElement("span"); track.className = "usage-bar-track";
        const fill = document.createElement("span"); fill.className = "usage-bar-fill";
        fill.style.width = `${(row.usage_count / maxCount) * 100}%`;
        track.appendChild(fill);
        const count = document.createElement("span"); count.className = "usage-bar-count"; count.textContent = row.usage_count;
        bar.append(label, track, count);
        chart.appendChild(bar);
    }
}

export async function refreshUsageSummary() {
    const summary = await loadUsageSummary();
    renderUsageSummary(summary);
    renderUsageChart(summary);
}

export function applySignedInUser(user) {
    const changed = readySystemId !== user.system_id;
    readySystemId = user.system_id;
    authenticatedSystemId = user.system_id;
    byId("signedInUserLabel").textContent = `サインイン中：${user.user_name}（${user.department_name}）`;
    byId("signOutButton").classList.remove("hidden");
    byId("signInModal").classList.add("hidden");
    if (changed) document.dispatchEvent(new Event("user-ready"));
}

export function clearSignedInUser() {
    authenticatedSystemId = null;
    readySystemId = null;
    byId("registerSystemId").value = "";
    byId("signInPassword").value = "";
    byId("signedInUserLabel").textContent = "";
    byId("signOutButton").classList.add("hidden");
    byId("settingsModal").classList.add("hidden");
    byId("usageModal").classList.add("hidden");
    renderMyUser(null);
    byId("signInModal").classList.remove("hidden");
    document.dispatchEvent(new Event("user-cleared"));
}

function applySession(body) {
    if (!body.system_id) {
        clearSignedInUser();
        return;
    }
    byId("registerSystemId").value = body.system_id;
    byId("signOutButton").classList.remove("hidden");
    byId("signInModal").classList.add("hidden");
    if (body.user) {
        applySignedInUser(body.user);
    } else {
        authenticatedSystemId = body.system_id;
        byId("signedInUserLabel").textContent = `AD認証済み：${authenticatedSystemId}（利用者登録が必要です）`;
        byId("openSettings").click();
    }
}

export async function trySignIn(systemId, password) {
    const response = await apiFetch("/api/sign-in", {
        method: "POST", body: new URLSearchParams({ system_id: systemId, password }),
    });
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "サインインに失敗しました。");
    applySession(body);
    return body.user;
}

export async function restoreSession() {
    const response = await apiFetch("/api/session");
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "セッションを確認できませんでした。");
    applySession(body);
}

export async function signOut() {
    const response = await apiFetch("/api/sign-out", { method: "POST" });
    const body = await response.json();
    if (!body.ok) throw new Error(body.error || "サインアウトに失敗しました。");
    clearSignedInUser();
}
