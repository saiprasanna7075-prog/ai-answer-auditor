const DEFAULT_API_BASE = "http://127.0.0.1:8765";

async function getSettings() {
  const stored = await chrome.storage.local.get({
    apiBase: DEFAULT_API_BASE,
    geminiApiKey: "",
    autoAudit: true,
    enabledHosts: {},
  });
  return stored;
}

async function checkBackendHealth() {
  const { apiBase } = await getSettings();
  const base = (apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const response = await fetch(`${base}/health`, { method: "GET" });
  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`);
  }
  return response.json();
}

async function runAuditRequest(payload) {
  const { apiBase, geminiApiKey } = await getSettings();
  const base = (apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const headers = { "Content-Type": "application/json" };
  if (geminiApiKey && geminiApiKey.trim()) {
    headers["X-Gemini-Api-Key"] = geminiApiKey.trim();
  }

  const response = await fetch(`${base}/api/audit`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      question: payload.question,
      answer: payload.answer,
      chatbot: payload.chatbot || "Unknown",
      page_url: payload.pageUrl || "",
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Backend returned HTTP ${response.status}`);
  }
  return data;
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "audit-selected-answer",
    title: "Audit Selected Answer with AI Answer Auditor",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== "audit-selected-answer" || !tab || !tab.id) {
    return;
  }
  chrome.tabs.sendMessage(tab.id, {
    type: "AUDIT_SELECTION",
    selectedText: info.selectionText || "",
  }).catch(() => {});
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") {
    return false;
  }

  if (message.type === "CHECK_HEALTH") {
    checkBackendHealth()
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (message.type === "AUDIT_ANSWER") {
    runAuditRequest(message.payload || {})
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  return false;
});
