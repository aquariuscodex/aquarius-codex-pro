"""Typed data contracts (dataclasses) shared across the Aquarius Codex Pro v2.0 pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class EngineSpec:
    """Configuration for a single LLM / translation backend."""

    name: str
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.25
    timeout_s: int = 180
    is_local: bool = False
    is_google_translate: bool = False
    supports_vision: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EngineSpec:
        known = {
            "name", "base_url", "api_key", "model", "temperature",
            "timeout_s", "is_local", "is_google_translate", "supports_vision",
        }
        base = {k: data[k] for k in known if k in data}
        if "name" not in base:
            base["name"] = str(data.get("model") or data.get("provider") or "unknown")
        extra = {k: v for k, v in data.items() if k not in known and k != "extra"}
        if isinstance(data.get("extra"), dict):
            extra.update(data["extra"])
        return cls(**base, extra=extra)


@dataclass(slots=True)
class Preset:
    """Named profile (e.g. EKO / STD / PREM / LOCAL) bundling translation and proofreading cascades."""

    name: str
    translation_chain: list[EngineSpec] = field(default_factory=list)
    proofread_chain: list[EngineSpec] = field(default_factory=list)
    vision_chain: list[EngineSpec] = field(default_factory=list)
    description: str = ""


@dataclass(slots=True)
class BookProfile:
    """Vision / structural book profile detected before translation (stored in progress.json)."""

    book_type: str = "general"
    has_cover: bool = False
    has_imprint: bool = False
    has_printed_toc: bool = False
    has_formulas: bool = False
    has_figures: bool = False
    recommended_start_page: int = 1
    recommended_scientific_mode: bool = False
    recommended_toc_numbering: bool = True
    careful_filters: bool = False
    toc_pages: list[int] = field(default_factory=list)
    imprint_pages: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> BookProfile:
        if not isinstance(data, dict):
            return cls()
        allowed = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in allowed}
        return cls(**filtered)


@dataclass(slots=True)
class RunConfig:
    """Top-level configuration for a translation / rebuild pipeline run."""

    input_path: str
    target_lang: str = "pl"
    output_dir: str = ""
    chunk_size: int = 5
    start_page: int = 1
    scientific_mode: bool = False
    rebuild_only: bool = False
    rebuild_heal: bool = False
    proofread_only: bool = False
    enable_vision_audit: bool = True
    export_pdf: bool = True
    export_epub: bool = True
    preset: Preset | None = None


@dataclass(slots=True)
class ChunkArtifact:
    """Typed artifact representing a single translated/proofread book chunk."""

    chunk_idx: int
    page_start: int
    page_end: int
    chunk_pdf_path: str = ""
    html_path: str = ""
    src_text_len: int = 0
    out_text_len: int = 0
    engine_used: str = ""
    is_toc_stub: bool = False
    images: list[str] = field(default_factory=list)
    critical_issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AuditReport:
    """Typed summary emitted by Backup Analyzer or Quality Gate."""

    book_name: str
    target_lang: str = "pl"
    score: int = 100
    critical_count: int = 0
    warning_count: int = 0
    chunk_count: int = 0
    penalties: dict[str, int] = field(default_factory=dict)
    issues: list[dict[str, Any]] = field(default_factory=list)
