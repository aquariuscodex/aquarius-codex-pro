from acx_core.logger import mask_secrets
from acx_core.paths import compute_page_sha256, page_cache_path
from acx_core.llm import client, google_client, prompts, router


class TestLoggerAndPaths:
    def test_mask_secrets_hides_api_keys_and_bearer_tokens(self):
        raw = (
            "Authorization: Bearer sk-proj-1234567890abcdef "
            "url=https://api.example.com?key=AIzaSyA1234567890xyz "
            "groq=gsk_abcdef1234567890"
        )
        masked = mask_secrets(raw)
        assert "1234567890abcdef" not in masked
        assert "AIzaSyA1234567890xyz" not in masked
        assert "gsk_abcdef1234567890" not in masked
        assert "***" in masked

    def test_page_cache_path_deterministic(self, tmp_path):
        h1 = compute_page_sha256(b"page-bytes-1")
        h2 = compute_page_sha256(b"page-bytes-1")
        h3 = compute_page_sha256(b"page-bytes-2")
        assert h1 == h2 and h1 != h3
        p = page_cache_path(h1, kind="docling", base_dir=str(tmp_path))
        assert p.endswith(f"{h1}_docling.json")


class TestLlmRouterAndClient:
    def test_error_classifiers(self):
        assert router.is_fatal_auth_or_billing_error("HTTP Error 401: invalid_api_key") is True
        assert router.is_model_not_found_error("HTTP 404: model_not_found") is True
        assert router.is_hard_quota_exhausted("You exceeded your current quota (tokens per day)") is True
        assert router.is_rate_limit_error("HTTP 429: Too Many Requests") is True
        assert router.is_rate_limit_error("Loading weights 429 it/s") is False

    def test_apply_llm_controls_disables_reasoning_per_provider(self):
        p_glm = client._apply_llm_controls({"model": "glm-4.5-flash"}, "https://api.z.ai/v1", "glm-4.5-flash")
        assert p_glm.get("thinking") == {"type": "disabled"}

        p_gem = client._apply_llm_controls(
            {"model": "gemini-2.5-flash"},
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
        )
        assert p_gem.get("reasoning_effort") == "none"

    def test_sse_loop_detector_catches_repeating_tail(self):
        chunk = "To jest powtarzający się fragment tekstu w nieskończonej pętli generowania przez model językowy. "
        assert client._detect_tail_ngram_loop(chunk * 8) is True
        assert client._detect_tail_ngram_loop("Normalny krótki tekst bez zapętlenia.") is False

    def test_google_split_half_and_prompts(self):
        a, b = google_client._gt_split_half("Pierwszy akapit.\n\nDrugi akapit.")
        assert "Pierwszy" in a and "Drugi" in b
        assert "MANDATORY STYLE" in prompts.format_rules_prompt("- Keep names")

    def test_google_translate_wrappers_accept_calls_without_timeout_error(self, monkeypatch):
        from acx_core.builders import toc_extract
        from acx_core.llm import workers

        monkeypatch.setattr(google_client, "_google_translate_segment", lambda seg, tl: f"[{tl}]{seg}")
        assert workers.translate_text_google_free("Hello world.", "pl") == "[pl]Hello world."
        assert toc_extract.translate_text_google_free("Chapter 1", "pl", timeout=15) == "[pl]Chapter 1"

    def test_deepseek_flash_disables_default_thinking_when_disable_reasoning_on(self):
        client.configure_client(disable_reasoning=True)
        out = client._apply_llm_controls(
            {"model": "deepseek-flash", "messages": []},
            "https://api.deepseek.com/v1",
            "deepseek-flash",
        )
        assert out.get("thinking") == {"type": "disabled"}
