# 🔍 AI Answer Auditor

**Real-time fact-checker and error-diagnosis tool for ChatGPT and every AI chatbot.**

AI chatbots often sound confident even when they hallucinate facts, use outdated training data, or miscalculate math and code. **AI Answer Auditor** checks chatbot answers directly against **live web evidence** and a **safe math/Python sandbox**, tells you **whether the answer is right or wrong**, explains **why the AI made the mistake**, and gives you a **verified fix + a better prompt**.

---

## ✨ What It Does

- **Works Directly Inside Your Chatbot (Browser Extension):**
  Adds a live **Verdict Pill** (`✅ Correct`, `⚠️ Partially Incorrect`, `❌ Incorrect`) right below replies in **ChatGPT, Claude, Google Gemini, Perplexity, Microsoft Copilot, DeepSeek, Grok, Mistral Le Chat, Poe, Qwen, HuggingChat, Meta AI**, and custom/local chat apps. Click the pill to inspect the fix without leaving your chat.
- **Standalone Web Dashboard (Streamlit):**
  Paste any question and AI answer side-by-side (or try built-in sample test cases) for a full diagnostic report.
- **4-Stage Verification Pipeline:**
  1. **Atomic Claim Extraction** — Breaks the answer into individual testable claims using `gemini-2.5-flash`.
  2. **Live Web Grounding & Safe Sandbox** — Searches DuckDuckGo (no extra search API key required) for live evidence and runs deterministic `ast` math checks + isolated `python -I` snippet checks.
  3. **Cross-Model Independent Judge** — Evaluates every claim against live evidence and sandbox outputs with strict Pydantic JSON schemas.
  4. **Diagnosis & Automated Fix** — Outputs a **0–100 Accuracy Score**, **Error Category**, beginner-friendly **Why It Happened** explanation, **Verified Fixed Answer**, and a copyable **Better Prompt**.

---

## 🏗️ Architecture

```text
┌──────────────────────────────────────────────────────────┐
│  1. Browser Extension (Chrome / Edge Manifest V3)        │
│     • Detects Q&A pairs on ChatGPT, Claude, Gemini, etc. │
│     • Or right-click any text -> "Audit Selected Answer" │
└───────────────────────────┬──────────────────────────────┘
                            │ POST /api/audit
                            ▼
┌──────────────────────────────────────────────────────────┐
│  2. Local Verification API (api.py — FastAPI :8765)      │
│     & Standalone Dashboard (app.py — Streamlit :8501)    │
└───────────────────────────┬──────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│  3. 4-Stage Core Engine (verifier.py & schemas.py)       │
│     Stage 1: Atomic Claim Extraction (gemini-2.5-flash)  │
│     Stage 2: DuckDuckGo Live Search + Math/Python Sandbox│
│     Stage 3: Cross-Model Judge (Pydantic AuditReport)    │
│     Stage 4: Root-Cause Explanation + Fix + Prompt       │
└──────────────────────────────────────────────────────────┘
```

---

## 🚀 Quick Start (Beginner-Friendly)

### Prerequisites
- **Python 3.10+**
- *(Optional)* A free **Google Gemini API key** from [Google AI Studio](https://aistudio.google.com/apikey) — the app also includes a **Free Local Mode** (live web grounding + deterministic math/Python sandbox) that works immediately with **no API key**.

### Option A: Windows One-Click Setup & Launch
1. Double-click **`start_auditor.bat`** (or run `.\start_auditor.bat` in PowerShell).
   - It automatically creates `.venv`, installs dependencies, creates `.env` from `.env.example`, starts the Extension API (`http://127.0.0.1:8765`), and opens the Streamlit Dashboard (`http://localhost:8501`).
2. Add your `GEMINI_API_KEY` inside `.env` (or paste it into the dashboard sidebar / extension popup).

### Option B: Manual Setup (Windows / macOS / Linux)
```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

# 2. Install packages
pip install -r requirements.txt

# 3. Configure your API key
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=your_actual_key
```

Start the **Extension Verification API**:
```bash
uvicorn api:app --host 127.0.0.1 --port 8765
```

*(Optional)* Start the **Streamlit Web Dashboard**:
```bash
streamlit run app.py
```

---

## 🧩 Installing the Browser Extension (Chrome / Edge / Brave)

1. Open `chrome://extensions` (or `edge://extensions`).
2. Turn on **Developer mode** (top-right).
3. Click **Load unpacked** and select the **`extension`** folder in this repository.
4. Click the **AI Answer Auditor** icon in your toolbar:
   - Make sure the status shows **Online**.
   - Paste your `GEMINI_API_KEY` (if not already in `.env`) and click **Save Settings**.
5. Open **ChatGPT, Claude, Gemini, Perplexity**, or any chatbot—answers are checked directly on the page!
   - *Using another chatbot site?* Click **Enable Detector on This Site** in the popup, or highlight any answer and right-click → **Audit Selected Answer with AI Answer Auditor**.

---

## 📁 Project Structure

```text
├── api.py                 # FastAPI server for the browser extension (/health, /api/audit)
├── app.py                 # Standalone Streamlit multi-column dashboard
├── verifier.py            # 4-stage verification pipeline, DuckDuckGo search, & math/Python sandbox
├── schemas.py             # Pydantic v2 models for structured Gemini outputs
├── start_auditor.bat      # One-click Windows setup & launcher
├── requirements.txt       # Python dependencies
├── .env.example           # Template for GEMINI_API_KEY
├── extension/             # Chrome / Edge Manifest V3 extension
│   ├── manifest.json
│   ├── background.js
│   ├── adapters.js        # Multi-chatbot Q&A extractors + universal fallback
│   ├── content.js         # Inline verdict pills & Shadow DOM inspection drawer
│   ├── popup.html
│   ├── popup.js
│   └── icons/
└── tests/
    └── test_auditor.py    # Unit & integration tests
```

---

## 🧪 Running Tests

```bash
python -m unittest discover -s tests -v
```
