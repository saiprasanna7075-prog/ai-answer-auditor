/**
 * Platform adapters and universal heuristic extractor for AI chatbot web apps.
 * Extracts structured question-answer pairs while preserving fenced code blocks
 * so the Python sandbox verifier can execute code snippets accurately.
 */
window.AIAuditorAdapters = (() => {
  const KNOWN_ADAPTERS = [
    {
      name: "ChatGPT",
      hosts: ["chatgpt.com", "chat.openai.com"],
      userSelectors: ['[data-message-author-role="user"]'],
      assistantSelectors: ['[data-message-author-role="assistant"]'],
      streamingSelectors: [
        '[data-testid="stop-button"]',
        'button[aria-label*="Stop"]',
        ".result-streaming",
      ],
    },
    {
      name: "Claude",
      hosts: ["claude.ai"],
      userSelectors: ['[data-testid="user-message"]', ".font-user-message"],
      assistantSelectors: [
        ".font-claude-response",
        '[data-testid="assistant-message"]',
        "[data-is-streaming]",
      ],
      streamingSelectors: [
        '[data-is-streaming="true"]',
        'button[aria-label*="Stop"]',
      ],
    },
    {
      name: "Google Gemini",
      hosts: ["gemini.google.com"],
      userSelectors: ["user-query", ".query-text"],
      assistantSelectors: ["model-response", ".model-response-text"],
      streamingSelectors: [
        ".stop-button",
        'button[aria-label*="Stop"]',
        'mat-progress-bar[mode="indeterminate"]',
      ],
    },
    {
      name: "Perplexity",
      hosts: ["perplexity.ai", "www.perplexity.ai"],
      userSelectors: ["h1", '[class*="query-text"]', '[data-testid="user-query"]'],
      assistantSelectors: [".prose", '[data-testid="answer"]', '[class*="answer"]'],
      streamingSelectors: ['button[aria-label*="Stop"]'],
    },
    {
      name: "Microsoft Copilot",
      hosts: ["copilot.microsoft.com"],
      userSelectors: ['[data-content="user-message"]', '[data-testid="user-message"]'],
      assistantSelectors: ['[data-content="ai-message"]', '[data-testid="ai-message"]'],
      streamingSelectors: ['button[aria-label*="Stop"]'],
    },
    {
      name: "DeepSeek",
      hosts: ["chat.deepseek.com"],
      userSelectors: ['[class*="user-message"]', ".fbb737a4"],
      assistantSelectors: [".ds-markdown", '[class*="assistant-message"]'],
      streamingSelectors: ['[class*="stop"]'],
    },
    {
      name: "Grok",
      hosts: ["grok.com", "x.com"],
      pathPrefix: { "x.com": "/i/grok" },
      userSelectors: ['[data-testid="user-message"]', '[class*="user-bubble"]'],
      assistantSelectors: [
        '[data-testid="assistant-message"]',
        '[class*="response-content"]',
        ".message-bubble",
      ],
      streamingSelectors: ['button[aria-label*="Stop"]'],
    },
    {
      name: "Mistral Le Chat",
      hosts: ["chat.mistral.ai"],
      userSelectors: ['[data-message-author-role="user"]'],
      assistantSelectors: ['[data-message-author-role="assistant"]', ".prose"],
      streamingSelectors: ['button[aria-label*="Stop"]'],
    },
    {
      name: "Poe",
      hosts: ["poe.com"],
      userSelectors: ['[class*="Message_rightSideMessageBubble"]'],
      assistantSelectors: ['[class*="Message_botMessageBubble"]'],
      streamingSelectors: ['[class*="StopButton"]'],
    },
    {
      name: "Qwen",
      hosts: ["chat.qwen.ai"],
      userSelectors: ['[class*="user-message"]'],
      assistantSelectors: ['[class*="response-message"]', ".markdown-body"],
      streamingSelectors: ['[class*="stop"]'],
    },
    {
      name: "HuggingChat",
      hosts: ["huggingface.co"],
      pathPrefix: { "huggingface.co": "/chat" },
      userSelectors: ['[data-role="user"]', ".user-message"],
      assistantSelectors: ['[data-role="assistant"]', ".prose"],
      streamingSelectors: ['button[title*="Stop"]'],
    },
    {
      name: "Meta AI",
      hosts: ["meta.ai", "www.meta.ai"],
      userSelectors: ['[data-testid="user-message"]'],
      assistantSelectors: ['[data-testid="assistant-message"]', '[role="article"]'],
      streamingSelectors: ['button[aria-label*="Stop"]'],
    },
  ];

  function extractFormattedText(root) {
    if (!root) return "";
    const clone = root.cloneNode(true);

    clone.querySelectorAll(".ai-auditor-inline-host, button, svg").forEach((el) => {
      if (el.closest(".ai-auditor-inline-host") || el.tagName === "SVG") {
        el.remove();
      }
    });

    clone.querySelectorAll("pre").forEach((pre) => {
      const codeEl = pre.querySelector("code") || pre;
      const classList = `${codeEl.className || ""} ${pre.className || ""}`;
      const langMatch = classList.match(/language-([a-zA-Z0-9_+-]+)/i);
      const lang = langMatch ? langMatch[1].toLowerCase() : "";
      const codeText = (codeEl.innerText || codeEl.textContent || "").trim();
      if (codeText) {
        const fence = document.createTextNode(`\n\`\`\`${lang}\n${codeText}\n\`\`\`\n`);
        pre.replaceWith(fence);
      }
    });

    return (clone.innerText || clone.textContent || "")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function queryUnique(selectors) {
    const seen = new Set();
    const results = [];
    for (const selector of selectors) {
      let nodes;
      try {
        nodes = document.querySelectorAll(selector);
      } catch {
        continue;
      }
      nodes.forEach((node) => {
        if (!seen.has(node) && !node.closest(".ai-auditor-inline-host")) {
          seen.add(node);
          results.push(node);
        }
      });
    }
    return results.sort((a, b) => {
      if (a === b) return 0;
      const pos = a.compareDocumentPosition(b);
      return pos & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
  }

  function filterTopLevel(nodes) {
    return nodes.filter(
      (node) => !nodes.some((other) => other !== node && other.contains(node))
    );
  }

  function findPrecedingUserPrompt(assistantEl, userNodes) {
    let bestUser = null;
    for (const userNode of userNodes) {
      const pos = userNode.compareDocumentPosition(assistantEl);
      if (pos & Node.DOCUMENT_POSITION_FOLLOWING) {
        bestUser = userNode;
      }
    }
    if (bestUser) {
      return extractFormattedText(bestUser);
    }

    // Fallback: look at headings or first user input on single-turn UIs like Perplexity
    const h1 = document.querySelector("main h1, h1");
    if (h1 && !assistantEl.contains(h1)) {
      const headingText = extractFormattedText(h1);
      if (headingText && headingText.length > 3) {
        return headingText;
      }
    }
    return "";
  }

  function detectAdapter(customEnabled = false) {
    const hostname = window.location.hostname.toLowerCase();
    const pathname = window.location.pathname.toLowerCase();

    for (const adapter of KNOWN_ADAPTERS) {
      const hostMatch = adapter.hosts.some(
        (h) => hostname === h || hostname.endsWith(`.${h}`)
      );
      if (!hostMatch) continue;
      if (adapter.pathPrefix) {
        const requiredPrefix = adapter.pathPrefix[hostname];
        if (requiredPrefix && !pathname.startsWith(requiredPrefix)) {
          continue;
        }
      }
      return adapter;
    }

    // Universal fallback for local/custom chatbots (OpenWebUI, LibreChat, AnythingLLM, etc.)
    const looksLikeChatUI =
      customEnabled ||
      ((hostname === "localhost" || hostname === "127.0.0.1") &&
        Boolean(document.querySelector("textarea, [contenteditable='true']")) &&
        Boolean(document.querySelector(".markdown, .prose, [data-message-author-role]")));

    if (!looksLikeChatUI) {
      return null;
    }

    return {
      name: hostname || "Custom Chatbot",
      hosts: [hostname],
      userSelectors: [
        '[data-message-author-role="user"]',
        '[data-role="user"]',
        '[class*="user-message"]',
        '[class*="human"]',
      ],
      assistantSelectors: [
        '[data-message-author-role="assistant"]',
        '[data-role="assistant"]',
        '[class*="assistant-message"]',
        ".prose",
        ".markdown-body",
        ".markdown",
      ],
      streamingSelectors: ['button[aria-label*="Stop"]', '[data-is-streaming="true"]'],
    };
  }

  function isStreaming(adapter) {
    if (!adapter || !adapter.streamingSelectors) return false;
    return adapter.streamingSelectors.some((sel) => {
      try {
        const el = document.querySelector(sel);
        return Boolean(el && el.offsetParent !== null);
      } catch {
        return false;
      }
    });
  }

  function collectPairs(adapter) {
    if (!adapter) return [];
    const userNodes = filterTopLevel(queryUnique(adapter.userSelectors));
    const assistantNodes = filterTopLevel(queryUnique(adapter.assistantSelectors));

    const pairs = [];
    for (const assistantEl of assistantNodes) {
      const answer = extractFormattedText(assistantEl);
      if (!answer || answer.length < 15) continue;
      const question = findPrecedingUserPrompt(assistantEl, userNodes);
      pairs.push({
        element: assistantEl,
        question,
        answer,
        chatbot: adapter.name,
      });
    }
    return pairs;
  }

  return {
    detectAdapter,
    collectPairs,
    isStreaming,
    extractFormattedText,
  };
})();
