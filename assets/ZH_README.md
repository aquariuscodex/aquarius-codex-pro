<p align="center">
  <img src="banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

<p align="center">
  <a href="EN_README.md">🇬🇧 English</a> &nbsp;|&nbsp;
  <a href="PL_README.md">🇵🇱 Polski</a> &nbsp;|&nbsp;
  <a href="RU_README.md">🇷🇺 Русский</a> &nbsp;|&nbsp;
  <b>🇨🇳 中文</b>
</p>

# Aquarius Codex Pro v1.6.5 | 混合 AI 电子书翻译器

**Aquarius Codex Pro** 是一款注重隐私的 AI 桌面应用程序，用于将整本 **PDF** 和 **EPUB** 书籍翻译、校对并导出为排版整洁的 **HTML**、**PDF（带可点击书签目录）** 和 **EPUB 3** 格式。

专为长篇复杂书籍（支持 2000+ 页）打造：自动分块并支持断点续传，借助 **Docling** 保留排版与公式，支持并行双语 AI 校对，并内置零 Token 消耗的 **快速重建 (`--rebuild`)** 与 **一键换封面** 工具。

---

## 🖥️ 界面预览

![Aquarius Codex Pro GUI](Aquarius_GUI3.png)

---

## ✨ 核心功能

### 🤖 多引擎 AI 与并行流水线
- **3 种运行模式（HUD 六边形引擎卡片）：**
  - **🏠 仅本地：** 通过 OpenAI 兼容 API（如 **LM Studio**）100% 离线翻译，完全保护隐私。
  - **⚡ 混合模式：** 快速初稿（**Google Translate** 或本地 LLM）+ 并行云端/本地 **#4 AI 校对（语言老师）** 与自动故障转移。
  - **☁️ 仅云端（3 引擎级联）：** 最多串联 3 个云端引擎，遇限流 (`HTTP 429/503`) 自动切换与健康冷却调度。
- **AI 创造力与思考控制：** 配备 **AI 创造力 (temperature)** 滑块及 **⚡ 关闭思考 (Reasoning OFF)** 开关，大幅提升 Gemma 4、Qwen 3 与 GLM Flash 的响应速度。
- **低配电脑友好 (`Docling → Google Translate`)：** 无需独立显卡或付费 API，也能保留完整段落、标题与 PDF 书签。
- **原生 PDF / EPUB 输入与断点续传：** 随时安全暂停或断电恢复，进度自动保存在 `progress.json`。

### 🎓 独立校对与 🔧 零 Token 快速重建 (`--rebuild`)
- **🎓 独立校对标签页 (`PR_`)：** 无需重新翻译，直接对已翻译的 PDF/EPUB 进行润色，支持 **仅本地 / 混合 / 仅云端** 模式及多引擎并行。
- **🔧 快速重建 (`--rebuild` · 0 AI Token)：** 从 `backup/` 恢复已完成的 HTML 分块（支持自动匹配或点击 **📦 选文件夹** 手动指定），数分钟内重新生成 PDF/EPUB，内置 6 项修复开关：
  - **🧹 去重段落：** 自动清除相邻重复段落及重复图片 (`dHash`)。
  - **📑 修复目录：** 通过 PDFium 校验书签，损坏时自动从 `H1/H2` 标题重建目录。
  - **✨ 清理 `$...$`：** 在非科技书籍中还原引号周围误识别的 LaTeX 标记。
  - **🖼️ 纯净图片：** 隐藏插图下方的黄色调试文件名。
  - **✂️ 页眉与旧目录：** 去除重复页眉页脚及正文中的重复印刷目录。
  - **🧠 AI 翻译目录（可选）：** 仅用 AI 翻译原书签标题（约 3 秒），不改动正文内容。
- **🖼️ 满版 A4 自定义封面 & ⚡ 一键换封面：** 支持替换或新增满版 A4 封面（`PNG/JPG/WEBP`），点击 **⚡** 即可在 **2 秒内（0 AI）** 直接更换成品 PDF 及同名 EPUB 的封面。

### 🧪 科技模式与 📚 三栏智能术语表
- **🧪 科技 / 学术模式：** 启用 Docling 公式识别、保护 LaTeX 与化学式、自动将温度设为 `0.05`，并原生渲染高清矢量 **SVG (`ziamath`) / MathML** 公式。
- **📖 三栏术语表（原文 | 译文 | 人工校对 → AI 老师）：** 译前自动提取术语、每 25 页自动更新、文末生成术语附录，并支持 **`🔧 应用到 HTML`** 仅对改动分块重新校对。

### 📖 排版、保护与 HUD 体验
- **多格式导出：** **HTML**、**PDF（300 DPI 封面、可点击书签、可选目录编号）** 与 **EPUB 3**。
- **非商业版权保护：** 本地化版权页、4% 柔和 Logo 水印、零宽字符指纹（EPUB/HTML）及逐页 PDF 元数据签名 (`/ACX_ID`)。
- **4 语言 HUD 界面：** 中文、英文、波兰语、俄语；实时状态灯、一键拉取模型 (`🔄`) 与对话测试 (`⚡`)、按服务商记忆密钥、可折叠日志及邮件通知。

---

## 🔑 免费云端 API 配置指南

| 服务商 | 免费额度 | 获取 API Key | Base URL（已内置预设） |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ 有 | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ 有 | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Z.ai (GLM Flash)** | ✅ 有 | [Z.ai Console](https://z.ai/) | `https://api.z.ai/api/paas/v4` |
| **NVIDIA NIM** | ✅ 有 | [NVIDIA Build](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` |
| **Cohere** | ✅ 有 | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Mistral AI** | ✅ 有 | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **OpenRouter** | ✅ 有 (`:free`) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **Google Translate** | ✅ 免费（免密钥） | *无需注册* | `https://translate.googleapis.com/translate_a/single` |

---

## 🚀 快速开始 (Windows)

1. **下载或克隆** 本仓库到本地。
2. 运行 **`install.bat`** 自动创建 Python 虚拟环境 (`venv`) 并安装依赖。
3. 启动程序，拖入 PDF 或 EPUB，配置引擎并点击 **▶ 开始翻译**。

---

## 🎬 演示、支持与许可

- **官方网站：** [https://www.aquariuscodex.com](https://www.aquariuscodex.com)
- **演示视频与主页：** [TikTok 演示](https://vm.tiktok.com/ZN8uUPYL8/) · [@jogin87](https://www.tiktok.com/@jogin87)
- **在 Ko-fi 支持作者：** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

Copyright © 2026 Michał Chałupczak (@jogin87).  
本项目遵循 **Non-Commercial Source-Available License** 发布（详见 [LICENSE](../LICENSE)）。  
- **商务咨询与支持：** contact@aquariuscodex.com  
- **错误反馈与日志：** dev.jogin87@gmail.com