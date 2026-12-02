(() => {
  if (window.__aiAnswerAuditorLoaded) return;
  window.__aiAnswerAuditorLoaded = true;

  const { detectAdapter, collectPairs, isStreaming } = window.AIAuditorAdapters;

  const auditCache = new Map();
  const inFlightKeys = new Set();
  const seenHistoricalKeys = new Set();

  let settings = {
    autoAudit: true,
    enabledHosts: {},
  };
  let initialScanDone = false;
  let scanTimer = null;
  let activeDrawerData = null;

  function hashPair(question, answer) {
    const str = `${question}\u0000${answer}`;
    let h = 2166136261;
    for (let i = 0; i < str.length; i += 1) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return `k_${(h >>> 0).toString(36)}_${str.length}`;
  }

  function escapeHtml(text) {
    return String(text ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeHttpUrl(url) {
    return /^https?:\/\//i.test(String(url || "").trim()) ? String(url).trim() : "";
  }

  function verdictMeta(verdict) {
    if (verdict === "CORRECT") {
      return { icon: "✅", label: "Correct", bg: "#ecfdf3", border: "#16a34a", color: "#14532d" };
    }
    if (verdict === "PARTIALLY INCORRECT") {
      return {
        icon: "⚠️",
        label: "Partially Incorrect",
        bg: "#fefce8",
        border: "#ca8a04",
        color: "#713f12",
      };
    }
    return { icon: "❌", label: "Incorrect", bg: "#fef2f2", border: "#dc2626", color: "#7f1d1d" };
  }

  function ensureDrawerHost() {
    let host = document.getElementById("ai-auditor-drawer-host");
    if (host) return host;

    host = document.createElement("div");
    host.id = "ai-auditor-drawer-host";
    host.style.cssText = "all: initial; position: fixed; z-index: 2147483647;";
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host { all: initial; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
        .backdrop {
          position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45);
          display: none; justify-content: flex-end; z-index: 2147483647;
        }
        .backdrop.open { display: flex; }
        .drawer {
          width: min(540px, 94vw); height: 100vh; background: #ffffff; color: #0f172a;
          box-shadow: -8px 0 32px rgba(15, 23, 42, 0.25); display: flex; flex-direction: column;
          overflow: hidden;
        }
        .header {
          padding: 16px 20px; border-bottom: 1px solid #e2e8f0;
          display: flex; align-items: center; justify-content: space-between; gap: 12px;
          background: #f8fafc;
        }
        .title { font-size: 16px; font-weight: 700; margin: 0; }
        .subtitle { font-size: 12px; color: #475569; margin-top: 2px; }
        .close-btn {
          border: 1px solid #cbd5e1; background: #fff; color: #0f172a;
          border-radius: 8px; padding: 6px 10px; cursor: pointer; font-weight: 600;
        }
        .body { padding: 18px 20px; overflow-y: auto; flex: 1; font-size: 13.5px; line-height: 1.5; }
        .banner {
          border-radius: 10px; padding: 12px 14px; border-left: 5px solid;
          margin-bottom: 14px;
        }
        .banner-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
        .verdict-text { font-size: 15px; font-weight: 700; }
        .pill {
          display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 12px;
          font-weight: 600; background: rgba(15, 23, 42, 0.08);
        }
        .tabs { display: flex; gap: 6px; border-bottom: 1px solid #e2e8f0; margin-bottom: 14px; }
        .tab-btn {
          border: none; background: transparent; padding: 8px 10px; cursor: pointer;
          font-size: 13px; font-weight: 600; color: #64748b; border-bottom: 2px solid transparent;
        }
        .tab-btn.active { color: #2563eb; border-bottom-color: #2563eb; }
        .section-label { font-size: 12px; font-weight: 700; text-transform: uppercase; color: #475569; margin: 12px 0 6px; letter-spacing: 0.03em; }
        .card {
          background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px;
          padding: 11px 13px; white-space: pre-wrap; word-break: break-word;
        }
        .card.fixed { background: #f0fdf4; border-color: #bbf7d0; }
        .copy-row { display: flex; justify-content: flex-end; margin-top: 6px; }
        .mini-btn {
          border: 1px solid #cbd5e1; background: #fff; color: #0f172a;
          border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
        }
        .mini-btn:hover { background: #f1f5f9; }
        .claim-item {
          border: 1px solid #e2e8f0; border-radius: 8px; padding: 9px 11px; margin-bottom: 8px;
        }
        .claim-status { font-weight: 700; font-size: 12px; margin-bottom: 4px; }
        .source-item {
          border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; margin-bottom: 8px;
        }
        .source-item a { color: #2563eb; font-weight: 600; text-decoration: none; }
        .source-item a:hover { text-decoration: underline; }
        .manual-form textarea {
          width: 100%; box-sizing: border-box; border: 1px solid #cbd5e1; border-radius: 8px;
          padding: 8px 10px; font-family: inherit; font-size: 13px; margin-bottom: 10px;
        }
        .primary-btn {
          background: #2563eb; color: #fff; border: none; border-radius: 8px;
          padding: 9px 14px; font-weight: 600; cursor: pointer; width: 100%;
        }
        .primary-btn:hover { background: #1d4ed8; }
        .warning-box {
          background: #fffbeb; border: 1px solid #fde68a; color: #92400e;
          border-radius: 8px; padding: 8px 10px; margin-bottom: 10px; font-size: 12.5px;
        }
        .error-box {
          background: #fef2f2; border: 1px solid #fecaca; color: #991b1b;
          border-radius: 8px; padding: 10px 12px; font-size: 13px;
        }
      </style>
      <div class="backdrop" id="backdrop">
        <div class="drawer" role="dialog" aria-label="AI Answer Auditor Report">
          <div class="header">
            <div>
              <div class="title">🔍 AI Answer Auditor</div>
              <div class="subtitle" id="drawer-subtitle">Live verification report</div>
            </div>
            <button class="close-btn" id="close-drawer">Close ✕</button>
          </div>
          <div class="body" id="drawer-body"></div>
        </div>
      </div>
    `;
    document.documentElement.appendChild(host);

    const backdrop = shadow.getElementById("backdrop");
    shadow.getElementById("close-drawer").addEventListener("click", () => {
      backdrop.classList.remove("open");
    });
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.classList.remove("open");
    });
    return host;
  }

  function openDrawerWithResult({ chatbot, question, answer, result, activeTab = "fix" }) {
    activeDrawerData = { chatbot, question, answer, result };
    const host = ensureDrawerHost();
    const shadow = host.shadowRoot;
    shadow.getElementById("backdrop").classList.add("open");
    shadow.getElementById("drawer-subtitle").textContent = `Platform: ${chatbot || "Chatbot"}`;

    const report = result.report;
    const meta = verdictMeta(report.verdict);
    const warningsHtml = (result.warnings || [])
      .map((w) => `<div class="warning-box">⚠️ ${escapeHtml(w)}</div>`)
      .join("");

    const body = shadow.getElementById("drawer-body");
    body.innerHTML = `
      ${warningsHtml}
      <div class="banner" style="background:${meta.bg}; border-left-color:${meta.border}; color:${meta.color};">
        <div class="banner-top">
          <div class="verdict-text">${meta.icon} ${escapeHtml(report.verdict)}</div>
          <div>
            <span class="pill">Score: ${Number(report.accuracy_score) || 0}/100</span>
            <span class="pill">${escapeHtml(report.error_category)}</span>
          </div>
        </div>
      </div>

      <div class="tabs">
        <button class="tab-btn ${activeTab === "fix" ? "active" : ""}" data-tab="fix">Fix & Prompt</button>
        <button class="tab-btn ${activeTab === "why" ? "active" : ""}" data-tab="why">Why & Claims</button>
        <button class="tab-btn ${activeTab === "sources" ? "active" : ""}" data-tab="sources">Sources (${(result.web_evidence || []).length})</button>
      </div>
      <div id="tab-content"></div>
    `;

    function renderTab(tabName) {
      shadow.querySelectorAll(".tab-btn").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.tab === tabName);
      });
      const container = shadow.getElementById("tab-content");

      if (tabName === "fix") {
        container.innerHTML = `
          <div class="section-label">Verified Fixed Answer</div>
          <div class="card fixed">${escapeHtml(report.fixed_answer)}</div>
          <div class="copy-row"><button class="mini-btn" id="copy-fix">Copy Fixed Answer</button></div>

          <div class="section-label">Better Prompt to Ask Next Time</div>
          <div class="card">${escapeHtml(report.improved_prompt)}</div>
          <div class="copy-row"><button class="mini-btn" id="copy-prompt">Copy Better Prompt</button></div>

          <div class="section-label">Original Question Detected</div>
          <div class="card">${escapeHtml(question || "(No preceding question detected)")}</div>
        `;
        shadow.getElementById("copy-fix").addEventListener("click", (e) => {
          navigator.clipboard.writeText(report.fixed_answer || "");
          e.target.textContent = "Copied ✓";
        });
        shadow.getElementById("copy-prompt").addEventListener("click", (e) => {
          navigator.clipboard.writeText(report.improved_prompt || "");
          e.target.textContent = "Copied ✓";
        });
      } else if (tabName === "why") {
        const claimsHtml = (report.claim_breakdown || [])
          .map((c) => {
            const badge =
              c.status === "Supported"
                ? "🟢 Supported"
                : c.status === "Contradicted"
                  ? "🔴 Contradicted"
                  : "🟡 Unverified";
            return `
              <div class="claim-item">
                <div class="claim-status">${badge}</div>
                <div><strong>${escapeHtml(c.claim)}</strong></div>
                <div style="color:#475569; margin-top:4px;">${escapeHtml(c.correction)}</div>
              </div>
            `;
          })
          .join("");

        const sandboxHtml = (result.sandbox_checks || [])
          .map(
            (s) => `
            <div class="claim-item">
              <div class="claim-status">${s.passed ? "✅" : "❌"} ${escapeHtml(s.check_type.toUpperCase())} Check</div>
              <div class="card" style="margin-bottom:6px;">${escapeHtml(s.expression_or_code)}</div>
              <div style="color:#475569;">${escapeHtml(s.detail)}</div>
            </div>
          `
          )
          .join("");

        container.innerHTML = `
          <div class="section-label">Why This Happened</div>
          <div class="card">${escapeHtml(report.why_it_happened)}</div>

          <div class="section-label">Claim-by-Claim Breakdown</div>
          ${claimsHtml || '<div class="card">No atomic claims listed.</div>'}

          ${sandboxHtml ? `<div class="section-label">Deterministic Math & Python Sandbox</div>${sandboxHtml}` : ""}
        `;
      } else {
        const evidenceHtml = (result.web_evidence || [])
          .map((item, idx) => {
            const url = safeHttpUrl(item.url);
            const titleLink = url
              ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${idx + 1}. ${escapeHtml(item.title)}</a>`
              : `${idx + 1}. ${escapeHtml(item.title)}`;
            return `
              <div class="source-item">
                <div>${titleLink}</div>
                <div style="font-size:11.5px; color:#64748b; margin:3px 0;">${escapeHtml(item.url)}</div>
                <div>${escapeHtml(item.snippet)}</div>
              </div>
            `;
          })
          .join("");

        container.innerHTML = `
          <div class="section-label">Live DuckDuckGo Grounding Evidence</div>
          ${evidenceHtml || '<div class="card">No live web results were retrieved for this check.</div>'}
        `;
      }
    }

    shadow.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => renderTab(btn.dataset.tab));
    });
    renderTab(activeTab);
  }

  function openManualAuditModal(prefillQuestion, prefillAnswer, chatbotName) {
    const host = ensureDrawerHost();
    const shadow = host.shadowRoot;
    shadow.getElementById("backdrop").classList.add("open");
    shadow.getElementById("drawer-subtitle").textContent = "Audit selected or custom answer";

    const body = shadow.getElementById("drawer-body");
    body.innerHTML = `
      <div class="manual-form">
        <div class="section-label">Question Asked</div>
        <textarea id="manual-q" rows="3" placeholder="Enter the question you asked the chatbot...">${escapeHtml(prefillQuestion)}</textarea>
        <div class="section-label">Chatbot Answer</div>
        <textarea id="manual-a" rows="6" placeholder="Paste or edit the answer to audit...">${escapeHtml(prefillAnswer)}</textarea>
        <button class="primary-btn" id="manual-submit">🔍 Audit & Verify Answer</button>
        <div id="manual-status" style="margin-top:12px;"></div>
      </div>
    `;

    shadow.getElementById("manual-submit").addEventListener("click", () => {
      const q = shadow.getElementById("manual-q").value.trim();
      const a = shadow.getElementById("manual-a").value.trim();
      const statusBox = shadow.getElementById("manual-status");
      if (!q || !a) {
        statusBox.innerHTML = '<div class="error-box">Please provide both the question and answer.</div>';
        return;
      }
      statusBox.innerHTML = '<div class="card">⏳ Running 4-stage live verification...</div>';
      chrome.runtime.sendMessage(
        {
          type: "AUDIT_ANSWER",
          payload: {
            question: q,
            answer: a,
            chatbot: chatbotName || window.location.hostname,
            pageUrl: window.location.href,
          },
        },
        (resp) => {
          if (chrome.runtime.lastError || !resp || !resp.ok) {
            const msg = chrome.runtime.lastError?.message || resp?.error || "Audit failed.";
            statusBox.innerHTML = `<div class="error-box">${escapeHtml(msg)}</div>`;
            return;
          }
          auditCache.set(hashPair(q, a), resp.data);
          openDrawerWithResult({
            chatbot: chatbotName || window.location.hostname,
            question: q,
            answer: a,
            result: resp.data,
          });
        }
      );
    });
  }

  function renderPillState(pillHost, state) {
    const shadow = pillHost.shadowRoot;
    const btn = shadow.getElementById("pill-btn");
    const sub = shadow.getElementById("pill-sub");

    if (state.status === "idle") {
      btn.textContent = "🔍 Audit Answer";
      btn.style.cssText =
        "background:#f8fafc; color:#0f172a; border:1px solid #cbd5e1; border-radius:999px; padding:4px 11px; font-size:12px; font-weight:600; cursor:pointer;";
      sub.textContent = "";
    } else if (state.status === "loading") {
      btn.textContent = "⏳ Auditing answer...";
      btn.style.cssText =
        "background:#eff6ff; color:#1d4ed8; border:1px solid #bfdbfe; border-radius:999px; padding:4px 11px; font-size:12px; font-weight:600; cursor:wait;";
      sub.textContent = "Checking live web & sandbox";
    } else if (state.status === "error") {
      btn.textContent = "⚠️ Audit failed (Retry)";
      btn.style.cssText =
        "background:#fef2f2; color:#991b1b; border:1px solid #fecaca; border-radius:999px; padding:4px 11px; font-size:12px; font-weight:600; cursor:pointer;";
      sub.textContent = state.error || "Check backend/API key";
    } else if (state.status === "done") {
      const report = state.result.report;
      const meta = verdictMeta(report.verdict);
      btn.textContent = `${meta.icon} ${meta.label} · ${report.accuracy_score}/100 (View Fix)`;
      btn.style.cssText = `background:${meta.bg}; color:${meta.color}; border:1px solid ${meta.border}; border-radius:999px; padding:4px 11px; font-size:12px; font-weight:700; cursor:pointer;`;
      sub.textContent =
        report.error_category && report.error_category !== "None"
          ? `Issue: ${report.error_category}`
          : "Verified with live sources";
    }
  }

  function ensureInlinePill(pair) {
    const parent = pair.element;
    let pillHost = parent.querySelector(":scope > .ai-auditor-inline-host");
    if (!pillHost) {
      pillHost = document.createElement("div");
      pillHost.className = "ai-auditor-inline-host";
      pillHost.style.cssText = "all: initial; display: block; margin-top: 8px; margin-bottom: 4px;";
      const shadow = pillHost.attachShadow({ mode: "open" });
      shadow.innerHTML = `
        <style>
          .bar { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
          .sub { font-size: 11.5px; color: #64748b; }
        </style>
        <div class="bar">
          <button id="pill-btn" type="button"></button>
          <span class="sub" id="pill-sub"></span>
        </div>
      `;
      parent.appendChild(pillHost);

      shadow.getElementById("pill-btn").addEventListener("click", () => {
        const currentKey = pillHost.dataset.pairKey;
        const latestQuestion = pillHost.dataset.question || "";
        const latestAnswer = pillHost.dataset.answer || "";
        const chatbot = pillHost.dataset.chatbot || "Chatbot";

        if (currentKey && auditCache.has(currentKey)) {
          openDrawerWithResult({
            chatbot,
            question: latestQuestion,
            answer: latestAnswer,
            result: auditCache.get(currentKey),
          });
          return;
        }
        if (!latestQuestion) {
          openManualAuditModal("", latestAnswer, chatbot);
          return;
        }
        triggerAuditForPair(
          { element: parent, question: latestQuestion, answer: latestAnswer, chatbot },
          pillHost
        );
      });
    }

    const pairKey = hashPair(pair.question, pair.answer);
    pillHost.dataset.pairKey = pairKey;
    pillHost.dataset.question = pair.question;
    pillHost.dataset.answer = pair.answer;
    pillHost.dataset.chatbot = pair.chatbot;

    if (auditCache.has(pairKey)) {
      renderPillState(pillHost, { status: "done", result: auditCache.get(pairKey) });
    } else if (inFlightKeys.has(pairKey)) {
      renderPillState(pillHost, { status: "loading" });
    } else if (pillHost.dataset.state !== "error") {
      renderPillState(pillHost, { status: "idle" });
    }

    return pillHost;
  }

  function triggerAuditForPair(pair, pillHost) {
    const pairKey = hashPair(pair.question, pair.answer);
    if (auditCache.has(pairKey)) {
      renderPillState(pillHost, { status: "done", result: auditCache.get(pairKey) });
      return;
    }
    if (inFlightKeys.has(pairKey) || !pair.question || !pair.answer) {
      return;
    }

    inFlightKeys.add(pairKey);
    pillHost.dataset.state = "loading";
    renderPillState(pillHost, { status: "loading" });

    chrome.runtime.sendMessage(
      {
        type: "AUDIT_ANSWER",
        payload: {
          question: pair.question,
          answer: pair.answer,
          chatbot: pair.chatbot,
          pageUrl: window.location.href,
        },
      },
      (resp) => {
        inFlightKeys.delete(pairKey);
        if (chrome.runtime.lastError || !resp || !resp.ok) {
          const msg = chrome.runtime.lastError?.message || resp?.error || "Connection failed";
          pillHost.dataset.state = "error";
          renderPillState(pillHost, { status: "error", error: msg });
          return;
        }
        pillHost.dataset.state = "done";
        auditCache.set(pairKey, resp.data);
        renderPillState(pillHost, { status: "done", result: resp.data });
      }
    );
  }

  function scanConversation() {
    const host = window.location.hostname.toLowerCase();
    const customEnabled = Boolean(settings.enabledHosts && settings.enabledHosts[host]);
    const adapter = detectAdapter(customEnabled);
    if (!adapter) return;

    const pairs = collectPairs(adapter);
    if (!pairs.length) return;

    const streamingNow = isStreaming(adapter);

    pairs.forEach((pair) => {
      const key = hashPair(pair.question, pair.answer);
      const pillHost = ensureInlinePill(pair);
      if (!initialScanDone) {
        seenHistoricalKeys.add(key);
      } else if (
        settings.autoAudit &&
        !streamingNow &&
        pair.question &&
        !seenHistoricalKeys.has(key) &&
        !auditCache.has(key) &&
        !inFlightKeys.has(key)
      ) {
        seenHistoricalKeys.add(key);
        triggerAuditForPair(pair, pillHost);
      }
    });

    if (!initialScanDone) {
      initialScanDone = true;
    }
  }

  function scheduleScan(delayMs = 1200) {
    if (scanTimer) clearTimeout(scanTimer);
    scanTimer = setTimeout(scanConversation, delayMs);
  }

  chrome.storage.local.get(
    { autoAudit: true, enabledHosts: {} },
    (stored) => {
      settings = stored;
      scanConversation();

      const observer = new MutationObserver(() => {
        scheduleScan(1400);
      });
      if (document.body) {
        observer.observe(document.body, { childList: true, subtree: true, characterData: true });
      }
    }
  );

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || typeof message !== "object") return false;

    if (message.type === "SETTINGS_UPDATED") {
      settings = message.settings || settings;
      scheduleScan(200);
      sendResponse({ ok: true });
      return true;
    }

    if (message.type === "AUDIT_SELECTION") {
      const host = window.location.hostname.toLowerCase();
      const adapter = detectAdapter(true);
      const pairs = adapter ? collectPairs(adapter) : [];
      const latest = pairs[pairs.length - 1];
      openManualAuditModal(
        latest ? latest.question : "",
        message.selectedText || (latest ? latest.answer : ""),
        adapter ? adapter.name : host
      );
      sendResponse({ ok: true });
      return true;
    }

    if (message.type === "GET_LATEST_PAIR") {
      const adapter = detectAdapter(true);
      const pairs = adapter ? collectPairs(adapter) : [];
      const latest = pairs[pairs.length - 1];
      sendResponse({
        ok: true,
        chatbot: adapter ? adapter.name : window.location.hostname,
        question: latest ? latest.question : "",
        answer: latest ? latest.answer : "",
      });
      return true;
    }

    if (message.type === "SHOW_RESULT_DRAWER" && message.result) {
      openDrawerWithResult({
        chatbot: message.chatbot || window.location.hostname,
        question: message.question || "",
        answer: message.answer || "",
        result: message.result,
      });
      sendResponse({ ok: true });
      return true;
    }

    return false;
  });
})();
