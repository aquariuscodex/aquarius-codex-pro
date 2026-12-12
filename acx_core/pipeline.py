"""Main 8-stage translation pipeline orchestrator for Aquarius Codex PRO v2.0."""
from __future__ import annotations

import os
import sys
from datetime import datetime

from acx_core.builders.html_builder import t_log
from acx_core.logger import emit_progress
from acx_core.notifications import send_email_notification
from acx_core.paths import APP_DIR
from acx_core.pipeline_stages.stage_assemble import run_stage_assemble
from acx_core.pipeline_stages.stage_export import run_stage_export
from acx_core.pipeline_stages.stage_prepare import run_stage_prepare
from acx_core.pipeline_stages.stage_setup import run_stage_setup
from acx_core.pipeline_stages.stage_translate import run_stage_translate


def main(argv: list[str] | None = None, script_dir: str | None = None) -> dict:
    """Run the full Aquarius Codex PRO CLI pipeline."""
    old_argv = None
    if argv is not None:
        old_argv = sys.argv
        sys.argv = list(argv)
    try:
        ctx: dict = {"script_dir": os.path.abspath(script_dir) if script_dir else APP_DIR}
        run_stage_setup(ctx)
        run_stage_prepare(ctx)
        run_stage_translate(ctx)
        if ctx.get("html_files"):
            run_stage_assemble(ctx)
            run_stage_export(ctx)
        else:
            base_name = ctx["base_name"]
            lang_upper = ctx["lang_upper"]
            log_file_path = ctx["log_file_path"]
            target_lang_name = ctx["target_lang_name"]
            print("UWAGA: Nie udało się przetłumaczyć żadnego fragmentu.")
            send_email_notification(
                subject=f"⚠️ Tłumaczenie nie powiodło się ({lang_upper}): {base_name}",
                body=(
                    f"Nie udało się przetłumaczyć żadnego fragmentu książki '{base_name}' ({target_lang_name}).\n"
                    f"Sprawdź szczegóły w pliku logu:\n{log_file_path}"
                ),
            )
        tee_err = ctx["tee_err"]
        tee_out = ctx["tee_out"]
        emit_progress(100, t_log("log_stage_done"))
        print(f"Zakończono: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        sys.stdout = tee_out.terminal
        sys.stderr = tee_err.terminal
        tee_out.close()
        tee_err.close()
        return ctx
    finally:
        if old_argv is not None:
            sys.argv = old_argv
