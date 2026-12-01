<p align="center">
  <img src="assets/banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

<p align="center">
  <b>🇬🇧 English</b> &nbsp;|&nbsp;
  <a href="assets/PL_README.md">🇵🇱 Polski</a> &nbsp;|&nbsp;
  <a href="assets/RU_README.md">🇷🇺 Русский</a> &nbsp;|&nbsp;
  <a href="assets/ZH_README.md">🇨🇳 中文</a>
</p>

# Aquarius Codex Pro v1.6.5 | Hybrid AI Book Translator

**Aquarius Codex Pro** is a privacy-first AI desktop application for translating, proofreading, and maintaining full-length **PDF** and **EPUB** books into clean **HTML**, **PDF (with interactive bookmarks/TOC)**, and **EPUB 3** formats.

Built for long, complex books (even 2,000+ pages), it splits documents into resilient chunks, preserves layout and formulas via **Docling**, runs parallel bilingual AI proofreading, and includes a zero-token **Quick Rebuild** & **Instant Cover Swap** toolkit for maintaining your digital library.

---

## 🖥️ Interface Preview

![Aquarius Codex Pro GUI](assets/Aquarius_GUI3.png)

---

## ✨ Key Features

### 🤖 Multi-Engine AI & Parallel Pipeline
- **3 Operating Modes (HUD Hexagonal Engine Cards):**
  - **🏠 Local Only:** 100% offline via OpenAI-compatible APIs (e.g., **LM Studio**) for complete privacy.
  - **⚡ Hybrid Mode:** Combine fast drafts (**Google Translate** or local LLM) with parallel cloud/local **#4 AI Proofreading ("Language Teacher")** and automatic failover.
  - **☁️ Cloud Only (3-Engine Cascade):** Chain up to 3 cloud engines with automatic failover on rate limits (`HTTP 429/503`) and smart health/cooldown supervision.
- **AI Creativity & Reasoning Controls:** Dedicated **AI Creativity (temperature)** slider and **⚡ Disable Reasoning / Thinking** toggle for fast, timeout-free runs on Gemma 4, Qwen 3, and GLM Flash.
- **Low-Spec PC Support (`Docling → Google Translate`):** Translate full books without a dedicated GPU or paid API limits while keeping clean paragraphs, headings, and clickable PDF bookmarks.
- **Native PDF & EPUB Input + Pause/Resume:** Safely pause or recover from power outages—completed chunks and proofread states are cached in `progress.json`.

### 🎓 Standalone Proofreading & 🔧 Zero-Token Maintenance (`--rebuild`)
- **🎓 Dedicated Proofread Tab (`PR_`):** Proofread already translated PDF or EPUB files without re-translating, with independent **Local / Hybrid / Cloud** mode selection and parallel multi-engine workers.
- **🔧 Quick Rebuild (`--rebuild` · 0 AI Tokens):** Restore finished HTML chunks from `backup/` (auto-detected or manually picked via **📦 Folder**) to rebuild clean PDF/EPUB in minutes with 6 toggleable repair filters:
  - **🧹 Deduplicate:** Removes repeated adjacent paragraphs and visually duplicate images (`dHash`).
  - **📑 Fix TOC:** Validates PDF bookmarks via PDFium and rebuilds clean TOC from `H1/H2` headings if source bookmarks are broken.
  - **✨ Clean `$...$`:** Strips spurious LaTeX artifacts around quotes in non-scientific books.
  - **🖼️ Clean Images:** Hides debug image filenames in final exports.
  - **✂️ Headers & Old TOC:** Strips repeating running headers and duplicated printed tables of contents.
  - **🧠 AI Translate TOC (optional):** Translates only the original bookmark titles (~3 sec) without touching book text.
- **🖼️ Full-Bleed A4 Custom Cover & ⚡ Instant Cover Swap:** Replace or prepend a custom cover (`PNG/JPG/WEBP`) at full A4 size—or click **⚡** to swap page 1 of a finished PDF (and matching EPUB) in **2 seconds with 0 AI**.

### 🧪 Scientific Mode & 📚 3-Column Smart Glossary
- **🧪 Scientific / Technical Mode:** Enables Docling formula enrichment, protects LaTeX and chemistry notation, auto-sets temperature to `0.05`, and renders crisp native **vector SVG (`ziamath`) / MathML** equations.
- **📖 3-Column Glossary (`Original | Translation | Human Edit → AI Teacher`):** Auto-detects key terms before translation, updates every 25 pages, generates a formatted **Glossary Appendix**, and lets you apply human edits directly to existing HTML chunks (`🔧 Apply to HTML`) for targeted re-proofreading.

### 📖 Document Structure, Protection & UX
- **Multi-Format Export:** Outputs ready-to-read **HTML**, **PDF (300 DPI covers, clickable bookmarks, optional TOC numbering)**, and **EPUB 3**.
- **Non-Commercial Attribution:** Localized colophon, subtle 4% logo watermark, Zero-Width fingerprint (EPUB/HTML), and per-page `/ACX_ID` PDF metadata signature.
- **Futuristic HUD Interface (4 Languages):** English, Polish, Russian, and Chinese; live status LEDs, one-click model fetcher (`🔄`) and chat tester (`⚡`), per-provider API key memory, collapsible logs, and optional email notifications.

---

## 🔑 Cloud API Setup & Registration Guide

| Provider | Free Tier | Where to Get API Key | Base URL (Pre-filled in Presets) |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ Yes | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ Yes | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Z.ai (GLM Flash)** | ✅ Yes | [Z.ai Console](https://z.ai/) | `https://api.z.ai/api/paas/v4` |
| **NVIDIA NIM** | ✅ Yes | [NVIDIA Build](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` |
| **Cohere** | ✅ Yes | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Mistral AI** | ✅ Yes | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **OpenRouter** | ✅ Yes (`:free`) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **Google Translate** | ✅ Free (No key) | *No registration required* | `https://translate.googleapis.com/translate_a/single` |

### Quick Engine Configuration
1. Get a free API key from any provider above and open **Aquarius Codex Pro → ⚙️ AI Engine**.
2. Choose **🏠 Local Only**, **⚡ Hybrid**, or **☁️ Cloud Only** and click **⚙** on any hexagonal engine card.
3. Pick a **Preset**, paste your API key (saved automatically per provider), and click **⚡** to test the model (`HTTP 200`).

---

## 🚀 Quick Start (Windows)

1. **Download or clone** this repository.
2. Run **`install.bat`** to automatically create the Python virtual environment (`venv`) and install all dependencies.
3. Launch the app, drag & drop your PDF or EPUB, choose your engines, and click **▶ START TRANSLATION**.

---

## 🗺️ Roadmap

- Standalone Windows **`.exe`** installer (no Python setup required).
- Enhanced OCR & VLM (Vision-Language Model) support for scanned PDFs and image-embedded text.
- Additional typography presets and custom CSS themes.

---

## 🎬 Presentation, Support & License

- **Website:** [https://www.aquariuscodex.com](https://www.aquariuscodex.com)
- **Video Demo & Profile:** [Watch on TikTok](https://vm.tiktok.com/ZN8uUPYL8/) · [@jogin87](https://www.tiktok.com/@jogin87)
- **Support on Ko-fi:** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

Copyright © 2026 Michał Chałupczak (@jogin87).  
Distributed under a **Non-Commercial Source-Available License** (see [LICENSE](LICENSE)).  
- **Commercial inquiries & support:** contact@aquariuscodex.com  
- **Bug reports & error logs:** dev.jogin87@gmail.com