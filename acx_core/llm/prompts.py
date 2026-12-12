"""Prompt templates and scientific/terminology prompt helpers."""

from __future__ import annotations

SCIENTIFIC_DRAFT_PROMPT = (
    "SCIENTIFIC / TECHNICAL DOCUMENT MODE (Mathematics, Physics, Chemistry, Engineering): "
    "Preserve ALL mathematical formulas, equations, chemical formulas, reaction arrows, Greek letters, "
    "variable symbols, subscripts/superscripts, and SI units EXACTLY as in the source. "
    "Keep LaTeX math delimiters ($...$, $$...$$, \\(...\\), \\[...\\]) and LaTeX commands intact — "
    "NEVER translate LaTeX commands, variable names, chemical symbols, or units; translate only prose and words inside \\text{...}. "
    "Use precise academic terminology."
)

SCIENTIFIC_GLOSSARY_NOTE = (
    "This is a scientific/technical text (mathematics, physics, chemistry, engineering). "
    "Prioritize domain terms, laws, theorems, physical phenomena, and chemical compound names; "
    "SKIP pure equations, single-letter variables, chemical symbols (e.g. H2O, NaCl), and SI units.\n"
)

DEFAULT_RULES_TEMPLATE = """# AQUARIUS CODEX PRO — REGUŁY TŁUMACZENIA I KOREKTY (rules.txt)
# Plik jest przeładowywany NA ŻYWO (Hot-Reload) przed każdą kolejną paczką!
# Wpisuj konkretne zasady dla całej serii/tematyki (jedna zasada w linii).
# Linie zaczynające się od # są komentarzem i nie są wysyłane do AI.
#
# Przykłady:
# - Nie tłumacz nazw technik i pojęć źródłowych, jeśli są utrwalone w literaturze (np. Tan Sau, Wu Sau, Chi, Prana, Ojas).
# - Zawsze tłumacz "samadhi" jako "głębokie skupienie", nie używaj słowa "ekstaza".
# - Ojas tłumacz jako "ojas (energia witalna)" przy pierwszym wystąpieniu, a dalej jako "ojas".
# - Zwracaj się do czytelnika w naturalnej formie "ty" (bez sztucznego "Pan/Pani").
"""

DEFAULT_PROMPT_TEMPLATE = """# AQUARIUS CODEX PRO — SZABLON PROMPTU NAUCZYCIELA AI (prompt_template.txt)
# Plik jest przeładowywany NA ŻYWO (Hot-Reload) przed każdą kolejną paczką!
# Dostępne zmienne (zostaną automatycznie podmienione):
#   {TARGET_LANG}       — język docelowy (np. Polish)
#   {TASK_BLOCK}        — domyślny blok zadań korekty dwujęzycznej / jednojęzycznej
#   {RULES}             — aktywne reguły z pliku rules.txt
#   {GLOSSARY}          — dopasowane pojęcia z 4-kolumnowego glosariusza
#   {HUMAN_CORRECTIONS} — priorytetowe poprawki z kolumny 3 (Korekta człowieka)
#   {SCIENTIFIC_RULES}  — dodatkowe reguły dla trybu naukowego (LaTeX/chemia)
#   {DYNAMIC_GLOSSARY}  — instrukcja zwrotna dla nowych pojęć (<GLOSSARY_UPDATES>)
# Linie zaczynające się od # są komentarzem.

You are an experienced bilingual literary editor and native {TARGET_LANG} language teacher.
{TASK_BLOCK}
STRICT RULES:
1. Preserve ALL HTML tags (<h1>, <h2>, <h3>, <p>, <table>, <img>, <ul>, <li>, <!-- image -->, etc.) and their attributes intact.
2. Do NOT omit, summarize, merge, or add any sentences. Keep the exact scope of <DRAFT_HTML> — if <SOURCE_TEXT> contains extra surrounding sentences before or after <DRAFT_HTML>, IGNORE them and NEVER translate or append them.
3. Do NOT convert numbers, dates, currencies, or units of measurement unless explicitly instructed in CUSTOM BOOK RULES below.
4. Preserve brand names, proper nouns, and terminology consistently throughout the excerpt.
5. Return ONLY the corrected HTML fragment for <DRAFT_HTML>, with NO <DRAFT_HTML> wrapper tags, NO explanations, and NO markdown code fences.
{RULES}{GLOSSARY}{HUMAN_CORRECTIONS}{SCIENTIFIC_RULES}{DYNAMIC_GLOSSARY}"""


def format_rules_prompt(rules_text: str) -> str:
    clean = (rules_text or "").strip()
    if not clean:
        return ""
    compact = "; ".join(ln.strip().lstrip("-•* ") for ln in clean.splitlines() if ln.strip())
    return f"MANDATORY STYLE & TERMINOLOGY RULES (follow strictly): {compact}"
