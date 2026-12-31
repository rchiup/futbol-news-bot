import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import platform_strategy
import reels


def final(home, a, b, away, goals="", style="youtube"):
    title = f"{home} {a}-{b} {away}"
    question = "¿Qué falló en la defensa?"
    caption = f"{title}. Final de partido en Premier League.{goals} {question} Datos: ESPN."
    return {"id": "x", "headline": title, "title": title, "caption": caption, "match_question": question,
            "fixture_final": True, "competition_label": "Premier League", "video_style": style, "sport": "FUTBOL",
            "match_result": [{"name": home, "score": a}, {"name": away, "score": b}]}


class ResultVoiceTests(unittest.TestCase):
    def test_the_winner_is_said_first_even_away_from_home(self):
        for style in ("youtube", "tiktok", "instagram"):
            spoken = " ".join(reels.narration(final("Aston Villa", 2, 5, "Liverpool", style=style)))
            self.assertTrue(spoken.startswith("Liverpool goleó 5-2 a Aston Villa en la Premier League."), spoken)
            self.assertNotIn("2-5", spoken)
        self.assertIn("Liverpool goleó 5-2", platform_strategy.tiktok_script(final("Aston Villa", 2, 5, "Liverpool")))

    def test_narrow_win_and_draw(self):
        self.assertIn("Monza le ganó 2-1 a Juventus", " ".join(reels.narration(final("Juventus", 1, 2, "Monza"))))
        self.assertIn("River Plate e Independiente empataron 1-1",
                      " ".join(reels.narration(final("River Plate", 1, 1, "Independiente"))))

    def test_goal_minutes_are_readable_aloud(self):
        goals = " Goles: Raphinha 1', Raphinha 5', João Cancelo 45'+2'."
        spoken = " ".join(reels.narration(final("Barcelona", 3, 0, "Real Sociedad", goals)))
        self.assertIn("Goles: Raphinha al 1 y al 5; João Cancelo en el descuento.", spoken)

    def test_a_dropped_connection_keeps_the_same_voice(self):
        speakers = []

        class Communicate:
            def __init__(self, text, speaker, **_):
                speakers.append(speaker)

            async def save(self, audio, metadata):
                if len(speakers) < 3:
                    raise ConnectionError

        with (tempfile.TemporaryDirectory() as root, patch.object(reels, "command"), patch.object(reels.time, "sleep"),
              patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=Communicate)})):
            reels._edge("Hola", Path(root) / "voz.wav")
        self.assertEqual(["en-US-AndrewMultilingualNeural"] * 3, speakers)


if __name__ == "__main__":
    unittest.main()
