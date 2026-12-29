const form = document.getElementById("transfer-form");
const configFile = document.getElementById("config-file");
const source = document.getElementById("source");
const answerFile = document.getElementById("answer-file");
const answer = document.getElementById("answer");
const status = document.getElementById("status");
const details = document.getElementById("details");
const submit = document.getElementById("submit");
const extract = document.getElementById("extract");

async function readConfig() {
    if (!configFile.files.length) throw new Error("抽出定義JSONを選択してください。");
    const text = await configFile.files[0].text();
    const config = JSON.parse(text);
    if (!config || Array.isArray(config) || typeof config !== "object") {
        throw new Error("抽出定義の最上位はJSONオブジェクトにしてください。");
    }
    return { text, config };
}

configFile.addEventListener("change", async () => {
    answer.value = "";
    try {
        await readConfig();
        status.textContent = "抽出定義を読み込みました。";
    } catch (error) {
        status.textContent = `抽出定義を読み込めません: ${error.message}`;
    }
});

source.addEventListener("change", () => {
    answer.value = "";
    status.textContent = "抽出元資料が変更されました。AI抽出を実行してください。";
});

answerFile.addEventListener("change", async () => {
    if (!answerFile.files.length) return;
    try {
        answer.value = await answerFile.files[0].text();
        status.textContent = "回答JSONを読み込みました。";
    } catch (error) {
        status.textContent = `回答JSONを読み込めません: ${error.message}`;
    }
});

extract.addEventListener("click", async () => {
    extract.disabled = true;
    submit.disabled = true;
    configFile.disabled = true;
    source.disabled = true;
    answer.disabled = true;
    answerFile.disabled = true;
    answer.value = "";
    details.replaceChildren();
    status.textContent = "Bedrockで抽出中です。";
    try {
        const { text } = await readConfig();
        if (!source.files.length) throw new Error("抽出元資料を選択してください。");
        const data = new FormData();
        data.set("config_json", text);
        data.set("source", source.files[0]);
        const response = await fetch(new URL("extract", form.action), {
            method: "POST",
            headers: { "X-Requested-With": "XMLHttpRequest" },
            body: data,
        });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.error || `HTTP ${response.status}`);
        answer.value = result.ai_json;
        status.textContent = "抽出結果を確認・修正してから転記してください。";
    } catch (error) {
        status.textContent = `AI抽出できません: ${error.message}`;
    } finally {
        extract.disabled = false;
        submit.disabled = false;
        configFile.disabled = false;
        source.disabled = false;
        answer.disabled = false;
        answerFile.disabled = false;
    }
});

form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    extract.disabled = true;
    details.replaceChildren();
    status.textContent = "転記中です。";
    try {
        const { text } = await readConfig();
        const data = new FormData(form);
        data.set("config_json", text);
        data.set("ai_json", answer.value);
        const response = await fetch(form.action, {
            method: "POST",
            headers: { "X-Requested-With": "XMLHttpRequest" },
            body: data,
        });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.error || `HTTP ${response.status}`);
        const bytes = Uint8Array.from(atob(result.file_base64), (character) => character.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = result.filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        status.textContent = `転記結果: 成功 ${result.counts.success}件、失敗 ${result.counts.fail}件。`;
        for (const item of result.details) {
            const row = document.createElement("li");
            row.textContent = `${item.name}: ${item.status === "success" ? "成功" : `失敗（${item.reason}）`}`;
            details.appendChild(row);
        }
    } catch (error) {
        status.textContent = `転記できません: ${error.message}`;
    } finally {
        submit.disabled = false;
        extract.disabled = false;
    }
});
