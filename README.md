<p align="center">
  <img src="assets/banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

# Aquarius Codex Pro | Hybrid AI PDF Book Translator

**Aquarius Codex Pro** is a local, privacy-first AI desktop application for translating full-length PDF books and documents into clean **HTML**, **PDF (with interactive bookmarks/TOC)**, and **EPUB 3** formats.

Designed for long, complex documents, it breaks books into manageable chunks, preserves visual structure, and uses an interactive glossary system to keep terminology consistent across hundreds of pages.

---

## 🖥️ Interface Preview

![Aquarius Codex Pro GUI](assets/Aquarius_GUI3.png)

---

## ✨ Key Features

### 🤖 AI & Translation Workflow
* **Hybrid AI Architecture:** Translate 100% locally via OpenAI-compatible APIs (e.g., **LM Studio**) for complete privacy, or leverage cloud AI engines (such as **Gemini Pro**) for maximum speed and quality.
* **Smart Chunking & Pause/Resume:** Automatically splits large PDFs into smaller chunks. You can safely pause a translation or recover from unexpected interruptions (like a power outage) and resume right where you left off—completed chunks are automatically skipped.
* **Translate from Page 1 Toggle:** Dedicated option for articles, scripts, and text documents without a cover page.

### 📚 Smart Glossary & Anti-Hallucination System
* **Automatic Term Detection:** Scans your document before translation to identify key names, concepts, and recurring terminology.
* **Live Editing:** Review and edit glossary entries directly in the GUI before and during the process to eliminate AI hallucinations and enforce consistent naming.
* **Automated Glossary Appendix:** Optionally generates a complete glossary appendix at the end of the translated book, with selectable layouts (**separate rows** or **combined row**).

### 📖 Document Structure & Visual Fidelity
* **Multi-Format Export:** Outputs ready-to-read **HTML**, **PDF**, and **EPUB 3** files.
* **Interactive TOC & Bookmarks:** Extracts, refines, and preserves Table of Contents (TOC) and annex hierarchies with clickable bookmarks.
* **High-Resolution Graphics:** Renders book covers at **300 DPI**, extracts embedded images and vector schematics, and preserves scene-break ratios.
* **Permissive PDF Engine:** Built on `pypdf`, `pypdfium2`, and `Pillow` (free of AGPLv3 dependencies).

### 🛠️ User-Friendly Interface
* **Collapsible Notes & Tips Panel:** Built-in first-run tips and workflow guidance right inside the app.
* **Quick Reset:** Clean `File -> New translation` workflow to start fresh projects effortlessly.
* **Built-in Diagnostics:** Easy error log reporting for fast troubleshooting.

---

## 🚀 Quick Start (Windows)

1. **Download or clone** this repository to your machine.
2. Run **`install.bat`** — it automatically creates a Python virtual environment (`venv`) and installs all required dependencies.
3. Launch the application, load your PDF, configure your local or cloud AI endpoint, and start translating.

---

## 🗺️ Roadmap (Upcoming in v1.4.0+)

* Seamless **Multi-Engine Mode** combining local LLMs and cloud Gemini Pro in a single workflow.
* Dedicated **EPUB** configuration tab.
* Standalone Windows **`.exe`** installer (no Python setup required).

---

## 🎬 Presentation & Socials

* **Video Demo:** [Watch on TikTok](https://vm.tiktok.com/ZN8uUPYL8/)
* **Creator Profile:** [@jogin87 on TikTok](https://www.tiktok.com/@jogin87)

---

## ☕ Support the Project

If Aquarius Codex Pro saves you hours of manual translation and formatting, consider supporting its development:

* **Ko-fi:** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

---

## 📄 License & Contact

Copyright © 2026 Michał Chałupczak (@jogin87).  
This project is distributed under a **Non-Commercial Source-Available License**. See the `LICENSE` file for full terms and commercial restrictions.

* **Commercial inquiries & support:** contact@aquariuscodex.com
* **Bug reports & error logs:** dev.jogin87@gmail.com
