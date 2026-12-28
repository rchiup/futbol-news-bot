"""Rai, 28 dic 2026: polémico sí, pero que suene a hincha ("¿Bien vendido o error grosero?")."""
import re
import unittest

import copy_lint
import editorial
import graphics
import platform_strategy as strategy
from quality_gate import certainty_error

AMAD = "Romano advierte batacazo: United venderá a Amad Diallo si llega oferta"
SOURCE = ("Romano reveals Man Utd, PSG calls for shock transfer. United don't consider Amad a player up for sale, "
          "but if a good proposal arrives things could happen. No bid, no negotiations.")
CAPTION = ("Fabrizio Romano dijo que el Manchester United podría vender a Amad Diallo si llega una propuesta importante. "
           "PSG, Atlético de Madrid y Milan preguntaron por él, pero no hay ofertas.")


def ask(headline, **row):
    return strategy.hot_hook({"headline": headline, "caption": "x", **row})


class QuestionTests(unittest.TestCase):
    def test_question_fits_what_happened(self):
        for headline, question in (
            (AMAD, "¿Lo venderías o se queda?"),
            ("El United escucharía ofertas por Amad Diallo, que casi no juega", "¿Lo venderías o se queda?"),
            ("Liverpool descarta vender a Gravenberch en enero", "¿Hacen bien o lo venderías?"),
            ("Romano dice que United no vende a Amad Diallo, pero PSG llama", "¿Hacen bien o lo venderías?"),
            ("Boca rechaza oferta de Tigres por Merentiel", "¿Hacen bien o lo venderías?"),
            ("Racing vendió a Maravilla Martínez", "¿Buen negocio o lo regalaron?"),
            ("Liverpool puede fichar a Yankuba Minteh", "¿Lo traerías o ni regalado?"),
            ("Arsenal descarta a Vinicius Jr como objetivo de fichaje", "¿Hacen bien o se van a arrepentir?"),
            ("Santiago Beltrán renueva con River", "¿Se lo ganó o era hora de cambiar?"),
            ("Garnacho quiere salir de Aston Villa", "¿Duele o ya era hora?"),
            ("Maresca critica a Donnarumma", "¿Tiene razón o se pasó?"),
            ("Bayern Munich cae 3-1 ante Hoffenheim", "¿Culpa del DT o de los jugadores?"),
            ("Hull empata 1-1 con Liverpool", "¿Punto ganado o dos perdidos?"),
        ):
            self.assertEqual(ask(headline), question, headline)

    def test_loose_words_do_not_trigger_a_question(self):
        for headline in ("Joao Pedro hunde a Coventry con hat-trick y deja a Chelsea 3-1",
                         "Demichelis analiza la derrota de Argentina ante España",
                         "Perro intenta morder a árbitro en San Lorenzo-Independiente",
                         "Franco Colapinto sorprendió a una kiosquera durante su salida en bicicleta",
                         "River y Rosario Central cuestionan estado del césped",
                         "River lidera en penales a favor",
                         "FIFA iniciará venta de entradas para Copa 2027 el 1 de diciembre",
                         "Boca se coronó campeón hace 50 años",
                         "La Churrería de Funes cierra por crisis económica",
                         "John Egan empata para Hull"):
            self.assertEqual(ask(headline), "", headline)

    def test_caption_word_does_not_trigger_a_question(self):
        self.assertEqual(ask("Iraola no considera a Endo", caption="El fichaje llegó hace dos años."), "")

    def test_defeat_question_is_only_for_football(self):
        self.assertEqual(ask("Zverev cayó ante Alcaraz en la final", sport="TENIS"), "")

    def test_women_players(self):
        self.assertEqual(ask("Arsenal busca a Alessia Russo", caption="La jugadora termina contrato."), "¿La traerías o ni regalada?")

    def test_final_score_names_the_clubs(self):
        def final(a, b):
            return strategy.hot_hook(dict(headline=f"Boca {a}-{b} River", caption="Final.", fixture_final=True,
                                          match_result=[dict(name="Boca", score=a), dict(name="River", score=b)]))
        self.assertEqual(final(1, 2), "¿Ganó bien River o la sacó barata?")
        self.assertEqual(final(2, 0), "¿Fue superior Boca o engaña el resultado?")
        self.assertEqual(final(4, 0), "¿Papelón de River o baile de Boca?")

    def test_vote_questions_split_in_two_short_sides(self):
        questions = [q for table in (strategy.MARKET_QUESTIONS, strategy.STORY_QUESTIONS) for _, q in table if q]
        for question in questions:
            self.assertNotRegex(question, r"(?i)grosero|bien vendido")
            self.assertLessEqual(len(question.split()), 11, question)
            if re.search(r" o ", question) and "acuerdo" not in question:
                self.assertEqual(len(graphics.debate_options(question)), 2, question)


class HeadlineTests(unittest.TestCase):
    def test_batacazo_is_a_result(self):
        self.assertEqual(copy_lint.hype_error(AMAD, CAPTION, SOURCE), "unsupported_batacazo")
        self.assertEqual(copy_lint.lint_error("Batacazo de Riestra: le ganó 2-1 a Racing", "Riestra ganó 2-1.",
                                              "Riestra stunned Racing 2-1"), "")

    def test_translated_headline_goes_back(self):
        self.assertEqual(copy_lint.lint_error("Liverpool recibe respuesta de Barcelona a su oferta por Alejandro Balde",
                                              "Barcelona pide 30 millones.", ""), "translated_phrase")
        self.assertEqual(copy_lint.lint_error("Barcelona le pide 30 millones al Liverpool por Balde",
                                              "Barcelona pide 30 millones.", ""), "")

    def test_blow_needs_a_victim(self):
        self.assertEqual(copy_lint.lint_error("Golpe durísimo de Arsenal: aprueba fichaje de Nusa", "Arsenal aprobó el fichaje.",
                                              "Arsenal green light"), "unsupported_golpe")

    def test_possible_sale_is_not_a_decision(self):
        row = {"title": "Romano reveals Man Utd calls", "caption": CAPTION}
        self.assertEqual(certainty_error(dict(row, headline="United venderá a Amad Diallo si llega oferta")), "possible_transfer_as_fact")
        self.assertEqual(certainty_error(dict(row, headline="El United podría vender a Amad Diallo, que casi no juega")), "")
        self.assertEqual(certainty_error(dict(row, headline="El United no venderá a Amad Diallo")), "open_sale_as_refusal")

    def test_open_door_is_not_a_refusal(self):
        row = {"title": "Romano reveals Man Utd calls", "description": SOURCE, "caption": "Romano contó que PSG preguntó por Amad Diallo."}
        self.assertEqual(certainty_error(dict(row, headline="Romano dice que United no vende a Amad Diallo, pero PSG llama")), "open_sale_as_refusal")
        self.assertEqual(certainty_error(dict(row, headline="El United no vende a Amad Diallo, salvo que llegue una gran oferta")), "")
        self.assertEqual(certainty_error({"title": "Liverpool will not sell Gravenberch", "caption": "El club no negocia.",
                                          "headline": "Liverpool descarta vender a Gravenberch en enero"}), "")

    def test_goal_that_stood_was_not_disallowed(self):
        row = {"title": "Premier League explain why Kai Havertz's controversial goal stood", "caption": "El VAR no intervino."}
        self.assertEqual(certainty_error(dict(row, headline="Kai Havertz anula su gol por VAR y Arsenal empata")), "valid_goal_as_disallowed")
        self.assertEqual(certainty_error(dict(row, headline="La Premier explica por qué no anuló el gol de Havertz")), "")

    def test_prompt_explains_the_words(self):
        prompt = editorial.ai_messages({"title": "x", "description": "y"})[0]["content"]
        for needle in ("NATURALIDAD", "jamás para fichajes", "escucharía ofertas"):
            self.assertIn(needle, prompt)
