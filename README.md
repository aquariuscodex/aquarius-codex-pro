<p align="center">
  <img src="assets/banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

# Aquarius Codex Pro | Hybrid AI Book Translator

**Aquarius Codex Pro** is a privacy-first AI desktop application for translating full-length **PDF** and **EPUB** books into clean **HTML**, **PDF (with interactive bookmarks/TOC)**, and **EPUB 3** formats.

Designed for long, complex documents, it breaks books into manageable chunks, preserves visual structure via **Docling**, and uses an interactive glossary system to keep terminology consistent across hundreds of pages.

---

## 🖥️ Interface Preview

![Aquarius Codex Pro GUI](assets/Aquarius_GUI3.png)

---

## ✨ Key Features

### 🤖 Multi-Engine AI & Translation Workflow
- **3 Operating Modes:**
  - **🏠 Local Only:** Translate 100% offline via OpenAI-compatible APIs (e.g., **LM Studio**) for complete privacy.
  - **⚡ Hybrid Mode:** Combine your local LLM with up to two external cloud engines (for glossary extraction, TOC parsing, Plan B fallback, or dedicated translation) plus an optional **3rd Google Translate engine**.
  - **☁️ Cloud Only (3-Engine Cascade):** Chain up to 3 cloud engines with automatic failover on rate limits (`HTTP 429/503`).
- **Low-Spec PC Support (`Docling → Google Translate`):** Users without a dedicated GPU or paid API limits can use **Google Translate (Free / No API key)** paired with Docling to retain clean paragraphs, headings, and clickable PDF bookmarks.
- **Native PDF & EPUB Input:** Translates both PDF documents (Docling + Plan B fallback) and EPUB books directly without heavy layout conversion.
- **Smart Chunking & Pause/Resume:** Automatically splits large books into smaller chunks. Safely pause or recover from power outages—completed chunks are cached in `progress.json` and automatically skipped.
- **Translate from Page 1 Toggle:** Dedicated option for articles, scripts, and text documents without a cover page.

### 📚 Smart Glossary & Anti-Hallucination System
- **Automatic Term Detection:** Scans the front matter and index before translation to identify proper nouns, character names, and key terminology.
- **Live Editing & Auto-Updates:** Review and edit glossary entries directly in the GUI before and during translation, with automatic updates every 25 pages.
- **Automated Glossary Appendix:** Generates a formatted glossary appendix at the end of the translated book.

### 📖 Document Structure & Visual Fidelity
- **Multi-Format Export:** Outputs ready-to-read **HTML**, **PDF**, and **EPUB 3** files.
- **Interactive TOC & Bookmarks:** Extracts, translates, and synchronizes Table of Contents (TOC) hierarchies with clickable PDF bookmarks.
- **High-Resolution Graphics:** Renders book covers at **300 DPI**, extracts embedded images and vector schematics, and preserves scene-break ratios.
- **Permissive PDF Engine:** Built on `pypdf`, `pypdfium2`, and `Pillow` (free of AGPLv3 dependencies).

### 🛠️ User-Friendly Interface
- **4 Interface Languages:** English, Polish, Chinese, and Russian.
- **Live Engine Status LEDs:** Instant connection checks for local and cloud endpoints.
- **Per-Provider API Key Memory:** Automatically remembers your API keys per provider when switching presets.
- **Collapsible Notes & Tips Panel & Built-in Diagnostics:** First-run tips, live timestamped logs with one-click copy, and optional email notifications with translated attachments.

---

## 🔑 Cloud API Setup & Registration Guide

> **Important:** Before your first translation in **Hybrid** or **Cloud Only** mode, register for free API keys with the providers below and enter them into each engine slot in the **AI Engine** tab. The app saves each key per provider, enabling automatic failover if one service hits rate limits.

| Provider | Free Tier Available | Where to Get API Key | Base URL (Pre-filled in Presets) |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ Yes | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ Yes | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Cohere** | ✅ Yes | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Mistral AI** | ✅ Yes | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **OpenRouter** | ✅ Yes (`:free` models) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **Google Translate** | ✅ Free (No key needed) | *No registration required* | `https://translate.googleapis.com/translate_a/single` |

### How to Configure Engines (Step-by-Step)
1. Click the link in the table above, sign in (Google/GitHub account works for most providers), and click **Create API Key**.
2. Copy the generated key.
3. Open **Aquarius Codex Pro**, go to the **⚙️ AI Engine** tab, and choose **⚡ Hybrid** or **☁️ Cloud Only**.
4. Select a provider from the **Preset** dropdown — the **Model** and **API URL** will fill in automatically.
5. Paste your API key into the **API key** field (it saves automatically for that provider).
6. Click **🔄 Check status** — a **green LED** confirms the engine is ready.

*Tip: In **Cloud Only** mode, setting **Pages / chunk** to **3 p.** helps avoid API timeouts and rate limits.*

---

## 🚀 Quick Start (Windows)

1. **Download or clone** this repository to your machine.
2. Run **`install.bat`** — it automatically creates a Python virtual environment (`venv`) and installs all required dependencies.
3. Launch the application, load your PDF or EPUB, configure your local or cloud AI engines, and click **START TRANSLATION**.

---

## 🗺️ Roadmap

- Standalone Windows **`.exe`** installer (no Python setup required).
- Enhanced OCR & VLM (Vision-Language Model) support for scanned PDFs and image-embedded text.
- Additional typography presets and custom CSS themes.

---

## 🎬 Presentation & Socials

- **Video Demo:** [Watch on TikTok](https://vm.tiktok.com/ZN8uUPYL8/)
- **Creator Profile:** [@jogin87 on TikTok](https://www.tiktok.com/@jogin87)

---

## ☕ Support the Project

If Aquarius Codex Pro saves you hours of manual translation and formatting, consider supporting its development:

- **Ko-fi:** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

---

## 📄 License & Contact

Copyright © 2026 Michał Chałupczak (@jogin87).  
This project is distributed under a **Non-Commercial Source-Available License**. See the `LICENSE` file for full terms and commercial restrictions.

- **Commercial inquiries & support:** contact@aquariuscodex.com
- **Bug reports & error logs:** dev.jogin87@gmail.com
