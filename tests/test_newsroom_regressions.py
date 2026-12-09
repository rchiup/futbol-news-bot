import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import buffer_publish
import dashboard
import delivery_scheduler
import editorial
import growth_metrics
import quality_gate
import reels

NOW = datetime(2026, 12, 2, 18, 30, tzinfo=timezone.utc)


class NewsroomRegressionTests(unittest.TestCase):
    def test_jorginho_replay_and_spoken_name(self):
        row = {"title": "Un rival de Estudiantes dio positivo en un control antidoping en la Libertadores",
               "description": "El futbolista de Flamengo es Jorginho. La Conmebol recibirá al jugador.",
               "visual_entities": {"personas": ["Jorginho"]},
               "headline": "Un jugador de Flamengo dio positivo antes de la semifinal",
               "caption": "El volante de Flamengo dio positivo por un diurético antes de la semifinal."}
        self.assertEqual(quality_gate.copy_error(row), "caption_omits_protagonist")
        row["caption"] = row["caption"].replace("El volante", "Jorginho, volante").replace("Flamengo ", "Flamengo, ")
        self.assertFalse(quality_gate.copy_error(row))
        self.assertIn("Jorginho", " ".join(reels.narration(row)))

    def test_unverified_claims(self):
        for source, copy, problem in (
            ("Investigan a un delantero por dopaje", "Jorginho se dopó.", "allegation_as_verdict"),
            ("Jorginho salió por molestias", "Jorginho sufrió una fractura.", "unsupported_injury_severity"),
            ("Jorginho pidió calma", 'Jorginho afirmó “todo fue un robo”.', "unverified_direct_quote"),
        ):
            with self.subTest(problem=problem):
                self.assertEqual(quality_gate.copy_error({"title": source, "description": "Jorginho habló hoy.",
                                                         "caption": copy}), problem)

    def test_corrupt_history_is_not_replaced(self):
        with TemporaryDirectory() as temp, patch.object(editorial, "QUEUE", Path(temp) / "queue.json"):
            editorial.QUEUE.write_text("[", encoding="utf8")
            with self.assertRaises(ValueError):
                editorial.load_queue()
            self.assertEqual(editorial.QUEUE.read_text(), "[")

    def test_rotating_verification_never_submits(self):
        rows = [{"id": str(i), "buffer_youtube_id": str(i), "buffer_youtube_status": "sent",
                 "youtube_attempt_at": (NOW - timedelta(hours=3)).isoformat()} for i in range(12)]
        rows[0]["buffer_youtube_url"] = "https://youtu.be/confirmed"
        rows[1]["buffer_youtube_checked_at"] = NOW.isoformat()
        results = delivery_scheduler.verification_due(rows, NOW, lambda provider: True)
        self.assertEqual([r["id"] for r, _, _ in results], ["2", "3"])
        self.assertFalse(delivery_scheduler.pending_platform({"buffer_youtube_id": "from-old-run"}, "youtube"))

    def test_tiktok_timeout_does_not_block_youtube(self):
        with patch("zernio_publish.submit", side_effect=[TimeoutError(), "submitted"]) as submit:
            row = {}
            buffer_publish.crosspost(row, "https://example.org/video.mp4", "Noticia")
            self.assertEqual(row["zernio_tiktok_status"], "check_required")
            self.assertEqual([c.args[1] for c in submit.call_args_list], ["tiktok", "youtube"])

    def test_rate_limited_direct_upload_uses_only_safe_fallback(self):
        with patch.dict("os.environ", {"YOUTUBE_DIRECT_ENABLED": "true"}), patch("youtube_direct.configured", return_value=True), patch("youtube_direct.submit", return_value="not_submitted"), patch("zernio_publish.submit", return_value="submitted") as submit:
            buffer_publish.crosspost({}, "https://example.org/clip.mp4", "Noticia", platforms=("youtube",))
            submit.assert_called_once()
            submit.reset_mock()
            buffer_publish.crosspost({"direct_youtube_id": "existing"}, "https://example.org/clip.mp4", "Noticia", platforms=("youtube",))
            submit.assert_not_called()

    def test_old_photo_does_not_identify_an_unrelated_player(self):
        photo = editorial.pick_curated("", "Messi marcó", "")
        self.assertFalse(editorial.usable_photo(photo, {"title": "Cristiano Ronaldo marcó"}))
        self.assertFalse(editorial.usable_photo({**photo, "license": "CC BY-NC 4.0"}, {"title": "Messi marcó"}))

    def test_compact_board_keeps_decisions_and_delivery(self):
        row = {"id": "one", "status": "published", "instagram_media_id": "ig",
               "published_at": NOW.isoformat(), "buffer_youtube_id": "id",
               "article_context": "private", "editor_decisions": {"tiktok": {"issue": 4, "action": "reject"}}}
        cards = dashboard.board_rows([row, {**row, "published_at": (NOW-timedelta(days=1)).isoformat()}], NOW)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["delivery"]["instagram"], "published")
        self.assertEqual(cards[0]["delivery"]["youtube"], "verify_pending")
        self.assertEqual(cards[0]["editor_decisions"]["tiktok"]["action"], "reject")
        self.assertNotIn("private", json.dumps(cards))

    def test_significant_second_tier_sport_is_eligible(self):
        self.assertTrue(editorial.audience_allowed({"title": "Final de rugby: el club anuncia su plantel", "score": 30}))
        self.assertFalse(editorial.audience_allowed({"title": "El club presenta su camiseta", "score": 30}))

    def test_video_cache_tracks_copy(self):
        row = {"id": "v", "headline": "El club anuncia su plantel", "caption": "El club dio a conocer los nombres.",
               "reel_quality": {"version": 3}, "reel_video_url": "https://res.cloudinary.com/demo/v.mp4"}
        row["video_signature"] = editorial.video_signature(row)
        self.assertTrue(editorial.reusable_video(row))
        row["caption"] += " La final se jugará en Chile."
        self.assertFalse(editorial.reusable_video(row))

    def test_verified_shorts_metrics_are_batched_and_cached(self):
        row = {"id": "sport", "buffer_youtube_status": "sent", "buffer_youtube_url": "https://youtu.be/12345678901"}
        client = Mock()
        client.get.return_value.json.return_value = {"items": [{"id": "12345678901", "statistics": {"viewCount": "93"}}]}
        data = {}
        with patch("youtube_direct.configured", return_value=True), patch("youtube_direct.access_token", return_value="test"):
            for _ in range(2):
                growth_metrics.collect_shorts([row], data, NOW, client)
        client.get.assert_called_once()
        record = data["youtube"]["media"]["12345678901"]
        self.assertEqual(record["views"], 93)
        self.assertIsNone(record["likes"])

    def test_approved_delivery_overrides_score_only_for_selected_platform(self):
        row = {"score": 10, "editor_decisions": {"tiktok": {"action": "approve", "issue": 1}}}
        with patch.dict("os.environ", {"EDITOR_APPROVAL_ENABLED": "true"}):
            self.assertTrue(editorial.sufficient_delivery_score(row, ("tiktok",)))
            self.assertFalse(editorial.sufficient_delivery_score(row, ("instagram",)))
            self.assertFalse(editorial.sufficient_delivery_score(row, ("youtube",)))

    def test_known_south_american_figures_are_relevant(self):
        for title in ("Carlos Tevez analiza el futuro de Boca", "Barros Schelotto abandona Vélez"):
            self.assertGreaterEqual(editorial.audience_priority({"title": title}), 25)

    def test_argentina_precedes_chile(self):
        self.assertGreater(editorial.audience_focus({"title": "Boca gana la final", "sport": "FUTBOL"}), editorial.audience_focus({"title": "Colo Colo gana la final", "sport": "FUTBOL"}))

    def test_fixture_final_bypasses_wait_not_rejection(self):
        import editor_approval
        row = {"fixture_final": True, "match_result": [{"score": 2}, {"score": 1}]}
        with patch.dict("os.environ", {"EDITOR_APPROVAL_ENABLED": "true"}):
            self.assertTrue(editor_approval.allowed(row, "instagram", NOW))
            self.assertFalse(editor_approval.allowed(row, "instagram", NOW, False))
            row["editor_decisions"] = {"instagram": {"action": "reject"}}
            self.assertFalse(editor_approval.allowed(row, "instagram", NOW))

    def test_calendar_only_creates_verified_recent_final(self):
        import scorecards
        client = Mock()
        teams = [{"homeAway":"home","team":{"displayName":"Boca Juniors"},"score":"2"},
                 {"homeAway":"away","team":{"displayName":"River Plate"},"score":"1"}]
        def event(identifier, stamp, status):
            return {"id": identifier, "date": stamp, "competitions": [{"competitors": teams, "status": {"type":{"name":status}}}]}
        client.get.return_value.json.return_value = {"events":[
            event("1", (NOW-timedelta(hours=2)).isoformat(), "STATUS_FULL_TIME"),
            event("2", (NOW-timedelta(hours=1)).isoformat(), "STATUS_IN_PROGRESS"),
            event("3", (NOW+timedelta(days=1)).isoformat(), "STATUS_SCHEDULED"),
            event("4", (NOW-timedelta(hours=20)).isoformat(), "STATUS_FULL_TIME")]}
        with TemporaryDirectory() as temp, patch.dict(scorecards.LEAGUES, {"arg.1":"Liga Argentina"}, clear=True):
            path=Path(temp)/"calendar.json"
            cards=scorecards.snapshot(NOW, client, path)
            self.assertEqual(len(cards),1)
            self.assertEqual(cards[0]["id"],"football-final-arg.1-1")
            self.assertIn("2-1",cards[0]["caption"])
            self.assertEqual(len(json.loads(path.read_text())["fixtures"]),4)
