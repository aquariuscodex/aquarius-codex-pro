"""Backward-compatibility re-exports for aquarius_translator thin CLI entrypoint."""
import base64
import difflib
import hashlib
import sqlite3
import html as html_lib
import unicodedata
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
import http.client
import socket
import urllib.request
import urllib.error
import urllib.parse
import smtplib
import ssl
import traceback
import uuid
import zipfile
import posixpath
from urllib.parse import unquote
from datetime import datetime, timezone
from email.message import EmailMessage
from collections import Counter
import warnings
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
import logging
logging.getLogger("pypdf").setLevel(logging.ERROR)


from acx_core.config import AuditReport, BookProfile, ChunkArtifact, EngineSpec, Preset, RunConfig  # noqa: E402
from acx_core.logger import (  # noqa: E402
    TeeLogger as _CoreTeeLogger,
    cleanup_old_logs,
    emit_progress,
    mask_secrets,
)
from acx_core.paths import (  # noqa: E402
    APP_DIR,
    BACKUP_DIR,
    CACHE_DIR,
    GLOSSARY_DIR,
    LOGS_DIR,
    PDF_OUT_DIR,
    compute_page_sha256,
    page_cache_path,
)
from acx_core.state import (  # noqa: E402
    _PROGRESS_LOCK,
    compute_file_fingerprint,
    find_chunk_html,
    load_progress,
    save_progress,
    validate_source_file_lock,
)
from acx_core.shared.latex import (  # noqa: E402
    _ARRAY_BLOCK_RE,
    _BR,
    _DISPLAY_MATH_RE,
    _INLINE_DOLLAR_RE,
    _INLINE_PAREN_RE,
    _JSON_LATEX_ESC_RE,
    _LATEX_CTRL_FIX,
    _LATEX_CTRL_RES,
    _LATEX_EATEN_TAIL_RES,
    _LATEX_INLINE_NL_NU_RE,
    _LTX_BARE_RE,
    _LTX_BARE_SYM_RE,
    _LTX_DROP,
    _LTX_FUNCS,
    _LTX_SKIP_TAGS_RE,
    _LTX_SPAN_RE,
    _LTX_SYMBOLS,
    _MATH_SPAN_RE,
    _NUM_DOLLAR_RE,
    _RAW_LATEX_RE,
    _SUB,
    _SUP,
    _escape_latex_in_json_text,
    _is_valid_inline_math,
    _ltx_script,
    _ltx_wrap,
    _protect_latex_tokens,
    _restore_latex_tokens,
    count_raw_latex,
    display_math_arrays_to_tables,
    latex_to_readable_html,
    latex_to_unicode,
    merge_split_display_math,
    repair_latex_control_chars,
    strip_numeric_dollar_math,
)
from acx_core.llm.prompts import (  # noqa: E402
    DEFAULT_PROMPT_TEMPLATE,
    DEFAULT_RULES_TEMPLATE,
    SCIENTIFIC_DRAFT_PROMPT,
    SCIENTIFIC_GLOSSARY_NOTE,
    format_rules_prompt,
)
from acx_core.llm.router import (  # noqa: E402
    _COOLDOWN_LOCK,
    _DEAD_API_KEYS,
    _DEAD_KEY_HASHES,
    _DEAD_MODELS,
    _ENGINE_EWMA_SEC,
    _ENGINE_IN_FLIGHT,
    _ENGINE_TIMEOUT_STREAK,
    _MODEL_COOLDOWN_FILE,
    _MODEL_COOLDOWN_UNTIL,
    _MODEL_REJECT_STREAK,
    _QUOTA_STATE_FILE,
    _clear_model_cooldown_state,
    _dedupe_engines,
    _eng_sig,
    _has_valid_api_key,
    _is_engine_cooling,
    _is_google_translate_engine,
    _key_hash,
    _load_model_cooldown_state,
    _load_quota_state,
    _mark_model_cooldown,
    _mark_model_dead,
    _mark_provider_dead,
    _order_draft_chain_by_cooldown,
    _order_engines_by_health,
    _remember_quota_exhausted,
    _save_model_cooldown_state,
    _supervisor_acquire,
    _supervisor_record_success,
    _supervisor_record_timeout,
    _supervisor_release,
    is_fatal_auth_or_billing_error,
    is_hard_quota_exhausted,
    is_model_not_found_error,
    is_rate_limit_error,
    wait_for_rate_limit,
)
from acx_core.llm.client import (  # noqa: E402
    _ORIG_URLOPEN,
    _RPM_KEY_LOCKS,
    _RPM_LAST_TS,
    _RPM_META_LOCK,
    _SafeResponse,
    _StreamLoopAborted,
    _acquire_rpm_slot,
    _apply_llm_controls,
    _detect_tail_ngram_loop,
    _extract_choice_text,
    _is_transient_conn_error,
    _parse_chat_json_body,
    _read_sse_chat_response,
    configure_client,
    safe_chat_completion,
    safe_urlopen,
)
from acx_core.llm.google_client import (  # noqa: E402
    _GCT_ALLOW,
    _GCT_KEY,
    _GCT_LIMIT,
    _GCT_LOCK,
    _GCT_PROBE_EVERY_S,
    _GCT_STATE,
    _GCT_URL,
    _GCT_USAGE_FILE,
    _GT_429_DELAYS,
    _GT_COOLDOWN_FILE,
    _GT_COOLDOWN_STEPS,
    _GT_FIRST_WAITS,
    _GT_GENTLE_GAP_S,
    _GT_GET_BATCH,
    _GT_LONG_WAITS,
    _GT_MIN_SPLIT,
    _GT_POST_BATCH,
    _GT_POST_OK,
    _GT_STATE,
    _GT_STATE_LOCK,
    _GT_URL,
    _GTRateLimited,
    _gct_fallback,
    _gct_month,
    _gct_save_usage,
    _gct_translate,
    _google_translate_segment,
    _gt_cooldown_remaining,
    _gt_current_waits,
    _gt_load_cooldown,
    _gt_on_blocked,
    _gt_on_rate_limited,
    _gt_on_success,
    _gt_pace,
    _gt_parse,
    _gt_request_get,
    _gt_request_post,
    _gt_save_cooldown,
    _gt_split_half,
    configure_google_client,
    gct_available,
    gct_load_usage,
    translate_text_google_free as _core_translate_text_google_free,
)
from acx_core.shared.html_utils import (  # noqa: E402
    _ZW_CHARS_RE as _QG_ZW_RE,
    _clean_toc_title,
    extract_visible_body_soup,
    extract_visible_body_text,
    strip_zero_width_text as _qg_vis_text,
)
from acx_core.extractors.pdf_splitter import (  # noqa: E402
    _PDF_SLICE_STRIP_KEYS,
    _compress_pdf_writer_objects,
    compute_pdf_page_hash,
    load_page_cache,
    save_page_cache,
    write_clean_pdf_slice,
)
from acx_core.extractors.pypdf_fallback import (  # noqa: E402
    _SCRIPT_MAP_CACHE,
    _SCRIPT_SUB,
    _SCRIPT_SUP,
    _script_run,
    extract_chunk_scene_break_ratios as _core_extract_chunk_scene_break_ratios,
    inject_scene_breaks as _core_inject_scene_breaks,
    page_script_tokens,
    pdf_script_map,
    restore_scripts_in_text,
)
from acx_core.extractors.epub_reader import (  # noqa: E402
    _FN_HREF_RE,
    _FN_SUP,
    _epub_normalize_footnotes,
    _extract_epub_toc,
    _find_epub_opf_path,
    _zip_lookup,
    extract_epub_sample_text,
    parse_epub_book,
)
from acx_core.extractors.media_extractor import (  # noqa: E402
    _CAPTION_PREFIX_RE,
    _NON_VISION_ENGINES,
    _TEXT_ONLY_MODEL_HINTS,
    _call_vision_caption_one,
    _encode_image_for_vision,
    _extract_surrounding_context,
    _figure_has_original_caption,
    _is_likely_vision_engine,
    build_vision_engine_chain,
    extract_pdf_images,
    extract_vector_figures,
)
from acx_core.extractors.vision_audit import (  # noqa: E402
    _AUDIT_ANY_RE,
    _AUDIT_KIND_PL,
    _AUDIT_KINDS,
    _AUDIT_LINE_RE,
    _AUDIT_PAGE_TYPES,
    _AUDIT_PROFILE_VERSION,
    _AUDIT_PROMPT,
    _FORMULA_VISION_CHAIN,
    _LOST_FORMULA_RE,
    _VISION_MD_CACHE,
    _ZW_SIG_RE,
    _audit_call_batch,
    _audit_parse,
    _audit_render_pages,
    _audit_sample_pages,
    _find_paraphrased_repeat,
    _vision_block_sig,
    _vision_blocks_match,
    _vision_collapse_loops,
    _vision_strip_structure_arrays,
    _vision_trim_self_repeat,
    remove_paraphrased_repeats_html,
    vision_book_audit,
    vision_translate_pdf_pages as _core_vision_translate_pdf_pages,
)
from acx_core.extractors.docling_reader import (  # noqa: E402
    _DOCLING_LOCK,
    _DOCLING_STATE,
    _docling_pics_cache_path as _core_docling_pics_cache_path,
    _docling_state_load,
    _docling_state_path,
    _docling_state_save,
    load_docling_pics as _core_load_docling_pics,
)
from acx_core.shared.html_utils import (  # noqa: E402
    _NORM_KEEP_RE,
    _ORDINAL_MAP,
    _are_distinct_numbered_or_titled_items,
    _extract_ordinal_num,
    _heading_match_score,
    _normalize_text,
    _strip_existing_toc_number,
    _strip_leading_chapter_num,
    _strip_running_header_digits,
)
from acx_core.quality.response_guard import (  # noqa: E402
    _ACX_WM_INLINE_RE,
    _SPURIOUS_LATEX_QUOTE_RE,
    _extract_json_outputs_robust,
    _passes_language_guard,
    _salvage_json_output,
    _unwrap_llm_json_response,
    clean_spurious_latex_quotes as _core_clean_spurious_latex_quotes,
    has_repetition_loop,
    strip_aquarius_artifacts_html,
)
from acx_core.quality.text_cleaner import (  # noqa: E402
    _ENUM_PREFIX_RE,
    _FOOTNOTE_HINT_RE,
    _LIST_MARK_RE,
    _MONTH_YEAR_WORDS,
    _NOTE_NUM_RE,
    _RH_AFTER_RE,
    _RH_BEFORE_RE,
    _RH_PHRASE,
    _RH_STOP,
    _RH_UP,
    _SENT_END_CHARS,
    _SENT_END_RE,
    _SRC_COPYRIGHT_FOOTER_RE,
    _WALL_SPLIT_RE,
    _ZW_ANY_RE,
    _drop_leading_chars,
    _is_copyright_footer_line,
    _is_footnote_block,
    _rh_ok_phrase,
    _sent_similar,
    _sentence_spans,
    _strip_trailing_page_numbers,
    _text_ends_sentence,
    _text_starts_lowercase,
    _unwrap_single_item_quote_lists,
    _word_swaps,
    dedupe_boundary_sentences,
    deduplicate_adjacent_paragraphs,
    fix_literal_newlines,
    split_prose_walls,
    strip_inline_running_headers,
    strip_repeating_copyright_footers_md,
)
from acx_core.quality.quality_gate import (  # noqa: E402
    _QG_ADDR_CODE_RE,
    _QG_ADDR_COUNTRY_RE,
    _QG_ADDR_TITLE_RE,
    _QG_ARTIFACT_HTML_RE,
    _QG_CAMEL_WHITELIST,
    _QG_GLUED_CAMEL_RE,
    _QG_NAME_JOIN_RE,
    _QG_PT_UNIQUE_MARKERS,
    _QG_UNTRANSLATED_LABELS_RE,
    _qg_audit_single_chunk,
    _qg_check_block_lang,
    _qg_check_language_by_paragraphs,
    _qg_check_sentence_continuity,
    _qg_check_toc_missing,
    _qg_continues_into_formula,
    _qg_detect_duplicate_blocks,
    _qg_extract_chapter_num,
    _qg_is_name_cell,
    _qg_looks_like_address_list,
    _qg_name_list_tables,
    _qg_severity_score,
    _qg_title_in_source,
    _qg_try_instant_dedupe_file,
)
from acx_core.builders.html_builder import (  # noqa: E402
    APPENDIX_TITLES,
    COLOPHON_TEXTS,
    RTL_LANGUAGES,
    _convert_chem_mhchem,
    _encode_zero_width,
    _latex_to_native_html,
    _preprocess_latex_for_render,
    build_colophon_html,
    build_glossary_appendix_html,
    inject_html_print_watermark,
    inject_zero_width_fingerprint,
    render_latex_math_in_html,
)
from acx_core.builders.toc_builder import (  # noqa: E402
    _CHAPTER_WORD_NUM_RE,
    _FRONT_MATTER_RE,
    _INDEX_TOC_ALIAS_RE,
    _INLINE_CHAP_RE,
    _ORIG_CHAPTER_LINE_RE,
    _OWN_NUM_RE,
    _ROMAN_HEAD_RE,
    _SRC_HEADS_CACHE,
    _TOC_CHAPTER_NUM_RE,
    _TOC_HEADER_RE,
    _add_heading_class,
    _capitalize_toc_title,
    _is_toc_entry_line,
    _orig_line_number,
    _own_chapter_num,
    _page_top_numbers,
    _render_toc_nav_html,
    _roman_to_int,
    _titles_have_own_numbers,
    _toc_entry_chapter_num,
    _upper_ratio,
    apply_toc_numbering,
    build_fallback_toc_from_html as _core_build_fallback_toc_from_html,
    build_html_toc,
)
from acx_core.builders.toc_sync import (  # noqa: E402
    _toc_expected_chapter_num,
    _try_split_glued_heading_p,
    enforce_global_toc_monotonic,
    strip_duplicate_toc_from_html,
    sync_headings_with_toc,
)
from acx_core.builders.epub_builder import (  # noqa: E402
    _split_epub_chapters,
    _to_xhtml_safe,
    export_html_to_epub,
)
from acx_core.builders.pdf_builder import (  # noqa: E402
    _pdf_open_with_bookmarks_panel,
    _prepare_print_clean_html,
    _prepare_watermark_logo_b64,
    _resolve_annot_target_page,
    apply_custom_cover,
    apply_pdf_invisible_signature,
    apply_pdf_logo_watermark,
    apply_pdf_visible_footer,
    compress_pdf_images,
    export_html_to_pdf,
    inject_pdf_bookmarks,
    is_aquarius_output_pdf,
)
from acx_core.shared.lang_detect import (  # noqa: E402
    _CITATION_SIGNAL_RES,
    _CONT_END_EXT_RE,
    _LANG_STOPWORDS,
    _LANG_TO_SCRIPT_CODE,
    _LETTER_ANY_RE,
    _SCRIPT_CHAR_RES,
    _SENT_END_EXT_RE,
    _is_bibliography_block,
    _is_citation_text,
    detect_dominant_script,
    detect_text_script_share,
    get_length_thresholds,
    get_script_profile,
)
from acx_core.shared.glossary import (  # noqa: E402
    _GLOSSARY_IO_LOCK,
    _entry_dedupe_key,
    _merge_entry_lists,
    _parse_glossary_txt_line,
    _parse_json_glossary_file,
    get_glossary_editor_path,
    get_glossary_json_path,
    load_glossary_dict,
    load_glossary_entries,
    merge_ai_glossary_updates,
    save_glossary_dict,
    save_glossary_entries,
)
from acx_core.shared.sqlite_store import TerminologyVersionStore  # noqa: E402

# write_clean_pdf_slice, _compress_pdf_writer_objects, _PDF_SLICE_STRIP_KEYS imported from acx_core.extractors.pdf_splitter above.

try:
    import pypdfium2 as pdfium
except ImportError:
    print("[!] BŁĄD: Brak pypdfium2. Zainstaluj: pip install pypdfium2 pillow")
    sys.exit(1)

try:
    import markdown
except ImportError:
    print("[!] BŁĄD: Brak markdown. Zainstaluj: pip install markdown")
    sys.exit(1)


from acx_core import runtime  # noqa: E402
from acx_core.runtime import (  # noqa: E402
    AI_IMAGE_CAPTIONING,
    AI_TEMPERATURE,
    BOOK_KIND,
    CAREFUL_FILTERS,
    CLOUD_STREAM_IDLE_TIMEOUT,
    DISABLE_REASONING,
    DYNAMIC_GLOSSARY_AI,
    FINGERPRINT_TAG,
    FIX_DEDUPE,
    FIX_SCRIPTS,
    FIX_SPURIOUS_LATEX,
    FIX_STRIP_HEADERS,
    FIX_TOC,
    FOOTER_OPACITY,
    FOOTER_TEXT,
    GENERATOR_TAG,
    LOCAL_GT_DRAFT,
    NUMBER_TOC,
    PRESERVE_SCENE_BREAKS,
    PROOFREAD_ONLY,
    QUALITY_GATE_ENABLED,
    QUALITY_GATE_MAX_PASSES,
    REBUILD_HEAL,
    REBUILD_TRANSLATE_TOC,
    RUN_PROFILE,
    SCIENTIFIC_MODE,
    SHOW_IMAGE_DEBUG_CAPTIONS,
    TERM_GUARDIAN_ENABLED,
    USE_STREAMING,
    VISION_AUDIT,
    VISION_AUDIT_CONFIRM,
    VISION_AUDIT_CONFIRM_TIMEOUT,
    WATERMARK_EVERY_N_PAGES,
    WATERMARK_OPACITY,
    _TOC_NUMBERS_FROM_ORIGINAL,
    _escape_standalone_ordinals,
    _is_local_reasoning_model,
    _markdown_to_html,
    _parse_cloud_slots_from_env,
    _parse_engine_chain_env,
    clean_spurious_latex_quotes,
    detect_doctranslate_prompt_flag,
    detect_doctranslate_temp_flag,
    detect_doctranslate_thinking_args,
    run_logged_subprocess,
    sanitize_filename_part,
    sync_runtime_clients,
)
from acx_core.i18n_logs import (  # noqa: E402
    LANGUAGES,
    TeeLogger,
    _LIVE_LOG_RULES,
    _localize_live_log_text,
    print_progress_status,
    select_target_language,
)
from acx_core.notifications import (  # noqa: E402
    _send_via_smtp,
    custom_excepthook,
    install_excepthook,
    send_email_notification,
)
from acx_core.shared.terminology_runtime import (  # noqa: E402
    TerminologyHotReloader,
    _AsyncGuardian,
    _GUARDIAN_ASYNC,
    _GUARDIAN_OFFLINE,
    _match_case_replacement,
    _read_clean_text_file,
    _replace_terms_in_html_text,
    _short_sha,
    apply_glossary_to_existing_chunks,
    ensure_glossary_workspace,
    extract_ai_glossary_updates_from_response,
    filter_glossary_for_text,
    find_local_guardian_engine,
    format_glossary_prompt,
    format_human_corrections_prompt,
    run_local_terminology_guardian,
)
from acx_core.shared.glossary_scanner import (  # noqa: E402
    _call_llm_extract_terms,
    auto_update_glossary_from_text,
    scan_book_for_glossary,
)
from acx_core.extractors.docling_reader import (  # noqa: E402
    _assign_images_to_slots_by_page,
    _cached_pdf_reader,
    _docling_prefetch,
    _docling_prefetch_pending,
    _img_page_from_name,
    _realign_split_paragraphs,
    _rh_fuzzy_in,
    detect_printed_toc_pages,
    detect_running_headers,
    extract_chunk_scene_break_ratios,
    extract_pages_raw_text,
    extract_pdf_markdown_docling,
    inject_scene_breaks,
    is_index_text,
)
from acx_core.extractors.layout_cleaner import (  # noqa: E402
    _block_ends_sentence,
    _fix_dangling_open_quotes,
    _heal_split_paragraphs_soup,
    _is_dialog_list_item_md,
    _is_letter_sig_or_dateline,
    _is_running_header_element,
    _is_running_header_element_raw,
    _merge_restarted_pair,
    _merge_restarted_paragraphs_soup,
    _normalize_dialogue_lists_file,
    _normalize_dialogue_lists_html,
    _p_word_stems,
    _replace_image_placeholders_with_slots,
    _snap_excerpt_end,
    _snap_excerpt_start,
    _strip_inline_running_headers_from_soup,
    _trim_block_boundary_overlap,
    clean_and_convert_chunk,
    fix_toc_title_term_misspellings,
    heal_split_paragraphs_html,
    heal_split_paragraphs_md,
    merge_restarted_paragraphs_across_sections,
)
from acx_core.extractors.image_layout import (  # noqa: E402
    _clean_photo_ocr_noise,
    _compute_image_sig,
    _is_duplicate_visual_sig,
    _shift_tolerant_corr16,
    generate_ai_image_captions_for_sections,
    relocate_html_images,
)
from acx_core.builders import toc_extract as _toc_extract  # noqa: E402
from acx_core.builders.toc_extract import (  # noqa: E402
    _TEXT_TOC_PAGES,
    _extract_pdfium_toc,
    _extract_pypdf_toc,
    _filter_toc_running_header_entries,
    _is_bare_roman_or_num,
    _is_meaningful_title,
    _running_header_pages,
    _toc_engine_key,
    _translate_toc_batch,
    detect_original_chapter_numbers,
    extract_and_translate_toc,
    extract_source_book_title,
    extract_text_toc_via_llm,
    translate_book_title,
    translate_toc_titles,
    validate_pdf_toc_pages,
)
from acx_core.builders.toc_repair import (  # noqa: E402
    _clip_txt,
    _count_printed_toc_entries,
    _draft_is_runaway,
    _heading_chapter_num,
    _html_blocks,
    _is_title_fragment,
    _relocate_toc_pages_by_text,
    _title_fragments_after,
    _toc_pages_clustered,
    audit_and_repair_toc,
    fill_toc_gaps_from_numbered_headings,
    fix_toc_page_clusters,
    merge_split_numbered_headings,
    relocate_stacked_toc_headings,
    repair_missing_chapter_headings,
    scan_source_chapter_starts,
    source_chapter_heads,
)
from acx_core.builders.html_postprocess import (  # noqa: E402
    _chapter_head_key,
    _printed_page_offsets,
    _vis,
    _wall_balanced,
    _wall_kind,
    _wall_text,
    build_fallback_toc_from_html,
    drop_repeated_captions,
    link_list_of_illustrations,
    link_page_references,
    merge_chapter_heading_fragments,
    rejoin_sentences_split_by_figures,
    relocate_inline_footnotes,
    split_wall_paragraphs,
    strip_repeated_chapter_headings,
    unify_structural_labels,
)
from acx_core.llm.workers import (  # noqa: E402
    _DOCLING_MD_CACHE,
    prepare_epub_chunk_html_no_translate,
    prepare_pdf_chunk_html_no_translate,
    reflow_pdf_source_text,
    translate_chunk_fallback_llm,
    translate_epub_chunk_llm,
    translate_text_google_free,
    vision_translate_pdf_pages,
)
from acx_core.llm.proofreader import (  # noqa: E402
    _trim_to_sentence_boundary,
    proofread_html_chunk,
)
from acx_core.builders.html_builder import (  # noqa: E402
    BOOK_BODY_FONT_CSS,
    BOOK_FONT_KEY,
    BOOK_FONT_SIZE_PT,
    BOOK_HEADING_BOLD,
    BOOK_HEADING_FONT_CSS,
    BOOK_HEADING_SIZE_PT,
    BOOK_HEADING_UNDERLINE,
    _lang_body_font_css,
    emit_attempt_warning,
    init_ui_log_strings,
    t_log,
)
from acx_core.builders.epub_builder import mark_chapter_starts  # noqa: E402
from acx_core.extractors.docling_reader import load_docling_pics as _core_load_docling_pics  # noqa: E402
from acx_core.quality.quality_gate import _should_skip_same_local_proofread  # noqa: E402
from acx_core.quality.healer import run_quality_gate_and_heal  # noqa: E402


def load_docling_pics(chunk_pdf_path: str, scientific_mode: bool | None = None) -> list[dict] | None:
    sci = runtime.SCIENTIFIC_MODE if scientific_mode is None else bool(scientific_mode)
    return _core_load_docling_pics(chunk_pdf_path, scientific_mode=sci)

__all__ = ['AI_IMAGE_CAPTIONING', 'AI_TEMPERATURE', 'APPENDIX_TITLES', 'APP_DIR', 'AuditReport', 'BACKUP_DIR', 'BOOK_BODY_FONT_CSS', 'BOOK_FONT_KEY', 'BOOK_FONT_SIZE_PT', 'BOOK_HEADING_BOLD', 'BOOK_HEADING_FONT_CSS', 'BOOK_HEADING_SIZE_PT', 'BOOK_HEADING_UNDERLINE', 'BOOK_KIND', 'BeautifulSoup', 'BookProfile', 'CACHE_DIR', 'CAREFUL_FILTERS', 'CLOUD_STREAM_IDLE_TIMEOUT', 'COLOPHON_TEXTS', 'ChunkArtifact', 'Counter', 'DEFAULT_PROMPT_TEMPLATE', 'DEFAULT_RULES_TEMPLATE', 'DISABLE_REASONING', 'DYNAMIC_GLOSSARY_AI', 'EmailMessage', 'EngineSpec', 'FINGERPRINT_TAG', 'FIX_DEDUPE', 'FIX_SCRIPTS', 'FIX_SPURIOUS_LATEX', 'FIX_STRIP_HEADERS', 'FIX_TOC', 'FOOTER_OPACITY', 'FOOTER_TEXT', 'GENERATOR_TAG', 'GLOSSARY_DIR', 'LANGUAGES', 'LOCAL_GT_DRAFT', 'LOGS_DIR', 'NUMBER_TOC', 'NameObject', 'PDF_OUT_DIR', 'PRESERVE_SCENE_BREAKS', 'PROOFREAD_ONLY', 'PdfReader', 'PdfWriter', 'Preset', 'QUALITY_GATE_ENABLED', 'QUALITY_GATE_MAX_PASSES', 'REBUILD_HEAL', 'REBUILD_TRANSLATE_TOC', 'RTL_LANGUAGES', 'RUN_PROFILE', 'RunConfig', 'SCIENTIFIC_DRAFT_PROMPT', 'SCIENTIFIC_GLOSSARY_NOTE', 'SCIENTIFIC_MODE', 'SHOW_IMAGE_DEBUG_CAPTIONS', 'TERM_GUARDIAN_ENABLED', 'TeeLogger', 'TerminologyHotReloader', 'TerminologyVersionStore', 'ThreadPoolExecutor', 'USE_STREAMING', 'VISION_AUDIT', 'VISION_AUDIT_CONFIRM', 'VISION_AUDIT_CONFIRM_TIMEOUT', 'WATERMARK_EVERY_N_PAGES', 'WATERMARK_OPACITY', 'XMLParsedAsHTMLWarning', '_ACX_WM_INLINE_RE', '_ARRAY_BLOCK_RE', '_AUDIT_ANY_RE', '_AUDIT_KINDS', '_AUDIT_KIND_PL', '_AUDIT_LINE_RE', '_AUDIT_PAGE_TYPES', '_AUDIT_PROFILE_VERSION', '_AUDIT_PROMPT', '_AsyncGuardian', '_BR', '_CAPTION_PREFIX_RE', '_CHAPTER_WORD_NUM_RE', '_CITATION_SIGNAL_RES', '_CONT_END_EXT_RE', '_COOLDOWN_LOCK', '_CoreTeeLogger', '_DEAD_API_KEYS', '_DEAD_KEY_HASHES', '_DEAD_MODELS', '_DISPLAY_MATH_RE', '_DOCLING_LOCK', '_DOCLING_MD_CACHE', '_DOCLING_STATE', '_ENGINE_EWMA_SEC', '_ENGINE_IN_FLIGHT', '_ENGINE_TIMEOUT_STREAK', '_ENUM_PREFIX_RE', '_FN_HREF_RE', '_FN_SUP', '_FOOTNOTE_HINT_RE', '_FORMULA_VISION_CHAIN', '_FRONT_MATTER_RE', '_GCT_ALLOW', '_GCT_KEY', '_GCT_LIMIT', '_GCT_LOCK', '_GCT_PROBE_EVERY_S', '_GCT_STATE', '_GCT_URL', '_GCT_USAGE_FILE', '_GLOSSARY_IO_LOCK', '_GTRateLimited', '_GT_429_DELAYS', '_GT_COOLDOWN_FILE', '_GT_COOLDOWN_STEPS', '_GT_FIRST_WAITS', '_GT_GENTLE_GAP_S', '_GT_GET_BATCH', '_GT_LONG_WAITS', '_GT_MIN_SPLIT', '_GT_POST_BATCH', '_GT_POST_OK', '_GT_STATE', '_GT_STATE_LOCK', '_GT_URL', '_GUARDIAN_ASYNC', '_GUARDIAN_OFFLINE', '_INDEX_TOC_ALIAS_RE', '_INLINE_CHAP_RE', '_INLINE_DOLLAR_RE', '_INLINE_PAREN_RE', '_JSON_LATEX_ESC_RE', '_LANG_STOPWORDS', '_LANG_TO_SCRIPT_CODE', '_LATEX_CTRL_FIX', '_LATEX_CTRL_RES', '_LATEX_EATEN_TAIL_RES', '_LATEX_INLINE_NL_NU_RE', '_LETTER_ANY_RE', '_LIST_MARK_RE', '_LIVE_LOG_RULES', '_LOST_FORMULA_RE', '_LTX_BARE_RE', '_LTX_BARE_SYM_RE', '_LTX_DROP', '_LTX_FUNCS', '_LTX_SKIP_TAGS_RE', '_LTX_SPAN_RE', '_LTX_SYMBOLS', '_MATH_SPAN_RE', '_MODEL_COOLDOWN_FILE', '_MODEL_COOLDOWN_UNTIL', '_MODEL_REJECT_STREAK', '_MONTH_YEAR_WORDS', '_NON_VISION_ENGINES', '_NORM_KEEP_RE', '_NOTE_NUM_RE', '_NUM_DOLLAR_RE', '_ORDINAL_MAP', '_ORIG_CHAPTER_LINE_RE', '_ORIG_URLOPEN', '_OWN_NUM_RE', '_PDF_SLICE_STRIP_KEYS', '_PROGRESS_LOCK', '_QG_ADDR_CODE_RE', '_QG_ADDR_COUNTRY_RE', '_QG_ADDR_TITLE_RE', '_QG_ARTIFACT_HTML_RE', '_QG_CAMEL_WHITELIST', '_QG_GLUED_CAMEL_RE', '_QG_NAME_JOIN_RE', '_QG_PT_UNIQUE_MARKERS', '_QG_UNTRANSLATED_LABELS_RE', '_QG_ZW_RE', '_QUOTA_STATE_FILE', '_RAW_LATEX_RE', '_RH_AFTER_RE', '_RH_BEFORE_RE', '_RH_PHRASE', '_RH_STOP', '_RH_UP', '_ROMAN_HEAD_RE', '_RPM_KEY_LOCKS', '_RPM_LAST_TS', '_RPM_META_LOCK', '_SCRIPT_CHAR_RES', '_SCRIPT_MAP_CACHE', '_SCRIPT_SUB', '_SCRIPT_SUP', '_SENT_END_CHARS', '_SENT_END_EXT_RE', '_SENT_END_RE', '_SPURIOUS_LATEX_QUOTE_RE', '_SRC_COPYRIGHT_FOOTER_RE', '_SRC_HEADS_CACHE', '_SUB', '_SUP', '_SafeResponse', '_StreamLoopAborted', '_TEXT_ONLY_MODEL_HINTS', '_TEXT_TOC_PAGES', '_TOC_CHAPTER_NUM_RE', '_TOC_HEADER_RE', '_TOC_NUMBERS_FROM_ORIGINAL', '_VISION_MD_CACHE', '_WALL_SPLIT_RE', '_ZW_ANY_RE', '_ZW_SIG_RE', '_acquire_rpm_slot', '_add_heading_class', '_apply_llm_controls', '_are_distinct_numbered_or_titled_items', '_assign_images_to_slots_by_page', '_audit_call_batch', '_audit_parse', '_audit_render_pages', '_audit_sample_pages', '_block_ends_sentence', '_cached_pdf_reader', '_call_llm_extract_terms', '_call_vision_caption_one', '_capitalize_toc_title', '_chapter_head_key', '_clean_photo_ocr_noise', '_clean_toc_title', '_clear_model_cooldown_state', '_clip_txt', '_compress_pdf_writer_objects', '_compute_image_sig', '_convert_chem_mhchem', '_core_build_fallback_toc_from_html', '_core_clean_spurious_latex_quotes', '_core_docling_pics_cache_path', '_core_extract_chunk_scene_break_ratios', '_core_inject_scene_breaks', '_core_load_docling_pics', '_core_translate_text_google_free', '_core_vision_translate_pdf_pages', '_count_printed_toc_entries', '_dedupe_engines', '_detect_tail_ngram_loop', '_docling_prefetch', '_docling_prefetch_pending', '_docling_state_load', '_docling_state_path', '_docling_state_save', '_draft_is_runaway', '_drop_leading_chars', '_encode_image_for_vision', '_encode_zero_width', '_eng_sig', '_entry_dedupe_key', '_epub_normalize_footnotes', '_escape_latex_in_json_text', '_escape_standalone_ordinals', '_extract_choice_text', '_extract_epub_toc', '_extract_json_outputs_robust', '_extract_ordinal_num', '_extract_pdfium_toc', '_extract_pypdf_toc', '_extract_surrounding_context', '_figure_has_original_caption', '_filter_toc_running_header_entries', '_find_epub_opf_path', '_find_paraphrased_repeat', '_fix_dangling_open_quotes', '_gct_fallback', '_gct_month', '_gct_save_usage', '_gct_translate', '_google_translate_segment', '_gt_cooldown_remaining', '_gt_current_waits', '_gt_load_cooldown', '_gt_on_blocked', '_gt_on_rate_limited', '_gt_on_success', '_gt_pace', '_gt_parse', '_gt_request_get', '_gt_request_post', '_gt_save_cooldown', '_gt_split_half', '_has_valid_api_key', '_heading_chapter_num', '_heading_match_score', '_heal_split_paragraphs_soup', '_html_blocks', '_img_page_from_name', '_is_bare_roman_or_num', '_is_bibliography_block', '_is_citation_text', '_is_copyright_footer_line', '_is_dialog_list_item_md', '_is_duplicate_visual_sig', '_is_engine_cooling', '_is_footnote_block', '_is_google_translate_engine', '_is_letter_sig_or_dateline', '_is_likely_vision_engine', '_is_local_reasoning_model', '_is_meaningful_title', '_is_running_header_element', '_is_running_header_element_raw', '_is_title_fragment', '_is_toc_entry_line', '_is_transient_conn_error', '_is_valid_inline_math', '_key_hash', '_lang_body_font_css', '_latex_to_native_html', '_load_model_cooldown_state', '_load_quota_state', '_localize_live_log_text', '_ltx_script', '_ltx_wrap', '_mark_model_cooldown', '_mark_model_dead', '_mark_provider_dead', '_markdown_to_html', '_match_case_replacement', '_merge_entry_lists', '_merge_restarted_pair', '_merge_restarted_paragraphs_soup', '_normalize_dialogue_lists_file', '_normalize_dialogue_lists_html', '_normalize_text', '_order_draft_chain_by_cooldown', '_order_engines_by_health', '_orig_line_number', '_own_chapter_num', '_p_word_stems', '_page_top_numbers', '_parse_chat_json_body', '_parse_cloud_slots_from_env', '_parse_engine_chain_env', '_parse_glossary_txt_line', '_parse_json_glossary_file', '_passes_language_guard', '_pdf_open_with_bookmarks_panel', '_prepare_print_clean_html', '_prepare_watermark_logo_b64', '_preprocess_latex_for_render', '_printed_page_offsets', '_protect_latex_tokens', '_qg_audit_single_chunk', '_qg_check_block_lang', '_qg_check_language_by_paragraphs', '_qg_check_sentence_continuity', '_qg_check_toc_missing', '_qg_continues_into_formula', '_qg_detect_duplicate_blocks', '_qg_extract_chapter_num', '_qg_is_name_cell', '_qg_looks_like_address_list', '_qg_name_list_tables', '_qg_severity_score', '_qg_title_in_source', '_qg_try_instant_dedupe_file', '_qg_vis_text', '_read_clean_text_file', '_read_sse_chat_response', '_realign_split_paragraphs', '_relocate_toc_pages_by_text', '_remember_quota_exhausted', '_render_toc_nav_html', '_replace_image_placeholders_with_slots', '_replace_terms_in_html_text', '_resolve_annot_target_page', '_restore_latex_tokens', '_rh_fuzzy_in', '_rh_ok_phrase', '_roman_to_int', '_running_header_pages', '_salvage_json_output', '_save_model_cooldown_state', '_script_run', '_send_via_smtp', '_sent_similar', '_sentence_spans', '_shift_tolerant_corr16', '_short_sha', '_should_skip_same_local_proofread', '_snap_excerpt_end', '_snap_excerpt_start', '_split_epub_chapters', '_strip_existing_toc_number', '_strip_inline_running_headers_from_soup', '_strip_leading_chapter_num', '_strip_running_header_digits', '_strip_trailing_page_numbers', '_supervisor_acquire', '_supervisor_record_success', '_supervisor_record_timeout', '_supervisor_release', '_text_ends_sentence', '_text_starts_lowercase', '_title_fragments_after', '_titles_have_own_numbers', '_to_xhtml_safe', '_toc_engine_key', '_toc_entry_chapter_num', '_toc_expected_chapter_num', '_toc_extract', '_toc_pages_clustered', '_translate_toc_batch', '_trim_block_boundary_overlap', '_trim_to_sentence_boundary', '_try_split_glued_heading_p', '_unwrap_llm_json_response', '_unwrap_single_item_quote_lists', '_upper_ratio', '_vis', '_vision_block_sig', '_vision_blocks_match', '_vision_collapse_loops', '_vision_strip_structure_arrays', '_vision_trim_self_repeat', '_wall_balanced', '_wall_kind', '_wall_text', '_word_swaps', '_zip_lookup', 'apply_custom_cover', 'apply_glossary_to_existing_chunks', 'apply_pdf_invisible_signature', 'apply_pdf_logo_watermark', 'apply_pdf_visible_footer', 'apply_toc_numbering', 'audit_and_repair_toc', 'auto_update_glossary_from_text', 'base64', 'build_colophon_html', 'build_fallback_toc_from_html', 'build_glossary_appendix_html', 'build_html_toc', 'build_vision_engine_chain', 'clean_and_convert_chunk', 'clean_spurious_latex_quotes', 'cleanup_old_logs', 'compress_pdf_images', 'compute_file_fingerprint', 'compute_page_sha256', 'compute_pdf_page_hash', 'configure_client', 'configure_google_client', 'count_raw_latex', 'custom_excepthook', 'datetime', 'dedupe_boundary_sentences', 'deduplicate_adjacent_paragraphs', 'detect_doctranslate_prompt_flag', 'detect_doctranslate_temp_flag', 'detect_doctranslate_thinking_args', 'detect_dominant_script', 'detect_original_chapter_numbers', 'detect_printed_toc_pages', 'detect_running_headers', 'detect_text_script_share', 'difflib', 'display_math_arrays_to_tables', 'drop_repeated_captions', 'emit_attempt_warning', 'emit_progress', 'enforce_global_toc_monotonic', 'ensure_glossary_workspace', 'export_html_to_epub', 'export_html_to_pdf', 'extract_ai_glossary_updates_from_response', 'extract_and_translate_toc', 'extract_chunk_scene_break_ratios', 'extract_epub_sample_text', 'extract_pages_raw_text', 'extract_pdf_images', 'extract_pdf_markdown_docling', 'extract_source_book_title', 'extract_text_toc_via_llm', 'extract_vector_figures', 'extract_visible_body_soup', 'extract_visible_body_text', 'fill_toc_gaps_from_numbered_headings', 'filter_glossary_for_text', 'find_chunk_html', 'find_local_guardian_engine', 'fix_literal_newlines', 'fix_toc_page_clusters', 'fix_toc_title_term_misspellings', 'format_glossary_prompt', 'format_human_corrections_prompt', 'format_rules_prompt', 'gct_available', 'gct_load_usage', 'generate_ai_image_captions_for_sections', 'get_glossary_editor_path', 'get_glossary_json_path', 'get_length_thresholds', 'get_script_profile', 'has_repetition_loop', 'hashlib', 'heal_split_paragraphs_html', 'heal_split_paragraphs_md', 'html_lib', 'http', 'init_ui_log_strings', 'inject_html_print_watermark', 'inject_pdf_bookmarks', 'inject_scene_breaks', 'inject_zero_width_fingerprint', 'install_excepthook', 'is_aquarius_output_pdf', 'is_fatal_auth_or_billing_error', 'is_hard_quota_exhausted', 'is_index_text', 'is_model_not_found_error', 'is_rate_limit_error', 'json', 'latex_to_readable_html', 'latex_to_unicode', 'link_list_of_illustrations', 'link_page_references', 'load_docling_pics', 'load_glossary_dict', 'load_glossary_entries', 'load_page_cache', 'load_progress', 'logging', 'mark_chapter_starts', 'markdown', 'mask_secrets', 'math', 'merge_ai_glossary_updates', 'merge_chapter_heading_fragments', 'merge_restarted_paragraphs_across_sections', 'merge_split_display_math', 'merge_split_numbered_headings', 'mimetypes', 'os', 'page_cache_path', 'page_script_tokens', 'parse_epub_book', 'pdf_script_map', 'pdfium', 'posixpath', 'prepare_epub_chunk_html_no_translate', 'prepare_pdf_chunk_html_no_translate', 'print_progress_status', 'proofread_html_chunk', 'queue', 're', 'reflow_pdf_source_text', 'rejoin_sentences_split_by_figures', 'relocate_html_images', 'relocate_inline_footnotes', 'relocate_stacked_toc_headings', 'remove_paraphrased_repeats_html', 'render_latex_math_in_html', 'repair_latex_control_chars', 'repair_missing_chapter_headings', 'restore_scripts_in_text', 'run_local_terminology_guardian', 'run_logged_subprocess', 'run_quality_gate_and_heal', 'runtime', 'safe_chat_completion', 'safe_urlopen', 'sanitize_filename_part', 'save_glossary_dict', 'save_glossary_entries', 'save_page_cache', 'save_progress', 'scan_book_for_glossary', 'scan_source_chapter_starts', 'select_target_language', 'send_email_notification', 'shutil', 'smtplib', 'socket', 'source_chapter_heads', 'split_prose_walls', 'split_wall_paragraphs', 'sqlite3', 'ssl', 'strip_aquarius_artifacts_html', 'strip_duplicate_toc_from_html', 'strip_inline_running_headers', 'strip_numeric_dollar_math', 'strip_repeated_chapter_headings', 'strip_repeating_copyright_footers_md', 'subprocess', 'sync_headings_with_toc', 'sync_runtime_clients', 'sys', 't_log', 'threading', 'time', 'timezone', 'traceback', 'translate_book_title', 'translate_chunk_fallback_llm', 'translate_epub_chunk_llm', 'translate_text_google_free', 'translate_toc_titles', 'unicodedata', 'unify_structural_labels', 'unquote', 'urllib', 'uuid', 'validate_pdf_toc_pages', 'validate_source_file_lock', 'vision_book_audit', 'vision_translate_pdf_pages', 'wait_for_rate_limit', 'warnings', 'write_clean_pdf_slice', 'zipfile']
