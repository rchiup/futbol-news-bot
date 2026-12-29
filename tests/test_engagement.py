import unittest

import editorial
import platform_strategy as strategy
import quality_gate
import reels


class EngagementTests(unittest.TestCase):
    def test_delivery_filters_for_all_three_channels(self):
        for channel in ("youtube", "tiktok", "instagram"):
            for title in ("Boca Reserva gana la final", "River gana en vivo: dónde ver la final",
                          "Barcelona juega el campeonato femenino", "Messi ganó el torneo sub-17"):
                self.assertFalse(editorial.audience_allowed({"title": title}, (channel,)))
            self.assertTrue(editorial.audience_allowed({"title": "Boca cuestiona el arbitraje"}, (channel,)))

    def test_no_inferred_club_from_opposition(self):
        item = {"title":"Di María le marca a River", "headline":"Di María juega en River"}
        self.assertEqual(quality_gate.identity_error(item), "unsupported_player_club")
        item["headline"] = "Di María anota ante River"
        self.assertFalse(quality_gate.identity_error(item))

    def test_scoreboard_keeps_credit_out_of_voice(self):
        item = {"fixture_final": True, "match_result": [
            {"name":"Boca", "score":2}, {"name":"River", "score":2}],
            "competition_label":"Liga Argentina", "headline":"Boca 2-2 River",
            "caption":"Boca 2-2 River. Final de partido en Liga Argentina. ¿Quién jugó mejor? Datos: ESPN."}
        self.assertTrue(strategy.youtube_title(item).endswith("Boca 2-2 River | Liga Argentina"))
        self.assertEqual(strategy.crosspost_caption(item,item["caption"],"tiktok").count("2-2"),1)
        self.assertNotIn("ESPN",strategy.video_script(item))
        self.assertIn("2 a 2",reels.spoken_text(strategy.video_script(item)))
        self.assertEqual(reels.spoken_text("Sub-20 en 2026-12-11"), "Sub-20 en 2026-12-11")
        layer = reels.text_layer("Boca 2-2 River",item,0,3,"CHAO FELICEVICH")
        self.assertIsNotNone(layer.crop((72,364,930,657)).getbbox())

    def test_no_false_breaking_news_or_injury(self):
        self.assertEqual(reels.tag_for({"headline":"Vargas baja el ritmo"}), "FÚTBOL")
        self.assertFalse(strategy.debate_question({"headline":"La Roja gana el clásico"}))
        self.assertFalse(strategy.debate_question({"headline":"El árbitro salió lesionado"}))

    def test_final_question_in_safe_zone(self):
        item={"headline":"Polémica por el VAR en el partido"}
        layer=reels.text_layer("Una jugada discutida",item,2,3,"CHAO FELICEVICH")
        _,_,x,y=layer.getchannel("A").getbbox()
        self.assertLessEqual(x,reels.SAFE_RIGHT+1)
        self.assertLessEqual(y,reels.SAFE_BOTTOM)

    def test_short_is_separate_and_sourced(self):
        item = {"headline":"Boca cuestiona el arbitraje", "caption":"Boca cuestionó el arbitraje tras quedar eliminado de la Copa Argentina en cuartos de final."}
        script = strategy.tiktok_script(item)
        self.assertTrue(script.startswith("¿Error arbitral o excusa barata?"))
        self.assertIn(item["caption"], script)
        self.assertEqual(" ".join(reels.narration(dict(item, short_script=script))), script)
        self.assertNotIn("excusa barata", " ".join(reels.narration(item)))
        self.assertFalse(strategy.hot_hook(dict(item, caption="El árbitro sufrió una agresión.")))

    def test_short_clock(self):
        from datetime import datetime, timedelta, timezone
        from delivery_scheduler import tiktok_due
        now = datetime.now(timezone.utc)
        rows = [{"tiktok_attempt_at":(now-timedelta(hours=4+i*3.6)).isoformat()} for i in range(6)]
        self.assertFalse(tiktok_due(rows, now))
        self.assertTrue(tiktok_due(rows[:-1], now))
        self.assertFalse(tiktok_due([{"tiktok_attempt_at":now.isoformat()}], now))

    def test_score_opinion_only_names_loser(self):
        row = dict(headline="River 0-4 Boca", match_result=[dict(name="River",score=0),dict(name="Boca",score=4)],
                   match_question="¿Qué falló?", fixture_final=True, competition_label="Liga Argentina",
                   caption="River 0-4 Boca. ¿Qué falló? Datos: ESPN.")
        copy = strategy.crosspost_caption(row, row["caption"], "tiktok")
        self.assertTrue(copy.startswith("¿Papelón de River o baile de Boca?"))
        self.assertEqual(copy.count("?"), 1)
        self.assertNotIn("Datos: ESPN.", copy)
