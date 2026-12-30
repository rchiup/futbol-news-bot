import unittest
from unittest.mock import patch
import photo_bank
import shirts

NOW = "2026-08"


def team(name, start, end="", national=False, role="player"):
    return {"names": [name], "from": start, "to": end, "national": national, "role": role}


ROGERS = [team("chelsea", NOW), team("aston villa", "2024-02", "2026-08"), team("england national football team", "2024-11", national=True)]


def photo(filename, **extra):
    return {"subject": "Morgan Rogers", "entity_kind": "person", "identity": "wikidata", "license": "cc0", "width": 1200, "height": 1600,
            "commons_filename": filename, "file_page": "https://commons.wikimedia.org/wiki/File:" + filename.replace(" ", "_"),
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/" + filename.replace(" ", "_"), "teams": ROGERS, **extra}


VILLA = photo("Morgan Rogers April 2026.jpg", taken=2026, taken_on="2026-04")
CHELSEA = photo("Morgan Rogers October 2026.jpg", taken=2026, taken_on="2026-10")
ENGLAND = photo("Morgan_Rogers_England_v_Panama_27_June_26-144_(cropped).jpg", taken=2026, taken_on="2026-06")
CLUB_NEWS = {"id": "1", "category": "ACTUALIDAD", "title": "Morgan Rogers leaks Chelsea team news",
             "headline": "Morgan Rogers filtra alineación del Chelsea", "visual_entities": {"clubes": ["Chelsea", "Arsenal"]}}
NATIONAL_NEWS = {"id": "1", "category": "SELECCIONES", "title": "Morgan Rogers, titular en Inglaterra"}


class ShirtTests(unittest.TestCase):
    def test_club_news_wants_the_current_club(self):
        self.assertEqual(shirts.suits(CHELSEA, CLUB_NEWS), 3)
        self.assertEqual(shirts.suits(ENGLAND, CLUB_NEWS), -1)
        self.assertIsNone(shirts.suits(VILLA, CLUB_NEWS))

    def test_national_news_wants_the_national_side(self):
        self.assertEqual(shirts.suits(ENGLAND, NATIONAL_NEWS), 3)
        self.assertEqual(shirts.suits(CHELSEA, NATIONAL_NEWS), 0)
        self.assertIsNone(shirts.suits(VILLA, NATIONAL_NEWS))

    def test_new_signing_may_wear_the_old_shirt(self):
        item = {"category": "FICHAJES", "title": "Chelsea sign Morgan Rogers from Aston Villa"}
        self.assertEqual(shirts.suits(VILLA, item), 0)
        self.assertEqual(shirts.suits(CHELSEA, item), 3)

    def test_rumour_shows_the_club_the_player_is_at(self):
        item = {"category": "FICHAJES", "title": "Arsenal want Morgan Rogers"}
        self.assertEqual(shirts.suits(CHELSEA, item), 3)

    def test_outdated_teams_do_not_overrule_the_story(self):
        old = [team("aston villa", "2024-02")]
        self.assertIsNone(shirts.suits({**VILLA, "teams": old}, CLUB_NEWS))

    def test_unknown_shirt_and_other_sports_are_left_alone(self):
        self.assertEqual(shirts.suits(photo("Morgan Rogers.jpg"), CLUB_NEWS), 1)
        self.assertEqual(shirts.suits(VILLA, {**CLUB_NEWS, "sport": "F1"}), 1)

    def test_coach_photo_is_refused_only_when_the_file_names_the_other_club(self):
        teams = [team("manchester city", "2026-07", role="coach"), team("chelsea", "2024-07", "2026-01", role="coach")]
        item = {"title": "Enzo Maresca duda de sumar refuerzos para el Manchester City"}
        self.assertIsNone(shirts.suits(photo("Enzo maresca chelsea gent 2024.jpg", taken_on="2024-10", teams=teams), item))
        self.assertEqual(shirts.suits(photo("Enzo Maresca 20042025 (3).jpg", taken_on="2025-04", teams=teams), item), 0)

    def test_club_world_cup_is_club_football(self):
        self.assertEqual(shirts.worn(photo("Rogers 2025 FIFA Club World Cup.jpg", taken_on="2026-10"), ROGERS)[0], "club")

    def test_selection_picks_by_shirt_and_keeps_one_of_each(self):
        store = {}
        photo_bank.remember(store, {**ENGLAND, "alternatives": [VILLA, dict(VILLA, commons_filename="b.jpg", file_page="b", image_url=VILLA["image_url"] + "b"), CHELSEA]})
        entry = store["person:morgan rogers"]
        for n in range(6):
            self.assertEqual(photo_bank.options(entry, {**CLUB_NEWS, "id": str(n)})[0]["commons_filename"], CHELSEA["commons_filename"])
            self.assertEqual(photo_bank.options(entry, {**NATIONAL_NEWS, "id": str(n)})[0]["commons_filename"], ENGLAND["commons_filename"])

    def test_teams_are_read_with_their_dates(self):
        def claim(qid, start, end=None):
            when = lambda t: [{"datavalue": {"value": {"time": f"+{t}-00T00:00:00Z"}}}]
            return {"mainsnak": {"datavalue": {"value": {"id": qid}}}, "qualifiers": {"P580": when(start), **({"P582": when(end)} if end else {})}}
        answer = {"entities": {"Q1": {"labels": {"en": {"value": "Chelsea F.C."}}}, "Q2": {"labels": {"en": {"value": "Aston Villa F.C."}}},
                               "Q3": {"labels": {"en": {"value": "England national association football team"}}}}}
        with patch.object(shirts, "_get_json", return_value=answer):
            teams = shirts.teams_from_claims({"P54": [claim("Q2", "2024-02", "2026-08"), claim("Q1", "2026-08"), claim("Q3", "2024-11")]}, None)
        self.assertEqual([(t["names"], t["from"], t["to"], t["national"]) for t in teams],
                         [(["chelsea"], "2026-08", "", False), (["england national association team"], "2024-11", "", True), (["aston villa"], "2024-02", "2026-08", False)])


if __name__ == "__main__":
    unittest.main()
