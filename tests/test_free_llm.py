import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import requests

import free_llm


GOOD = {"headline": "Arsenal consigue una victoria importante en Champions",
        "caption": "El Arsenal ganó su partido y sigue en carrera por la Champions.",
        "visual_subject": ""}
MESSAGES = [{"role": "system", "content": "Solo JSON."},
            {"role": "user", "content": "Arsenal ganó un partido."}]


class FakeResp:
    def __init__(self, data=None, status=200):
        self.value = data or {}
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"Response {self.status_code}")
            err.response = self
            raise err

    def json(self):
        return self.value


class RoutingSession:
    def __init__(self, bad=None):
        self.calls = []
        self.bad = bad or set()

    def post(self, url, headers, json, timeout):
        self.calls.append((url, headers, json))
        if any(tag in url for tag in self.bad):
            return FakeResp(status=429)
        if "generativelanguage.googleapis.com" in url:
            return FakeResp({"candidates": [
                {"content": {"parts": [{"text": __import__("json").dumps(GOOD)}]}}
            ]})
        return FakeResp({"choices": [
            {"message": {"content": __import__("json").dumps(GOOD)}}
        ]})


class FreeLLMTests(unittest.TestCase):
    def setUp(self):
        self.env = {"GROQ_API_KEY": "groq-test", "GEMINI_API_KEY": "gemini-test",
                    "GEMINI_FREE_TIER_CONFIRMED": "true",
                    "CEREBRAS_API_KEY": "cerebras-test",
                    "CEREBRAS_FREE_TIER_CONFIRMED": "true",
                    "OPENROUTER_API_KEY": "router-test",
                    "FREE_LLM_ORDER": "groq,gemini,cerebras,openrouter"}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.usage = Path(self.tmp.name) / "usage.json"

    def test_one_rejection_does_not_halt_other_stories(self):
        import editorial
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        env = dict(self.env, FREE_LLM_ORDER="gemini,groq,openrouter", GEMINI_DAILY_CAP="0")
        session = RoutingSession(bad={"openrouter.ai"})
        def reject(raw):
            raise ValueError("missing_key_fact")
        with self.assertRaises(free_llm.PartialRejection):
            free_llm.generate(MESSAGES, session=session, env=env, usage_path=self.usage, validator=reject)
        row = dict(status="awaiting_ai")
        editorial.defer_rejected_draft(row, now)
        self.assertGreater(editorial.parse_iso(row["draft_retry_at"]), now)
        self.assertEqual(row["status"], "awaiting_ai")
        output, provider = free_llm.generate(MESSAGES, session=session, env=env, usage_path=self.usage)
        self.assertEqual(provider, "groq")
        editorial.defer_rejected_draft(row, now)
        self.assertEqual(row["status"], "needs_review")

    def test_pace_and_retry_after(self):
        stats = {"providers":{"gemini":{"attempts":15}}}
        self.assertEqual(free_llm.ranked(["gemini","groq"], stats, now=3600), ["groq","gemini"])
        health = free_llm.record_outcome(stats,"groq","err",now=100,code=429,retry_after="40000")
        self.assertGreaterEqual(health["open_until_utc"],40100)

    def test_only_configured_free_models_are_eligible(self):
        env = {**self.env, "OPENAI_API_KEY": "paid-key",
               "GEMINI_FREE_TIER_CONFIRMED": "false",
               "CEREBRAS_FREE_TIER_CONFIRMED": "false"}
        self.assertEqual(free_llm.providers(env), ["groq", "openrouter"])
        self.assertNotIn("openai", free_llm.KEYS)
        self.assertEqual(free_llm.MODELS["openrouter"], "openrouter/free")

    def test_groq_success_tracks_quality_and_latency(self):
        session = RoutingSession()
        output, provider = free_llm.generate(
            MESSAGES, session=session, env=self.env, usage_path=self.usage)
        self.assertEqual(provider, "groq")
        self.assertEqual(output["headline"], GOOD["headline"])
        self.assertIn("/chat/completions", session.calls[0][0])
        stats = free_llm.summary(self.usage)["providers"]["groq"]
        self.assertEqual(stats["success"], 1)
        self.assertGreaterEqual(stats["avg_readability"], 60)

    def test_groq_429_falls_through_to_free_gemini(self):
        session = RoutingSession(bad={"api.groq.com"})
        out, provider = free_llm.generate(
            MESSAGES, session=session, env=self.env, usage_path=self.usage)
        self.assertEqual(provider, "gemini")
        self.assertEqual(out["headline"], GOOD["headline"])
        self.assertEqual(len(session.calls), 2)
        self.assertTrue(session.calls[1][0].endswith(":generateContent"))
        self.assertEqual(free_llm.summary(self.usage)["providers"]["groq"]["failures"], 1)

    def test_gemini_429_falls_through_to_cerebras(self):
        env = {**self.env, "GROQ_API_KEY": ""}
        session = RoutingSession(bad={"generativelanguage.googleapis.com"})
        _, provider = free_llm.generate(MESSAGES, session=session,
                                        env=env, usage_path=self.usage)
        self.assertEqual(provider, "cerebras")

    def test_only_openrouter_free_is_ever_invoked(self):
        env = {**self.env, "GROQ_API_KEY": "", "GEMINI_API_KEY": "",
               "CEREBRAS_API_KEY": "", "OPENROUTER_MODEL": "anthropic/claude-opus-4"}
        session = RoutingSession()
        _, provider = free_llm.generate(MESSAGES, session=session,
                                        env=env, usage_path=self.usage)
        self.assertEqual(provider, "openrouter")
        self.assertEqual(session.calls[0][2]["model"], "openrouter/free")

    def test_exhaustion_returns_error_without_paid_fallback(self):
        session = RoutingSession(bad={"api.groq.com", "generativelanguage.googleapis.com",
                                      "api.cerebras.ai", "openrouter.ai"})
        with self.assertRaisesRegex(ValueError, "Free LLMs unavailable"):
            free_llm.generate(MESSAGES, session=session, env=self.env,
                              usage_path=self.usage)
        self.assertEqual(len(session.calls), 4)
        self.assertNotIn("api.openai.com", str(session.calls))

    def test_local_cap_counts_failed_requests(self):
        env = {**self.env, "GROQ_API_KEY": "", "GEMINI_API_KEY": "",
               "CEREBRAS_API_KEY": ""}
        with patch.dict(free_llm.CAPS, {"openrouter": 1}):
            _, provider = free_llm.generate(MESSAGES, session=RoutingSession(),
                                            env=env, usage_path=self.usage)
            self.assertEqual(provider, "openrouter")
            other = [MESSAGES[0], {"role": "user", "content": "Otra noticia distinta."}]
            with self.assertRaisesRegex(ValueError, "Free LLMs unavailable"):
                free_llm.generate(other, session=RoutingSession(),
                                  env=env, usage_path=self.usage)
        self.assertEqual(free_llm.summary(self.usage)["providers"]["openrouter"]["attempts"], 1)

    def test_malformed_json_falls_back_to_next_free_provider(self):
        class BadGroq(RoutingSession):
            def post(self, url, headers, json, timeout):
                if "api.groq.com" in url:
                    self.calls.append((url, headers, json))
                    return FakeResp({"choices": [{"message": {"content": "not JSON"}}]})
                return super().post(url, headers, json, timeout)
        session = BadGroq()
        _, provider = free_llm.generate(MESSAGES, session=session,
                                        env=self.env, usage_path=self.usage)
        self.assertEqual(provider, "gemini")

    def test_public_metrics_do_not_contain_access_tokens(self):
        free_llm.generate(MESSAGES, session=RoutingSession(),
                          env=self.env, usage_path=self.usage)
        on_disk = self.usage.read_text(encoding="utf-8")
        for key in ("groq-test", "gemini-test", "router-test", "cerebras-test"):
            self.assertNotIn(key, on_disk)


    # --- Router v2 regressions (2026-12-01: Groq 111/134 failures, OpenRouter 0/40) ---

    def test_repeated_429_opens_circuit_with_exponential_backoff(self):
        stats = {"health": {}}
        first = free_llm.record_outcome(stats, "groq", "err", now=0, code=429, retry_after="2")
        self.assertEqual(first["open_until_utc"], 120)
        second = free_llm.record_outcome(stats, "groq", "err", now=0, code=429)
        self.assertEqual(second["open_until_utc"], 240)
        for _ in range(10):
            last = free_llm.record_outcome(stats, "groq", "err", now=0, code=429)
        self.assertEqual(last["open_until_utc"], free_llm.MAX_COOLDOWN)
        free_llm.record_outcome(stats, "groq", "ok", now=0)
        self.assertEqual(stats["health"]["groq"]["open_until_utc"], 0)

    def test_open_circuit_is_skipped_without_spending_quota(self):
        session = RoutingSession(bad={"api.groq.com"})
        free_llm.generate(MESSAGES, session=session, env=self.env, usage_path=self.usage)
        session2 = RoutingSession()
        other = [MESSAGES[0], {"role": "user", "content": "Otra noticia."}]
        _, provider = free_llm.generate(other, session=session2, env=self.env, usage_path=self.usage)
        self.assertEqual(provider, "gemini")
        self.assertFalse(any("api.groq.com" in c[0] for c in session2.calls))

    def test_content_rejection_does_not_trip_breaker_and_stops_after_two(self):
        def reject(_):
            raise ValueError("Telegraphic headline")
        session = RoutingSession()
        with self.assertRaises(free_llm.ContentRejected):
            free_llm.generate(MESSAGES, session=session, env=self.env,
                              usage_path=self.usage, validator=reject)
        self.assertEqual(len(session.calls), 2)  # not all four providers
        stats = free_llm.state(self.usage)
        self.assertEqual(stats["health"]["groq"]["consecutive_errors"], 0)
        self.assertEqual(stats["health"]["groq"]["open_until_utc"], 0)
        self.assertEqual(free_llm.summary(self.usage)["providers"]["groq"]["rejections"], 1)

    def test_systematically_failing_provider_is_demoted(self):
        stats = {"health": {"openrouter": {"recent": ["err"] * 15, "consecutive_errors": 0, "open_until_utc": 0},
                            "groq": {"recent": ["ok", "err"] * 5, "consecutive_errors": 0, "open_until_utc": 0}}}
        order = free_llm.ranked(["openrouter", "gemini", "groq"], stats, now=0)
        self.assertEqual(order[-1], "openrouter")
        self.assertEqual(order[0], "gemini")  # equal availability -> configured order
        self.assertTrue(free_llm.is_dead(stats, "openrouter"))

    def test_health_survives_daily_quota_reset(self):
        self.usage.write_text(json.dumps({"date_utc": "2000-01-01", "providers": {"groq": {"attempts": 999}},
                                          "health": {"groq": {"recent": ["err"], "consecutive_errors": 1, "open_until_utc": 5}}}))
        stats = free_llm.state(self.usage)
        self.assertEqual(stats["providers"], {})
        self.assertEqual(stats["health"]["groq"]["consecutive_errors"], 1)

    def test_cached_answer_is_reused_after_interrupted_run(self):
        free_llm.generate(MESSAGES, session=RoutingSession(), env=self.env, usage_path=self.usage)
        session = RoutingSession()
        out, provider = free_llm.generate(MESSAGES, session=session, env=self.env, usage_path=self.usage)
        self.assertEqual(out["headline"], GOOD["headline"])
        self.assertEqual(session.calls, [])


if __name__ == "__main__":
    unittest.main()
