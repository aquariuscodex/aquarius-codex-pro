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

    def test_gemini_per_minute_resource_exhausted_is_rate_limit_not_hard_quota(self, monkeypatch):
        gemini_rpm = (
            "HTTP 429 RESOURCE_EXHAUSTED: Quota exceeded for quota metric "
            "'GenerateRequestsPerMinutePerProjectPerModel' (limit per minute)"
        )
        generic_res = "Resource has been exhausted (e.g. check quota)."
        assert router.is_hard_quota_exhausted(gemini_rpm) is False
        assert router.is_rate_limit_error(gemini_rpm) is True
        assert router.is_hard_quota_exhausted(generic_res) is False
        assert router.is_rate_limit_error(generic_res) is True

        assert router.is_hard_quota_exhausted("Quota exceeded for GenerateRequestsPerDayPerProject") is True
        assert router.is_hard_quota_exhausted("Monthly limit reached") is True
        assert router.is_hard_quota_exhausted("quota exhausted for this billing cycle") is True

        import io
        import json
        import urllib.error

        calls = {"n": 0, "waits": 0}
        url = "https://generativelanguage.googleapis.com/v1beta/openai"
        key = "test-key-rpm-check"

        class _OkResp:
            headers = {"Content-Type": "application/json"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode("utf-8")

        def fake_urlopen(req, timeout=60):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url,
                    429,
                    "Too Many Requests",
                    {},
                    io.BytesIO(gemini_rpm.encode("utf-8")),
                )
            return _OkResp()

        monkeypatch.setattr(client, "_ORIG_URLOPEN", fake_urlopen)
        monkeypatch.setattr(client, "wait_for_rate_limit", lambda *a, **kw: calls.__setitem__("waits", calls["waits"] + 1))

        out = client.safe_chat_completion(
            url,
            key,
            {"model": "gemini-2.5-flash", "messages": [{"role": "user", "content": "hi"}]},
            max_retries=2,
            use_stream=False,
        )
        assert out == "OK"
        assert calls["n"] == 2
        assert calls["waits"] == 1
        assert router._has_valid_api_key(url, key, "gemini-2.5-flash") is True

    def test_quota_and_3x_timeout_recover_after_expiry_without_restart(self, monkeypatch, tmp_path):
        now = {"wall": 10000.0, "mono": 500.0}
        monkeypatch.setattr(router.time, "time", lambda: now["wall"])
        monkeypatch.setattr(router.time, "monotonic", lambda: now["mono"])
        monkeypatch.setattr(router, "_QUOTA_STATE_FILE", str(tmp_path / "quota.json"))
        monkeypatch.setattr(router, "_MODEL_COOLDOWN_FILE", str(tmp_path / "cooldown.json"))

        url_q = "https://quota-recovery.example.test/v1"
        key_q = "quota-recovery-key"
        router._remember_quota_exhausted(url_q, key_q, "exceeded your current quota (daily limit)")
        assert router._has_valid_api_key(url_q, key_q, "m1") is False

        # Advance past 1h floor -> engine recovers without restart
        now["wall"] += 3700.0
        assert router._has_valid_api_key(url_q, key_q, "m1") is True

        # 3x timeout disables model temporarily (3600s), then recovers
        url_t = "https://timeout-recovery.example.test/v1"
        key_t = "timeout-recovery-key"
        for _ in range(3):
            router._supervisor_record_timeout(url_t, "slow-model", reason="timeout 90s")
        assert router._has_valid_api_key(url_t, key_t, "slow-model") is False

        now["mono"] += 3700.0
        assert router._has_valid_api_key(url_t, key_t, "slow-model") is True

    def test_http_401_permanently_disables_engine(self, monkeypatch):
        now = {"wall": 10000.0, "mono": 500.0}
        monkeypatch.setattr(router.time, "time", lambda: now["wall"])
        monkeypatch.setattr(router.time, "monotonic", lambda: now["mono"])

        url = "https://auth-dead.example.test/v1"
        key = "bad-auth-key"
        router._mark_provider_dead(url, key, "HTTP 401")
        assert router._has_valid_api_key(url, key, "m1") is False
        now["wall"] += 86400.0 * 7
        now["mono"] += 86400.0 * 7
        assert router._has_valid_api_key(url, key, "m1") is False

    def test_30_threads_save_model_cooldown_state_atomically(self, monkeypatch, tmp_path):
        import json
        import threading

        cd_file = tmp_path / "model_cooldowns.json"
        monkeypatch.setattr(router, "_MODEL_COOLDOWN_FILE", str(cd_file))
        barrier = threading.Barrier(30)
        errors = []

        def worker(idx: int):
            try:
                barrier.wait(timeout=5)
                router._save_model_cooldown_state((f"https://p{idx}.example.test/v1", f"m{idx}"), 300, 1, "timeout")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        assert not errors, f"Cooldown save errors: {errors}"
        data = json.loads(cd_file.read_text(encoding="utf-8"))
        assert len(data) == 30, f"Expected 30 cooldown entries, got {len(data)}"
