let currentTabId = null;
let currentHost = "";
let currentChatbot = "Chatbot";

function refreshHealth() {
  const badge = document.getElementById("backend-badge");
  const note = document.getElementById("backend-note");

  chrome.runtime.sendMessage({ type: "CHECK_HEALTH" }, (resp) => {
    if (chrome.runtime.lastError || !resp || !resp.ok) {
      badge.textContent = "Offline";
      badge.className = "badge err";
      note.textContent = "Run: uvicorn api:app --host 127.0.0.1 --port 8765";
      return;
    }
    badge.textContent = "Online";
    badge.className = "badge ok";
    note.textContent = resp.data.has_env_key
      ? "Connected · GEMINI_API_KEY active from .env"
      : "Connected · Free Local Mode active (add Gemini key for Gemini 2.5 Flash)";
  });
}

async function initPopup() {
  refreshHealth();

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab && tab.url) {
    currentTabId = tab.id;
    try {
      currentHost = new URL(tab.url).hostname.toLowerCase();
    } catch {
      currentHost = "";
    }
  }
  document.getElementById("site-host-label").textContent = `Site: ${currentHost || "Unavailable"}`;

  const stored = await chrome.storage.local.get({
    autoAudit: true,
    geminiApiKey: "",
    enabledHosts: {},
  });

  document.getElementById("auto-audit").checked = Boolean(stored.autoAudit);
  document.getElementById("api-key-input").value = stored.geminiApiKey || "";
  document.getElementById("enable-site").checked = Boolean(
    currentHost && stored.enabledHosts[currentHost]
  );

  grabLatestFromTab();
}

function grabLatestFromTab() {
  if (!currentTabId) return;
  chrome.tabs.sendMessage(currentTabId, { type: "GET_LATEST_PAIR" }, (resp) => {
    if (chrome.runtime.lastError || !resp || !resp.ok) return;
    currentChatbot = resp.chatbot || currentHost || "Chatbot";
    if (resp.question) document.getElementById("quick-question").value = resp.question;
    if (resp.answer) document.getElementById("quick-answer").value = resp.answer;
  });
}

async function saveSettings() {
  const autoAudit = document.getElementById("auto-audit").checked;
  const enableSite = document.getElementById("enable-site").checked;
  const geminiApiKey = document.getElementById("api-key-input").value.trim();

  const stored = await chrome.storage.local.get({ enabledHosts: {} });
  const enabledHosts = { ...(stored.enabledHosts || {}) };
  if (currentHost) {
    if (enableSite) enabledHosts[currentHost] = true;
    else delete enabledHosts[currentHost];
  }

  const nextSettings = { autoAudit, enabledHosts, geminiApiKey };
  await chrome.storage.local.set(nextSettings);

  if (currentTabId) {
    chrome.tabs.sendMessage(currentTabId, {
      type: "SETTINGS_UPDATED",
      settings: nextSettings,
    }).catch(() => {});
  }

  const saveStatus = document.getElementById("save-status");
  saveStatus.textContent = "Settings saved ✓";
  setTimeout(() => {
    saveStatus.textContent = "";
  }, 2000);
}

document.getElementById("save-settings").addEventListener("click", saveSettings);
document.getElementById("auto-audit").addEventListener("change", saveSettings);
document.getElementById("enable-site").addEventListener("change", saveSettings);
document.getElementById("grab-latest").addEventListener("click", grabLatestFromTab);

document.getElementById("run-quick-audit").addEventListener("click", () => {
  const question = document.getElementById("quick-question").value.trim();
  const answer = document.getElementById("quick-answer").value.trim();
  const feedback = document.getElementById("audit-feedback");

  if (!question || !answer) {
    feedback.textContent = "Please fill in both Question and Answer.";
    feedback.style.color = "#991b1b";
    return;
  }

  feedback.textContent = "⏳ Auditing with live web search & sandbox...";
  feedback.style.color = "#1d4ed8";

  chrome.runtime.sendMessage(
    {
      type: "AUDIT_ANSWER",
      payload: { question, answer, chatbot: currentChatbot },
    },
    (resp) => {
      if (chrome.runtime.lastError || !resp || !resp.ok) {
        feedback.textContent = chrome.runtime.lastError?.message || resp?.error || "Audit failed.";
        feedback.style.color = "#991b1b";
        return;
      }
      const r = resp.data.report;
      feedback.textContent = `${r.verdict} (${r.accuracy_score}/100) — ${r.error_category}`;
      feedback.style.color = r.verdict === "CORRECT" ? "#166534" : "#991b1b";

      if (currentTabId) {
        chrome.tabs.sendMessage(currentTabId, {
          type: "SHOW_RESULT_DRAWER",
          chatbot: currentChatbot,
          question,
          answer,
          result: resp.data,
        }).catch(() => {});
      }
    }
  );
});

initPopup();
