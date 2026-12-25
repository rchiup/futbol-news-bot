import unittest
import editorial
import platform_strategy as strategy
import reels
import retention


def cut(row, style="youtube"):
    row = dict(row, video_style=style)
    return retention.script(row, strategy.video_script(row))


class ScriptTests(unittest.TestCase):
    def test_opens_with_the_named_promise_then_asks(self):
        row = dict(id="a", headline="Boca rechaza oferta de Tigres por Merentiel y desata bronca",
                   caption="El club argentino descartó los 9 millones que llegaron desde Monterrey. El delantero tiene contrato hasta 2028.")
        text = cut(row)
        self.assertTrue(text.startswith("Boca rechaza oferta de Tigres por Merentiel y desata bronca. ¿"))
        self.assertTrue(text.endswith("hasta 2028."))
        # Instagram keeps the question for the vote panel on the last scene.
        self.assertNotIn("¿", cut(row, "instagram"))

    def test_rumor_is_never_opened_as_a_fact(self):
        row = dict(id="a", headline="Sam Kerr vuelve al Chelsea en enero",
                   caption="La delantera podría regresar a Londres, según The Guardian. Se fue a Gotham FC en junio.")
        self.assertTrue(cut(row).startswith("La delantera podría"))

    def test_filler_is_cut_and_facts_stay(self):
        kept = retention.trim(["River busca un delantero antes del cierre, avivando la expectativa de la hinchada.",
                               "El crítico discurso alimenta la discusión entre la hinchada.",
                               "El movimiento genera polémica porque River pierde a su goleador.",
                               "La medida podría limitar la presencia de la hinchada en la cancha y avivar tensiones con la directiva."])
        self.assertEqual(kept, ["River busca un delantero antes del cierre.",
                                "El movimiento genera polémica porque River pierde a su goleador.",
                                "La medida podría limitar la presencia de la hinchada en la cancha y avivar tensiones con la directiva."])

    def test_rumor_keeps_its_outlet(self):
        facts = ["El arquero negocia su salida.", "La información fue difundida por Olé Argentina."]
        self.assertEqual(retention.trim(facts), facts)
        self.assertEqual(retention.trim(["El arquero firmó hasta 2028.", facts[1]]), ["El arquero firmó hasta 2028."])

    def test_no_mocking_question_on_serious_topics(self):
        self.assertFalse(strategy.hot_hook(dict(headline="Bronca de Clarisa Huber: por ser mujer no tuvieron las mismas oportunidades")))
        self.assertFalse(strategy.hot_hook(dict(headline="Alisson Becker vuelve a ofrecer su mansión en venta")))

    def test_names_stay_in_one_scene(self):
        beats = reels.split_beats("Arsenal busca concretar el préstamo de Vinícius Júnior en enero.")
        self.assertTrue(any("Vinícius Júnior" in b for b in beats))


class CoverTests(unittest.TestCase):
    ROW = dict(id="a", headline="Papelón de River: cayó 0-3 ante Tigre", caption="River perdió 0-3 en el Monumental.",
               visual_entities={"clubes": ["River", "Tigre"]})

    def test_model_cover_must_come_from_the_copy(self):
        self.assertEqual(retention.cover(dict(self.ROW, cover_text="Papelón de River")), "Papelón de River")
        for bad in ("River en crisis", "Papelón de River ante Tigre", "¿Papelón?", "River cayó ante"):
            self.assertEqual(retention.cover(dict(self.ROW, cover_text=bad)), "0-3", bad)

    def test_rumor_cover_is_only_the_name(self):
        row = dict(headline="Moyes podría dejar Everton", caption="Según reportes, el DT negocia su salida.",
                   cover_text="Moyes deja Everton", visual_entities={"clubes": ["Everton"], "personas": ["David Moyes"]})
        self.assertEqual(retention.cover(row), "Moyes")

    def test_title_club_is_used_when_the_draft_has_no_entities(self):
        self.assertEqual(retention.cover(dict(headline="Johnny Nic acierta a Man United, Hull cae a descenso", caption="Acertó.")), "Man United")
        self.assertEqual(retention.cover(dict(headline="Mbappé vuelve a entrenar con el grupo", caption="Volvió hoy.")), "Mbappé")
        self.assertEqual(retention.cover(dict(headline="Un arquero de la quinta división ataja cinco", caption="Atajó.")), "")

    def test_stale_cover_is_dropped_after_an_edit(self):
        row = dict(self.ROW, cover_text="Papelón de River", headline="Tigre le ganó a River en Núñez", caption="Fue por la fecha 5.")
        self.assertEqual(retention.cover(row), "Tigre")

    def test_scores_and_archive_keep_their_own_first_frame(self):
        self.assertEqual(retention.cover(dict(self.ROW, match_result=[{}, {}])), "")
        self.assertEqual(retention.cover(dict(self.ROW, archive_era="1986")), "")

    def test_cover_stays_in_safe_zone_and_changes_the_asset(self):
        for text in ("Papelón de River", "0-3"):
            row = dict(self.ROW, cover_text=text, video_style="youtube")
            box = reels.text_layer(reels.narration(row)[0], row, 0, 3, "CHAO FELICEVICH").getchannel("A").getbbox()
            self.assertGreaterEqual(box[1], reels.SAFE_TOP - 2)
            self.assertLessEqual(box[2], reels.SAFE_RIGHT + 8)
        self.assertNotEqual(editorial.video_signature(dict(self.ROW, cover_text="Papelón de River")),
                            editorial.video_signature(self.ROW))


if __name__ == "__main__":
    unittest.main()
