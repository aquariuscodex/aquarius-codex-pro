<p align="center">
  <img src="banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

<p align="center">
  <a href="EN_README.md">🇬🇧 English</a> &nbsp;|&nbsp;
  <a href="PL_README.md">🇵🇱 Polski</a> &nbsp;|&nbsp;
  <a href="RU_README.md">🇷🇺 Русский</a> &nbsp;|&nbsp;
  <b>🇨🇳 中文</b>
</p>

# Aquarius Codex Pro v1.8.0 | 混合 AI 电子书翻译器

**Aquarius Codex Pro** 是一款注重隐私的 AI 桌面应用程序，支持将整本 **PDF** 和 **EPUB** 书籍翻译、校对、质量审计并导出为排版整洁的 **HTML**、**PDF（带可点击书签目录）** 和 **EPUB 3** 格式，覆盖 **29 种目标语言（含 RTL 从右向左文字）**。

专为长篇复杂书籍（支持 2400+ 页）打造：自动分块并支持断点续传，借助 **Docling** 保留排版、插图与公式，支持并行双语 AI 校对，配套独立的 **备份诊断工具**（0–100 质量评分、PDF 成品审计与云端同步），并内置零 Token 消耗的 **快速重建 (`--rebuild`)** 与 **一键换封面** 工具。免费 Non-Commercial 密钥仅需联网激活一次，之后 **100% 离线可用**。

---

## 🖥️ 界面预览

### 主翻译界面 HUD (`v1.8.0`)
![Aquarius Codex Pro GUI](ZH_GUI.jpg)

### 备份诊断工具与质量分析器 (`v1.8.0`)
![Aquarius Codex Pro 备份诊断工具](BA_ZH_GUI.jpg)

---

## ✨ 核心功能

### 🤖 多引擎 AI、性能配置与并行流水线
- **3 种运行模式，均配备独立配置方案（`🌱 ECO` · `⚖️ STANDARD` · `💎 PREMIUM`）：**
  - **🏠 仅本地 (`LO_`)：** 通过 OpenAI 兼容 API（**LM Studio / Ollama**）100% 离线翻译，并支持可选的 **Google Translate 初稿 + 本地 LLM 校对** 模式，低配设备也能流畅运行。
  - **⚡ 混合模式 (`HY_`)：** 快速初稿（**Google Translate** 或本地 LLM，支持配置官方 **Google Cloud Translation** 作为 `HTTP 429` 限流备用）+ 并行云端/本地 **#4 AI 校对（润色校对 / 语言老师）** 与自动故障转移。
  - **☁️ 仅云端（`CL_` — 3 引擎级联）：** 最多串联 3 个云端引擎，遇限流 (`HTTP 429/503`) 自动切换，内置按密钥 RPM 限速与智能冷却调度。
- **🆕 一键「更新免费模型」：** 从 `aquariuscodex.com` 同步精选免费模型列表 (`models.json`) 至「混合模式」与「仅云端」列表（标明是否已填写 API 密钥，永不改动已选或自定义模型，支持离线缓存）。
- **AI 创造力、思考开关与 AI 图注：** 配备 **AI 创造力 (temperature)** 滑块、**⚡ 关闭思考 (Reasoning OFF)** 开关（显著加速 Gemma 4 / Qwen 3 / GLM Flash），以及可选的 **🖼️ AI 图注**。
- **▶ 从备份继续与错误文件保护：** 点击 **开始翻译** 时自动检测已有备份，可选择继续翻译、保留旧副本重来、覆盖或指定其他文件夹 (`📂`)，无需手动恢复。若误拖入成品译文或不匹配文件，程序会自动拦截保护。
- **原生 PDF / EPUB 输入与安全断点续传：** 随时安全暂停或断电恢复，已完成分块、Docling Markdown 缓存与校对状态自动保存至 `progress.json`。

### 🎓 独立译文校对 (`CO_`) 与 🔧 零 Token 快速重建 (`RE_`)
- **🔧 无 AI 修复（`--rebuild` · 0 AI Token）：** 从 `backup/` 恢复已完成的 HTML 分块（支持自动匹配或 **📂 选择文件夹**，支持多书批量队列），约 1 分钟重新生成 PDF/EPUB。每次重建保存为 **新版本**（`RE_`、`RE1_`、`RE2_…`），不覆盖首次译本，并提供 6 项修复开关：
  - **🧹 去重段落：** 自动清除相邻重复段落及视觉重复图片 (`dHash`)。
  - **📑 修复目录：** 通过 PDFium 校验书签（兼容页码型书签），原书签损坏时自动从 `H1/H2` 标题重建目录。
  - **✨ 清理 `$...$`：** 在非科技书籍中还原引号周围误识别的 LaTeX 标记。
  - **🖼️ 纯净图片：** 隐藏插图下方的调试文件名，并将残留的 `"image"` 文本替换为正确图片槽位。
  - **✂️ 页眉与旧目录：** 去除重复页眉页脚及正文中的重复印刷目录（已针对 1000+ 项超大目录优化提速）。
  - **🧠 AI 翻译目录（可选）：** 仅用 AI 翻译原书签标题（约 3 秒），不改动正文内容。
- **🎓 AI 校对（`CO_`，原 `PR_`）：** 无需重新翻译，由 **#4 AI 老师** 对已译 PDF/EPUB 进行风格、词形与错漏润色，支持按句边界重组段落并防止截断。
- **🖼️ 满版 A4 自定义封面 & ⚡ 一键换封面：** 支持替换或新增满版 A4 封面（`PNG/JPG/WEBP`），点击 **⚡** 即可在 **2 秒内（0 AI）** 直接更换成品 PDF 及同名 EPUB 的封面。

### 🔍 备份诊断工具与质量审计 (`Backup_Analyzer.vbs`)
- **独立配套工具（`Backup_Analyzer.vbs` / `Analiza.bat` / `analiza_backup.py`）：** 支持审计整个 `backup/` 目录、单本指定书籍或 **所选书籍**，零 Token 消耗，并支持 **载入已保存** 报告即时查看。
- **⭐ 0–100 质量评分 (`A+` / `A` / `B`) 与成品审计：** 逐块与原书 1:1 对比，自动检测截断页面、外语残留、重复段落与 OCR 伪影，并对 **成品文件 (HTML + PDF)** 进行深度检查——TOC/PDF 书签顺序、插图与视觉去重 (`dHash`)、AI 图注以及 4 列术语表 / SQLite 状态。
- **精准分块修复：** 支持一键 **重置损坏分块** (`--reset-bad`)、**✂️ 重置截断分块** (`--reset-truncated`)、**重置损坏 + 截断** 或命令行 `--reset-chunks 197,389`，可选自动复制到 `pdf_out/`，续传时仅重译受损分块。
- **⚖️ A/B 对比与报告存档：** 基于最终 `.html` 对比两份备份（如不同模型或修改前后），完整报告自动保存至 `Raports/`。
- **📑 本地副本与 ☁️ 云端备份同步：** 修改前可一键创建 `… — kopia N` 快照，并通过 **⬆️ 上传 / ⬇️ 下载 / 🔄 双向同步** 将 `backup/`（及报告）与云盘文件夹（如 Google 云端硬盘）同步，多台电脑协作且不删除书籍。

### 🧪 科学模式与 📚 4 列智能术语表 (+ SQLite)
- **🧪 科学 / 学术模式：** 启用 Docling 公式识别、保护 LaTeX 与化学式、自动将温度设为 `0.05`，并原生渲染高清矢量 **SVG (`ziamath`) / MathML** 公式。
- **📖 4 列智能术语表（原文 | 译文 | ✍️ 人工校对 | 备注）：** 译前自动提取术语、每 25 页自动更新、文末生成术语附录，支持 `rules.txt` 与老师提示词 **热重载 (Hot-Reload)**、**🛡️ 术语守护者**、**🗄️ SQLite 版本历史**（记录每个分块使用的术语/规则哈希与模型）以及 **`🔧 应用到 HTML`**。

### 📖 排版、多格式导出与 HUD 体验
- **多格式导出：** **HTML**、**PDF**（打开时默认展开左侧书签面板、300 DPI 满版 A4 封面、每章另起一页、保留原书章节编号 `目录编号`、可点击书签）与 **EPUB 3**（按章节拆分为独立文件 + 兼容旧阅读器的 `toc.ncx`）。
- **29 种目标语言（含 RTL、泰语和越南语）与 4 语言界面及实时日志：** 界面与实时进度日志均支持中文 (`ZH`)、英文 (`EN`)、波兰语 (`PL`)、俄语 (`RU`)；支持运行中拖放追加的多书队列及单书独立语言选择 (`⚙`)、实时状态灯、一键拉取模型 (`🔄`)、对话测试 (`⚡`) 及邮件通知。
- **内置帮助、更新与非商业版权保护：** 内置 **📘 使用手册**（4 大场景）、静默每日 **🔄 检查更新**、**🐞 报告错误**（自动隐藏 API 密钥、邮箱与用户名）、**🔑 免费 Non-Commercial 密钥激活**、本地化版权页、4% 柔和 Logo 水印、零宽字符指纹（EPUB/HTML）及逐页 PDF 元数据签名 (`/ACX_ID`)。

---

## 🔑 云端 API 配置指南

| 服务商 | 免费额度 | 获取 API Key | Base URL（已内置预设） |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ 有 | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ 有 | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Cerebras** | ✅ 有 | [Cerebras Cloud](https://cloud.cerebras.ai/) | `https://api.cerebras.ai/v1` |
| **Mistral AI** | ✅ 有 (Experiment) | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **NVIDIA NIM** | ✅ 有 | [NVIDIA Build](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` |
| **Cohere** | ✅ 有 | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Z.ai (GLM Flash)** | ✅ 有 | [Z.ai Console](https://z.ai/) | `https://api.z.ai/api/paas/v4` |
| **OpenRouter** | ✅ 有 (`:free`) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **DeepSeek API** | 💳 低成本付费 | [DeepSeek Platform](https://platform.deepseek.com/) | `https://api.deepseek.com/v1` |
| **Google Translate** | ✅ 免费（免密钥） | *无需注册* *（可选配 Google Cloud Translation 密钥作为 429 备用）* | `https://translate.googleapis.com/translate_a/single` |

### 快速配置引擎
1. 在上方任意服务商获取免费 API Key，打开 **Aquarius Codex Pro → ⚙️ AI 引擎**。
2. 选择 **🏠 仅本地**、**⚡ 混合模式** 或 **☁️ 仅云端**（以及可选的 **ECO / STANDARD / PREMIUM** 方案），点击任意引擎卡片上的 **⚙**。
3. 选择 **预设**（或点击 **🆕 更新免费模型**），粘贴 API Key（按服务商自动保存），点击 **⚡** 测试连接 (`HTTP 200`)。

---

## 🚀 快速开始 (Windows)

**环境要求：** Windows 10/11 · **Python 3.10+**（推荐 3.12）· **Microsoft Edge 或 Google Chrome**（用于导出 PDF）· **Microsoft WebView2 Runtime**（Windows 11 已预装）。

1. **下载或克隆** 本仓库到本地。
2. 运行 **`Install.bat`** 检查环境、自动创建 Python 虚拟环境 (`venv`) 并安装所有依赖。
3. 运行 **`Aquarius Codex Pro.exe`** *（或 **`START.bat`** / **`Aquarius Codex Pro - Hybrid AI Book Translator.vbs`**）* 启动程序，拖入 PDF 或 EPUB，选择引擎并点击 **▶ 开始翻译**。
4. 随时通过 **`Aquarius Codex Pro - Backup Analyzer.exe`** *（或 **`Backup_Analyzer.vbs`** / **`Analiza.bat`**）* 审计成品译文并精准修复分块。
   > 🛡️ `.exe` 启动器没有数字签名，首次运行时 Windows SmartScreen 可能提示 *“Windows 已保护你的电脑”*——请点击 **更多信息 → 仍要运行**。它们仅使用 `Install.bat` 创建的 Python 环境启动程序。

---

## 🗺️ 开发路线图 (Roadmap)

- 独立 Windows **`.exe`** 安装包（无需手动配置 Python）。
- 增强针对扫描版 PDF 与图片内文字的 OCR 及 VLM（视觉语言模型）支持。
- 更多排版预设与自定义 CSS 主题。

---

## 🎬 演示、支持与许可

- **官方网站：** [https://www.aquariuscodex.com](https://www.aquariuscodex.com)
- **演示视频与主页：** [TikTok 演示](https://vm.tiktok.com/ZN8uUPYL8/) · [@jogin87](https://www.tiktok.com/@jogin87)
- **在 Ko-fi 支持作者：** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

Copyright © 2026 Michał Chałupczak (@jogin87).  
本项目遵循 **Non-Commercial Source-Available License** 发布（详见 [LICENSE](../LICENSE)）。  
- **商务咨询与支持：** contact@aquariuscodex.com  
- **错误反馈与日志：** dev.jogin87@gmail.com
