"""HTML assembly helpers: native MathML/SVG rendering, colophon, glossary appendix, fingerprint and watermark."""

from __future__ import annotations

import html as html_lib
import logging
import os
import re
from bs4 import BeautifulSoup, NavigableString

from acx_core.shared.latex import (
    _DISPLAY_MATH_RE,
    _INLINE_DOLLAR_RE,
    _INLINE_PAREN_RE,
    _is_valid_inline_math,
    normalize_spaced_docling_latex,
)

logger = logging.getLogger(__name__)

WATERMARK_EVERY_N_PAGES = 10
WATERMARK_OPACITY = 0.04
FINGERPRINT_TAG = "AQUARIUS-CODEX-NC"
FOOTER_TEXT = "Aquarius Codex Pro · aquariuscodex.com"
FOOTER_OPACITY = 0.55
GENERATOR_TAG = "Aquarius Codex Pro | Hybrid AI Book Translator — aquariuscodex.com"

FONT_FAMILIES = {
    "georgia": ("'Georgia', serif", "'Segoe UI', Arial, sans-serif"),
    "times": ("'Times New Roman', Times, serif", "'Times New Roman', Times, serif"),
    "palatino": ("'Palatino Linotype', 'Book Antiqua', Palatino, serif", "'Palatino Linotype', 'Book Antiqua', Palatino, serif"),
    "cambria": ("'Cambria', Georgia, serif", "'Calibri', 'Segoe UI', sans-serif"),
    "segoe": ("'Segoe UI', Arial, sans-serif", "'Segoe UI', Arial, sans-serif"),
    "arial": ("Arial, Helvetica, sans-serif", "Arial, Helvetica, sans-serif"),
    "verdana": ("Verdana, Geneva, sans-serif", "Verdana, Geneva, sans-serif"),
}
BOOK_FONT_KEY = os.environ.get("AQUARIUS_FONT_FAMILY", "georgia").strip().lower()
if BOOK_FONT_KEY not in FONT_FAMILIES:
    BOOK_FONT_KEY = "georgia"
BOOK_BODY_FONT_CSS, BOOK_HEADING_FONT_CSS = FONT_FAMILIES[BOOK_FONT_KEY]
_VI_SAFE_BODY_FONT = "'Times New Roman', 'Cambria', 'Segoe UI', serif"
try:
    BOOK_FONT_SIZE_PT = max(8.5, min(22.0, float(os.environ.get("AQUARIUS_FONT_SIZE", "11.5"))))
except (TypeError, ValueError):
    BOOK_FONT_SIZE_PT = 11.5
try:
    BOOK_HEADING_SIZE_PT = max(11.0, min(28.0, float(os.environ.get("AQUARIUS_HEADING_SIZE", "15.0"))))
except (TypeError, ValueError):
    BOOK_HEADING_SIZE_PT = 15.0
BOOK_HEADING_BOLD = os.environ.get("AQUARIUS_HEADING_BOLD", "1").strip() != "0"
BOOK_HEADING_UNDERLINE = os.environ.get("AQUARIUS_HEADING_UNDERLINE", "0").strip() == "1"


def _lang_body_font_css(lang: str) -> str:
    if str(lang or "").lower().startswith("vi") and BOOK_FONT_KEY in ("georgia", "palatino"):
        return _VI_SAFE_BODY_FONT
    return BOOK_BODY_FONT_CSS


_MATH_SVG_COUNTER = 0


def _convert_chem_mhchem(chem_inner: str) -> str:
    """Prosta konwersja zapisu chemicznego \\ce{...} do standardowego LaTeX (np. H2O -> \\mathrm{H}_{2}\\mathrm{O})."""
    s = chem_inner.strip()
    s = s.replace("<=>", r" \rightleftharpoons ").replace("<->", r" \leftrightarrow ")
    s = s.replace("->", r" \rightarrow ").replace("<-", r" \leftarrow ")
    s = re.sub(r"([A-Za-z\)])(\d+)", r"\1_{\2}", s)
    s = re.sub(r"\^([0-9]*[+\-])", r"^{\1}", s)
    s = re.sub(r"(?<!\\)\b([A-Z][a-z]?)\b", r"\\mathrm{\1}", s)
    return s


def _preprocess_latex_for_render(expr: str) -> str:
    s = html_lib.unescape(expr or "").strip()
    s = normalize_spaced_docling_latex(s)
    # Docling artifacts: stray \L before isotope scripts (\L_{27}^{60}Co, \L n) and stray "\ F e" spacing
    s = re.sub(r"\\L(?=\s*(?:[_^]|[A-Za-z]))", "", s)
    s = re.sub(r"\\\s+(?=[A-Za-z])", "", s)
    s = re.sub(r"\\displaystyle\b", "", s)
    s = re.sub(r"\\ce\{([^{}]+)\}", lambda m: _convert_chem_mhchem(m.group(1)), s)
    return s.strip()


def _latex_to_native_html(expr: str, display: bool) -> str:
    """Renderuje LaTeX do natywnego wektorowego SVG (ziamath, MIT) z fallbackiem MathML (latex2mathml, MIT) lub HTML."""
    global _MATH_SVG_COUNTER
    clean_expr = _preprocess_latex_for_render(expr)
    if not clean_expr:
        return ""

    wrapper_tag = "div" if display else "span"
    wrapper_cls = "math-block" if display else "math-inline"

    # 1. Priorytet: ziamath (MIT) -> wektorowy SVG (idealnie ostry w PDF i każdym czytniku EPUB)
    try:
        import ziamath as zm
        px_size = 15 if display else 13
        svg_str = ""
        for candidate in (clean_expr, re.sub(r"\\text\{([^{}]*)\}", r"\\mathrm{\1}", clean_expr)):
            try:
                try:
                    m_obj = zm.Latex(candidate, size=px_size)
                except TypeError:
                    m_obj = zm.Latex(candidate)
                svg_str = m_obj.svg()
                if svg_str and "<svg" in svg_str:
                    break
            except Exception:
                continue

        if svg_str and "<svg" in svg_str:
            _MATH_SVG_COUNTER += 1
            uid = f"acxm{_MATH_SVG_COUNTER}_"
            svg_str = re.sub(r'\bid="([^"]+)"', rf'id="{uid}\1"', svg_str)
            svg_str = re.sub(r'\b(xlink:href|href)="#([^"]+)"', rf'\1="#{uid}\2"', svg_str)
            svg_str = re.sub(r'url\(#([^)]+)\)', rf'url(#{uid}\1)', svg_str)
            return f'<{wrapper_tag} class="{wrapper_cls}">{svg_str}</{wrapper_tag}>'
    except ImportError:
        pass
    except Exception:
        logger.debug("SVG rendering of LaTeX failed", exc_info=True)

    # 2. Zapas: latex2mathml (MIT) -> natywny MathML (obsługiwany przez Chrome/Edge PDF i EPUB 3)
    try:
        import latex2mathml.converter as l2m
        mathml = l2m.convert(clean_expr, display="block" if display else "inline")
        if mathml and "<math" in mathml:
            return f'<{wrapper_tag} class="{wrapper_cls}">{mathml}</{wrapper_tag}>'
    except ImportError:
        pass
    except Exception:
        logger.debug("MathML conversion of LaTeX failed", exc_info=True)

    # 3. Ostateczny fallback: estetyczny zapis wzoru bez utraty treści
    return f'<{wrapper_tag} class="{wrapper_cls} math-fallback">{html_lib.escape(clean_expr)}</{wrapper_tag}>'


def render_latex_math_in_html(html_str: str) -> tuple[str, int]:
    """Wykrywa wzory LaTeX w węzłach tekstowych HTML i zamienia je na natywne wektorowe równania SVG/MathML."""
    if not html_str or not any(tok in html_str for tok in ("$", r"\(", r"\[")):
        return html_str, 0

    from bs4 import NavigableString

    soup = BeautifulSoup(html_str, "html.parser")
    skip_parents = {"script", "style", "pre", "code", "svg", "math"}
    rendered_count = 0

    for text_node in list(soup.find_all(string=True)):
        if not isinstance(text_node, NavigableString):
            continue
        if any((p.name or "").lower() in skip_parents for p in text_node.parents):
            continue
        raw_txt = str(text_node)
        if not any(tok in raw_txt for tok in ("$", r"\(", r"\[")):
            continue

        # Kolejność: najpierw blokowe $$...$$ / \[...\], potem \(...\), na końcu bezpieczne $...$
        fragments: list[tuple[bool, str, bool]] = [(False, raw_txt, False)]

        def _split_stage(frags, pattern, is_display: bool, validate_inline: bool = False):
            new_frags = []
            for is_math, txt, disp in frags:
                if is_math:
                    new_frags.append((True, txt, disp))
                    continue
                pos = 0
                for m in pattern.finditer(txt):
                    expr = next((g for g in m.groups() if g is not None), "")
                    if validate_inline and not _is_valid_inline_math(expr):
                        continue
                    if m.start() > pos:
                        new_frags.append((False, txt[pos:m.start()], False))
                    new_frags.append((True, expr, is_display))
                    pos = m.end()
                if pos < len(txt):
                    new_frags.append((False, txt[pos:], False))
            return new_frags

        fragments = _split_stage(fragments, _DISPLAY_MATH_RE, is_display=True)
        fragments = _split_stage(fragments, _INLINE_PAREN_RE, is_display=False)
        fragments = _split_stage(fragments, _INLINE_DOLLAR_RE, is_display=False, validate_inline=True)

        if not any(is_m for is_m, _, _ in fragments):
            continue

        built_parts: list[str] = []
        for is_m, content, is_disp in fragments:
            if is_m:
                built_parts.append(_latex_to_native_html(content, display=is_disp))
                rendered_count += 1
            else:
                built_parts.append(html_lib.escape(content))

        frag_soup = BeautifulSoup("".join(built_parts), "html.parser")
        text_node.replace_with(frag_soup)

    return str(soup), rendered_count


APPENDIX_TITLES = {
    "ar": ("ملحق: مسرد المصطلحات الرئيسية", "ملحق: مسرد المصطلحات (تكملة الفهرس)", "الأصل", "الترجمة"),
    "bg": ("Приложение: Речник на термините", "Приложение: Речник (допълнение към показалеца)", "Оригинал", "Превод"),
    "cs": ("Příloha: Slovníček pojmů", "Příloha: Slovníček (doplněk rejstříku)", "Originál", "Překlad"),
    "da": ("Bilag: Ordliste", "Bilag: Ordliste (indekstillæg)", "Original", "Oversættelse"),
    "de": ("Anhang: Glossar", "Anhang: Glossar (Index-Ergänzung)", "Original", "Übersetzung"),
    "en": ("Appendix: Glossary of Key Terms", "Appendix: Glossary (Index Supplement)", "Original", "Translation"),
    "es": ("Apéndice: Glosario", "Apéndice: Glosario (Suplemento del índice)", "Original", "Traducción"),
    "fi": ("Liite: Sanasto", "Liite: Sanasto (hakemistoliite)", "Alkuperäinen", "Käännös"),
    "fr": ("Annexe : Glossaire", "Annexe : Glossaire (Complément d'index)", "Original", "Traduction"),
    "he": ("נספח: מילון מונחים", "נספח: מילון מונחים (תוספת למפתח)", "מקור", "תרגום"),
    "hi": ("परिशिष्ट: प्रमुख शब्दों की शब्दावली", "परिशिष्ट: शब्दावली (अनुक्रमणिका पूरक)", "मूल शब्द", "अनुवाद"),
    "hr": ("Dodatak: Pojmovnik", "Dodatak: Pojmovnik (dopuna kazala)", "Izvornik", "Prijevod"),
    "hu": ("Függelék: Fogalomtár", "Függelék: Fogalomtár (tárgymutató-kiegészítés)", "Eredeti", "Fordítás"),
    "it": ("Appendice: Glossario", "Appendice: Glossario (Supplemento all'indice)", "Originale", "Traduzione"),
    "ja": ("付録：用語集", "付録：用語集（索引補遺）", "原語", "訳語"),
    "ko": ("부록: 주요 용어집", "부록: 용어집 (색인 보충)", "원어", "번역"),
    "nl": ("Bijlage: Begrippenlijst", "Bijlage: Begrippenlijst (indexaanvulling)", "Origineel", "Vertaling"),
    "no": ("Vedlegg: Ordliste", "Vedlegg: Ordliste (indekstillegg)", "Original", "Oversettelse"),
    "pl": ("Załącznik: Glosariusz pojęć", "Załącznik: Glosariusz (uzupełnienie Indeksu)", "Oryginał", "Tłumaczenie"),
    "pt": ("Apêndice: Glossário", "Apêndice: Glossário (Suplemento do índice)", "Original", "Tradução"),
    "ro": ("Anexă: Glosar de termeni", "Anexă: Glosar (supliment la index)", "Original", "Traducere"),
    "ru": ("Приложение: Глоссарий терминов", "Приложение: Глоссарий (дополнение к указателю)", "Оригинал", "Перевод"),
    "sk": ("Príloha: Slovník pojmov", "Príloha: Slovník (doplnok registra)", "Originál", "Preklad"),
    "sv": ("Bilaga: Ordlista", "Bilaga: Ordlista (indextillägg)", "Original", "Översättning"),
    "th": ("ภาคผนวก: อภิธานศัพท์", "ภาคผนวก: อภิธานศัพท์ (ส่วนเสริมดัชนี)", "ต้นฉบับ", "คำแปล"),
    "tr": ("Ek: Terimler Sözlüğü", "Ek: Terimler Sözlüğü (Dizin Eki)", "Özgün", "Çeviri"),
    "uk": ("Додаток: Глосарій термінів", "Додаток: Глосарій (доповнення до покажчика)", "Оригінал", "Переклад"),
    "vi": ("Phụ lục: Bảng thuật ngữ", "Phụ lục: Bảng thuật ngữ (Bổ sung chỉ mục)", "Bản gốc", "Bản dịch"),
    "zh": ("附录：术语表", "附录：术语表（索引补充）", "原文", "译文"),
}

COLOPHON_TEXTS = {
    "ar": ("تمت ترجمة هذا الكتاب باستخدام", "ادعم المؤلف على Ko-fi"),
    "bg": ("Тази книга е преведена с помощта на", "Подкрепете автора в Ko-fi"),
    "zh": ("本书由以下工具翻译：", "在 Ko-fi 上支持作者"),
    "hr": ("Ova knjiga je prevedena pomoću", "Podržite autora na Ko-fi"),
    "cs": ("Tato kniha byla přeložena pomocí", "Podpořte autora na Ko-fi"),
    "da": ("Denne bog er oversat ved hjælp af", "Støt forfatteren på Ko-fi"),
    "nl": ("Dit boek is vertaald met behulp van", "Steun de auteur op Ko-fi"),
    "en": ("This book was translated using", "Support the author on Ko-fi"),
    "fi": ("Tämä kirja on käännetty käyttäen", "Tue tekijää Ko-fi:ssa"),
    "fr": ("Ce livre a été traduit à l'aide de", "Soutenir l'auteur sur Ko-fi"),
    "de": ("Dieses Buch wurde übersetzt mit", "Unterstütze den Autor auf Ko-fi"),
    "he": ("ספר זה תורגם באמצעות", "תמכו ביוצר ב-Ko-fi"),
    "hi": ("इस पुस्तक का अनुवाद इसके द्वारा किया गया है:", "Ko-fi पर लेखक का समर्थन करें"),
    "hu": ("Ez a könyv a következővel készült:", "Támogasd a szerzőt a Ko-fi-n"),
    "it": ("Questo libro è stato tradotto con", "Supporta l'autore su Ko-fi"),
    "ja": ("本書は以下のツールで翻訳されました：", "Ko-fiで作者を支援する"),
    "ko": ("이 책은 다음 도구로 번역되었습니다:", "Ko-fi에서 제작자 후원하기"),
    "no": ("Denne boken ble oversatt ved hjelp av", "Støtt forfatteren på Ko-fi"),
    "pl": ("Ta książka została przetłumaczona za pomocą", "Wesprzyj twórcę na Ko-fi"),
    "pt": ("Este livro foi traduzido usando", "Apoie o autor no Ko-fi"),
    "ro": ("Această carte a fost tradusă cu ajutorul", "Susține autorul pe Ko-fi"),
    "ru": ("Эта книга переведена с помощью", "Поддержать автора на Ko-fi"),
    "sk": ("Táto kniha bola preložená pomocou", "Podporte autora na Ko-fi"),
    "es": ("Este libro ha sido traducido con", "Apoya al autor en Ko-fi"),
    "sv": ("Denna bok översattes med hjälp av", "Stöd skaparen på Ko-fi"),
    "th": ("หนังสือเล่มนี้แปลโดยใช้", "สนับสนุนผู้สร้างบน Ko-fi"),
    "tr": ("Bu kitap şu araç kullanılarak çevrilmiştir:", "Yazarı Ko-fi üzerinden destekleyin"),
    "uk": ("Цю книгу перекладено за допомогою", "Підтримати автора на Ko-fi"),
    "vi": ("Cuốn sách này được dịch bằng", "Ủng hộ tác giả trên Ko-fi"),
}

# ============================================================
# WIELOJĘZYCZNE KOMUNIKATY LOGÓW (Z PLIKÓW lang/int_<kod>.txt + FALLBACK)
# ============================================================
_LOG_FALLBACK = {
    "pl": {
        "log_lang_selected": "→ Wybrano język docelowy: {lang_name} ({lang_code})",
        "log_mode_info": "→ Tryb: {mode} | Główny model: {model} @ {url}",
        "log_cloud_chain": "☁️ Kaskada chmury ({count} silniki): {chain}",
        "log_hybrid_chain": "⚡ Hybryda: lokalny={local_model} | zewn.1={exp1_model} | zewn.2={exp2_info} | GT={gt_info}",
        "log_switch_engine": "🔄 Przełączam na silnik {slot_name} ({model} @ {url}) z powodu: {reason}",
        "log_attempt_warning": "⚠️ Ostrzeżenie po {attempts} próbach ({context}): ukończono dotąd {done}/{total} paczek (zapisane w progress.json). Ostatni błąd: {reason}. Sprawdź klucz API, zmień model/silnik lub zmniejsz rozmiar paczki (np. do 2–3 str.).",
        "log_progress": "📊 Postęp: {done}/{total} ({pct}%)",
        "log_stage_chunks": "Tłumaczenie paczek ({done}/{total})",
        "log_stage_pipeline": "Draft {done}/{total} | 🎓 Korekta {pr_done}/{total}",
        "log_stage_qg_audit": "🛡️ Bramka Jakości (audyt)...",
        "log_stage_qg_heal": "🔧 Bramka Jakości: naprawa #{idx} ({pos}/{total})",
        "log_stage_toc_title": "TOC + Tytuł...",
        "log_stage_proofread": "🎓 Korekta AI ({done}/{total})",
        "log_stage_html": "Składanie HTML...",
        "log_stage_epub": "Generowanie pliku EPUB...",
        "log_stage_pdf": "Generowanie pliku PDF...",
        "log_stage_finalize": "Znak wodny i zakładki PDF...",
        "log_stage_done": "Zakończono pomyślnie!",
    },
    "en": {
        "log_lang_selected": "→ Selected target language: {lang_name} ({lang_code})",
        "log_mode_info": "→ Mode: {mode} | Primary model: {model} @ {url}",
        "log_cloud_chain": "☁️ Cloud chain ({count} engines): {chain}",
        "log_hybrid_chain": "⚡ Hybrid: local={local_model} | ext.1={exp1_model} | ext.2={exp2_info} | GT={gt_info}",
        "log_switch_engine": "🔄 Switching to {slot_name} ({model} @ {url}) due to: {reason}",
        "log_attempt_warning": "⚠️ Warning after {attempts} attempts ({context}): {done}/{total} chunks completed so far (saved in progress.json). Last error: {reason}. Check API key, switch model/engine, or lower chunk size (e.g. 2–3 p.).",
        "log_progress": "📊 Progress: {done}/{total} ({pct}%)",
        "log_stage_chunks": "Translating chunks ({done}/{total})",
        "log_stage_pipeline": "Draft {done}/{total} | 🎓 Proofread {pr_done}/{total}",
        "log_stage_qg_audit": "🛡️ Quality Gate (audit)...",
        "log_stage_qg_heal": "🔧 Quality Gate: repair #{idx} ({pos}/{total})",
        "log_stage_toc_title": "TOC + Title...",
        "log_stage_proofread": "🎓 AI Proofread ({done}/{total})",
        "log_stage_html": "Assembling HTML...",
        "log_stage_epub": "Generating EPUB file...",
        "log_stage_pdf": "Generating PDF file...",
        "log_stage_finalize": "Watermark & PDF bookmarks...",
        "log_stage_done": "Completed successfully!",
    },
    "zh": {
        "log_lang_selected": "→ 已选择目标语言：{lang_name} ({lang_code})",
        "log_mode_info": "→ 模式：{mode} | 主模型：{model} @ {url}",
        "log_cloud_chain": "☁️ 云端引擎链（{count} 个）：{chain}",
        "log_hybrid_chain": "⚡ 混合模式：本地={local_model} | 外部1={exp1_model} | 外部2={exp2_info} | GT={gt_info}",
        "log_switch_engine": "🔄 正在切换至 {slot_name}（{model} @ {url}），原因：{reason}",
        "log_attempt_warning": "⚠️ 尝试 {attempts} 次后警告（{context}）：已完成 {done}/{total} 批（已存入 progress.json）。上次错误：{reason}。请检查 API 密钥、更换模型/引擎或调小每批页数（如 2–3 页）。",
        "log_progress": "📊 进度：{done}/{total} ({pct}%)",
        "log_stage_chunks": "正在翻译批次 ({done}/{total})",
        "log_stage_pipeline": "初稿 {done}/{total} | 🎓 润色 {pr_done}/{total}",
        "log_stage_qg_audit": "🛡️ 质量门禁（审计中）...",
        "log_stage_qg_heal": "🔧 质量门禁：修复 #{idx} ({pos}/{total})",
        "log_stage_toc_title": "目录 + 书名...",
        "log_stage_proofread": "🎓 AI 润色 ({done}/{total})",
        "log_stage_html": "正在合并 HTML...",
        "log_stage_epub": "正在生成 EPUB 文件...",
        "log_stage_pdf": "正在生成 PDF 文件...",
        "log_stage_finalize": "正在添加水印与 PDF 书签...",
        "log_stage_done": "已成功完成！",
    },
    "ru": {
        "log_lang_selected": "→ Выбран целевой язык: {lang_name} ({lang_code})",
        "log_mode_info": "→ Режим: {mode} | Основная модель: {model} @ {url}",
        "log_cloud_chain": "☁️ Цепочка облака ({count} движков): {chain}",
        "log_hybrid_chain": "⚡ Гибрид: локально={local_model} | внеш.1={exp1_model} | внеш.2={exp2_info} | GT={gt_info}",
        "log_switch_engine": "🔄 Переключаюсь на {slot_name} ({model} @ {url}) из-за: {reason}",
        "log_attempt_warning": "⚠️ Предупреждение после {attempts} попыток ({context}): готово {done}/{total} пакетов (сохранено в progress.json). Последняя ошибка: {reason}. Проверьте ключ API, смените модель/движок или уменьшите размер пакета (напр. 2–3 стр.).",
        "log_progress": "📊 Прогресс: {done}/{total} ({pct}%)",
        "log_stage_chunks": "Перевод пакетов ({done}/{total})",
        "log_stage_pipeline": "Черновик {done}/{total} | 🎓 Корректура {pr_done}/{total}",
        "log_stage_qg_audit": "🛡️ Контроль качества (аудит)...",
        "log_stage_qg_heal": "🔧 Контроль качества: ремонт #{idx} ({pos}/{total})",
        "log_stage_toc_title": "Оглавление + Заголовок...",
        "log_stage_proofread": "🎓 ИИ-корректура ({done}/{total})",
        "log_stage_html": "Сборка HTML...",
        "log_stage_epub": "Создание файла EPUB...",
        "log_stage_pdf": "Создание файла PDF...",
        "log_stage_finalize": "Водяной знак и закладки PDF...",
        "log_stage_done": "Успешно завершено!",
    },
}

_UI_LOG_STRINGS: dict[str, str] = {}
_UI_LOG_LANG: str = "pl"


def init_ui_log_strings(script_dir: str, ui_lang: str):
    global _UI_LOG_STRINGS, _UI_LOG_LANG
    code = (ui_lang or "pl").strip().lower()
    if code not in ("en", "pl", "zh", "ru"):
        code = "pl"
    _UI_LOG_LANG = code
    merged = dict(_LOG_FALLBACK.get("en", {}))
    merged.update(_LOG_FALLBACK.get(code, {}))

    lang_file = os.path.join(script_dir, "lang", f"int_{code}.txt")
    if os.path.isfile(lang_file):
        try:
            with open(lang_file, "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.rstrip("\r\n")
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k.startswith("log_"):
                        merged[k] = v.strip().replace("\\n", "\n")
        except Exception:
            logger.debug("Failed to read UI log strings from language file", exc_info=True)
    _UI_LOG_STRINGS = merged


def t_log(key: str, **kwargs) -> str:
    template = _UI_LOG_STRINGS.get(key) or _LOG_FALLBACK["pl"].get(key) or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template


def emit_attempt_warning(attempts: int, context: str, done: int, total: int, reason: str):
    print("\n" + t_log(
        "log_attempt_warning",
        attempts=attempts,
        context=context,
        done=done,
        total=total,
        reason=(reason or "unknown error").strip(),
    ), flush=True)


def build_colophon_html(target_lang: str, position: str = "start") -> str:
    intro_text, kofi_label = COLOPHON_TEXTS.get(target_lang, COLOPHON_TEXTS["en"])
    pos_class = "colophon-start" if position == "start" else "colophon-end"

    return (
        f'<aside class="colophon-box {pos_class}">\n'
        f'    <p class="colophon-title">{html_lib.escape(intro_text)} '
        f'<strong>Aquarius Codex Pro | Hybrid AI Book Translator</strong></p>\n'
        '    <p class="colophon-links">\n'
        '        🌐 <a href="https://www.aquariuscodex.com">www.aquariuscodex.com</a>'
        ' &nbsp;|&nbsp; '
        f'☕ <a href="https://ko-fi.com/jogin87">{html_lib.escape(kofi_label)} (ko-fi.com/jogin87)</a>\n'
        '    </p>\n'
        '    <p class="colophon-license">\n'
        '        This project is distributed under a Non-Commercial Source-Available License. '
        'See the LICENSE file for full terms and commercial restrictions.<br />\n'
        '        Commercial inquiries &amp; support: <a href="mailto:contact@aquariuscodex.com">contact@aquariuscodex.com</a><br />\n'
        '        Bug reports &amp; error logs: <a href="mailto:dev.jogin87@gmail.com">dev.jogin87@gmail.com</a>\n'
        '    </p>\n'
        '</aside>\n'
    )


RTL_LANGUAGES = {"ar", "he"}



def build_glossary_appendix_html(glossary: dict[str, str], target_lang: str, has_existing_index: bool) -> tuple[str, str]:
    if not glossary:
        return "", ""

    t_plain, t_supp, col_orig, col_trans = APPENDIX_TITLES.get(
        target_lang, APPENDIX_TITLES["en"]
    )
    heading = t_supp if has_existing_index else t_plain

    rows_html = []
    for orig in sorted(glossary.keys(), key=lambda s: s.lower()):
        trans = glossary[orig]
        rows_html.append(
            f"        <tr><td><strong>{html_lib.escape(orig)}</strong></td>"
            f"<td>{html_lib.escape(trans)}</td></tr>"
        )

    section_html = (
        '<section id="glossary-appendix" class="glossary-appendix">\n'
        f'    <h1 id="glossary-appendix-title">{html_lib.escape(heading)}</h1>\n'
        '    <table class="glossary-table">\n'
        '        <thead>\n'
        f'            <tr><th>{html_lib.escape(col_orig)}</th><th>{html_lib.escape(col_trans)}</th></tr>\n'
        '        </thead>\n'
        '        <tbody>\n'
        + "\n".join(rows_html)
        + "\n        </tbody>\n"
        '    </table>\n'
        '</section>'
    )
    return section_html, heading


def _encode_zero_width(payload: str) -> str:
    bits = "".join(f"{b:08b}" for b in payload.encode("utf-8"))
    encoded = "".join("\u200c" if bit == "1" else "\u200b" for bit in bits)
    return "\u2060" + encoded + "\u2060"


def inject_zero_width_fingerprint(
    chunk_sections: list[str],
    tag: str = FINGERPRINT_TAG,
    every_n_paragraphs: int = 12,
) -> list[str]:
    marker = _encode_zero_width(tag)
    updated_sections: list[str] = []
    p_counter = 0

    for sec in chunk_sections:
        if 'class="colophon-box' in sec or 'id="glossary-appendix"' in sec:
            updated_sections.append(sec)
            continue

        soup = BeautifulSoup(sec, "html.parser")
        for p_tag in soup.find_all("p"):
            if len(p_tag.get_text(strip=True)) < 40:
                continue
            p_counter += 1
            if p_counter == 3 or p_counter % every_n_paragraphs == 0:
                p_tag.append(marker)
        updated_sections.append(str(soup))

    return updated_sections


def inject_html_print_watermark(html_path: str, wm_b64: str, opacity: float = WATERMARK_OPACITY):
    if not wm_b64 or not os.path.exists(html_path):
        return
    try:
        with open(html_path, "r", encoding="utf-8") as f:
            content = f.read()

        print_wm_css = f"""
<style>
.html-print-wm {{ display: none; }}
@media print {{
    .html-print-wm {{
        display: block !important;
        position: fixed;
        top: 50%;
        left: 50%;
        transform: translate(-50%, -50%);
        width: 58%;
        opacity: {opacity};
        z-index: -1;
        pointer-events: none;
    }}
}}
</style>
"""
        print_wm_div = f'<img class="html-print-wm" src="data:image/png;base64,{wm_b64}" alt="" aria-hidden="true" />\n'

        if "</head>" in content and "<body>" in content:
            content = content.replace("</head>", print_wm_css + "</head>", 1)
            content = content.replace("<body>", "<body>\n" + print_wm_div, 1)
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(content)
    except Exception as e:
        print(f"[!] Ostrzeżenie znaku wodnego HTML: {e}")
