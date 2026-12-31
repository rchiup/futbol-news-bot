"""Rai, 31 dic 2026: "Arsenal se corona campeón de la Premier 2026 por tercer año consecutivo" (era la tabla del año calendario)."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import requests

import fact_check
import free_llm

NOW = datetime(2026, 12, 31, 12, 33, tzinfo=timezone.utc)


def story(**extra):
    return {"id": "m", "title": "El dilema Merentiel: por qué Boca no aceptó venderlo y todavía no negocia su renovación",
            "description": "El delantero recibió una oferta para jugar en México, aunque no llegó a ser considerada.",
            "source_url": "https://www.ole.com.ar/boca/merentiel.html", "status": "draft", "llm_provider": "groq",
            "ai_generated_at": "2026-12-29T15:00:00+00:00", "headline": "Miguel Merentiel rechazó una oferta de México",
            "caption": "Boca no aceptó venderlo y todavía no negocia su renovación.", **extra}


def claim(said, quote, state="ok"):
    return {"dice": said, "cita": quote, "estado": state}


SOLD = claim("Boca no aceptó venderlo", "por qué Boca no aceptó venderlo")
GOOD = {"tipo": "noticia", "afirmaciones": [SOLD, claim("Recibió una oferta", "recibió una oferta para jugar en México")], "problema": ""}
BAD = {"tipo": "noticia", "afirmaciones": [claim("Merentiel rechazó", "Boca no aceptó venderlo", "cambiada"), SOLD],
       "problema": "La oferta la rechazó Boca, no Merentiel"}


class FactCheckTests(unittest.TestCase):
    def setUp(self):
        fact_check._calls, fact_check._seconds = 0, 0.0

    def check(self, row, answers, rewrite=None, names=("groq", "cloudflare")):
        answers, asked = list(answers), []

        def one(name, messages, validator=None, **_):
            asked.append(name)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return validator(answer)
        with patch.object(free_llm, "providers", return_value=list(names)), patch.object(free_llm, "state", return_value={}), \
                patch.object(free_llm, "ranked", side_effect=lambda options, stats: options), patch.object(free_llm, "one", side_effect=one):
            return fact_check.run(row, NOW, rewrite), asked

    def test_backed_story_goes_out_and_is_checked_once(self):
        row = story()
        self.assertEqual(self.check(row, [GOOD]), ("", ["cloudflare"]))
        self.assertEqual(self.check(row, []), ("", []))

    def test_action_given_to_someone_else_is_held(self):
        self.assertEqual(self.check(story(), [BAD])[0], "changed_fact")

    def test_invented_quote_does_not_count(self):
        answer = {**GOOD, "afirmaciones": [SOLD, claim("Lo dijo", "Merentiel confesó que prefiere quedarse por su familia")]}
        self.assertEqual(self.check(story(), [answer])[0], "unsupported_claim")

    def test_calendar_year_table_is_not_news(self):
        row = story(title="Arsenal crowned Premier League champions of 2026",
                    description="Arsenal have won the Premier League title for the calendar year for the third year in succession.",
                    headline="Arsenal se corona campeón de la Premier 2026 por tercer año consecutivo", caption="Sumó su tercer título.")
        self.assertEqual(self.check(row, []), ("not_current_news", []))

    def test_year_in_review_is_not_news_and_is_not_rewritten(self):
        answer = {**GOOD, "tipo": "balance"}
        self.assertEqual(self.check(story(), [answer], lambda *a: self.fail("rewritten"))[0], "not_current_news")

    def test_checks_have_a_quota_the_writer_cannot_spend(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder, patch.object(free_llm, "providers", return_value=["cloudflare"]), \
                patch.object(free_llm, "ask_one", return_value=GOOD), patch.object(free_llm.time, "time", return_value=86400 * 20000):
            usage = Path(folder) / "usage.json"
            for _ in range(free_llm.CAPS["cloudflare"]):
                free_llm.one("cloudflare", [], env={}, usage_path=usage)
            with self.assertRaises(ValueError):
                free_llm.one("cloudflare", [], env={}, usage_path=usage)
            self.assertEqual(free_llm.one("cloudflare", [], env={}, usage_path=usage, check=True), GOOD)

    def test_unused_checks_go_to_the_writer_but_both_fit_in_the_real_quota(self):
        import tempfile
        from pathlib import Path
        def used(attempts, checks):
            return {"providers": {"cloudflare": {"attempts": attempts, "checks": checks}}}
        day = 86400 * 20000
        self.assertEqual(free_llm.daily_cap("cloudflare", used(0, 0), {}, day), 20)
        self.assertEqual(free_llm.daily_cap("cloudflare", used(41, 0), {}, day + 57600), 50)
        self.assertEqual(free_llm.daily_cap("cloudflare", used(20, 40), {}, day + 57600), 20)
        self.assertEqual(free_llm.daily_cap("cloudflare", used(0, 0), {"CLOUDFLARE_DAILY_CAP": "5"}, day + 57600), 5)
        self.assertEqual(free_llm.daily_cap("gemini", {}, {}, day + 57600), 20)
        with tempfile.TemporaryDirectory() as folder, patch.object(free_llm, "providers", return_value=["cloudflare"]), \
                patch.object(free_llm, "ask_one", return_value=GOOD), patch.object(free_llm.time, "time", return_value=day + 57600):
            usage = Path(folder) / "usage.json"
            for _ in range(50):
                free_llm.one("cloudflare", [], env={}, usage_path=usage)
            for _ in range(15):
                free_llm.one("cloudflare", [], env={}, usage_path=usage, check=True)
            with self.assertRaises(ValueError):
                free_llm.one("cloudflare", [], env={}, usage_path=usage, check=True)

    def test_the_checker_sees_the_name_that_only_the_link_gives(self):
        row = story(source_url="https://www.ole.com.ar/real-madrid-lesion-figura-thibaut-courtois_0_HxbEx6lorR.html")
        self.assertIn("thibaut courtois", fact_check.messages(row)[1]["content"].lower())

    def test_no_model_means_no_post_and_a_pause_before_asking_again(self):
        row = story()
        self.assertEqual(self.check(row, [ValueError("x"), ValueError("x")])[0], "fact_check_pending")
        self.assertEqual(self.check(row, []), ("fact_check_pending", []))
        self.assertEqual(self.check(story(), [], names=())[0], "fact_check_pending")
        self.assertEqual(self.check(story(), [{"tipo": "noticia"}, {}])[0], "fact_check_pending")

    def test_one_rewrite_and_the_new_text_is_checked_too(self):
        def rewrite(row, why):
            self.assertIn("Boca", why)
            row["headline"] = "Boca no aceptó vender a Miguel Merentiel"
            return True
        row = story()
        held, asked = self.check(row, [BAD, GOOD], rewrite)
        self.assertEqual((held, len(asked)), ("", 2))
        self.assertIn("rechazó", row["fact_rewrite"]["before"]["headline"])
        row = story()
        self.assertEqual(self.check(row, [BAD, BAD], rewrite)[0], "changed_fact")

    def test_no_writer_available_keeps_the_story_waiting(self):
        row = story()
        self.assertEqual(self.check(row, [BAD], lambda *a: None)[0], "fact_check_pending")
        self.assertNotIn("fact_rewrite", row)
        self.assertEqual(self.check(row, [], lambda *a: self.fail("asked too soon")), ("fact_check_pending", []))
        row.pop("fact_check_retry_at")
        self.assertEqual(self.check(row, [GOOD], lambda item, why: item.update(headline="Boca no vendió a Merentiel") or True)[0], "")

    def test_reserved_model_goes_first_and_a_model_does_not_judge_itself_otherwise(self):
        self.assertEqual(self.check(story(llm_provider="cloudflare"), [GOOD])[1], ["cloudflare"])
        self.assertEqual(self.check(story(), [GOOD], names=("groq", "gemini"))[1], ["gemini"])

    def test_a_connection_that_never_ends_is_cut(self):
        class Slow:
            closed = False

            def iter_content(self, size):
                while True:
                    yield b" "

            def close(self):
                self.closed = True
        slow = Slow()
        with self.assertRaises(requests.Timeout):
            fact_check.ShortRequest(type("S", (), {"post": lambda *a, **k: slow})(), seconds=.05).post("u")
        self.assertTrue(slow.closed)

    def test_text_already_out_is_not_rewritten(self):
        self.assertEqual(self.check(story(status="published"), [BAD], lambda *a: self.fail("rewritten"))[0], "changed_fact")

    def test_owner_text_and_scoreboards_skip_the_check(self):
        for extra in ({"manual_requested": True}, {"match_result": [{}]}, {"text_before_owner_edit": {"headline": "x"}}):
            self.assertEqual(self.check(story(**extra), []), ("", []))

    def test_rewrite_tells_the_writer_what_was_wrong(self):
        import copy_review
        import editorial
        row, seen = story(copy_review="ok:groq"), []

        def generate(messages, **_):
            seen.append(messages[0]["content"])
            return {"headline": "Boca no aceptó vender a Miguel Merentiel", "caption": "Boca no aceptó venderlo.", "visual_subject": ""}, "groq"
        with patch.object(free_llm, "generate", side_effect=generate), patch.object(copy_review, "run", return_value=""):
            self.assertTrue(editorial.rewrite_rejected(row, "La oferta la rechazó Boca"))
        self.assertIn("La oferta la rechazó Boca", seen[0])
        self.assertEqual(row["headline"], "Boca no aceptó vender a Miguel Merentiel")
        self.assertNotIn("copy_review", row)


if __name__ == "__main__":
    unittest.main()
