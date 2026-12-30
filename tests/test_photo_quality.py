import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
import io
from PIL import Image
import photo_bank as bank
import portraits
from quality_gate import photo_safe


def photo(name, filename, **extra):
    return {"subject": name, "entity_kind": "person", "identity": "wikidata", "license": "cc0", "width": 1200, "height": 1600,
            "commons_filename": filename, "file_page": "https://commons.wikimedia.org/wiki/File:" + filename.replace(" ", "_"),
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/" + filename.replace(" ", "_"), **extra}


class ShapeTests(unittest.TestCase):
    def test_full_body_strip_loses_to_a_portrait(self):
        strip = photo("Viktor Gyokeres", "a.jpg", taken=2025, width=658, height=2607)
        self.assertLess(bank.quality(strip), bank.quality({**strip, "width": 1138, "height": 1818}))


class HeadlinePeopleTests(unittest.TestCase):
    def test_full_name_in_headline_with_surname_in_source(self):
        item = {"title": "En qué anda Tagliafico mientras River negocia", "headline": "River busca a Nicolás Tagliafico"}
        self.assertEqual(bank.entities(item)["personas"], ["Nicolás Tagliafico"])

    def test_bare_surname_takes_first_name_from_the_article(self):
        item = {"title": "Mourinho reaches decision on selling Vinicius to Arsenal", "headline": "Mourinho decide vender a Vinicius al Arsenal",
                "article_context": "Jose Mourinho has reached a decision on selling the winger."}
        self.assertEqual(bank.entities(item)["personas"][0], "Jose Mourinho")

    def test_two_possible_first_names_is_nobody(self):
        item = {"title": "Sánchez se va", "headline": "Sánchez se va",
                "article_context": "Alexis Sánchez habló. También Davinson Sánchez."}
        self.assertEqual(bank.entities(item)["personas"], [])

    def test_name_absent_from_source_is_rejected(self):
        item = {"title": "El entrenador del City analiza cambios", "headline": "Pep Guardiola analiza cambios"}
        self.assertEqual(bank.entities(item)["personas"], [])

    def test_other_person_with_same_surname_is_not_safe(self):
        item = {"title": "Sánchez renueva", "headline": "Davinson Sánchez renueva", "article_context": "Con Alexis Sánchez compartió plantel."}
        self.assertFalse(photo_safe(photo("Alexis Sánchez", "Alexis Sanchez.jpg"), item))
        self.assertTrue(photo_safe(photo("Davinson Sánchez", "Davinson Sanchez.jpg"), item))


class QualityTests(unittest.TestCase):
    def test_charts_and_tiny_photos_are_not_portraits(self):
        self.assertFalse(bank.good_enough(photo("Marcus Rashford", "Marcus Rashford goals by location.png")))
        self.assertFalse(bank.good_enough(photo("X Y", "X Y.jpg", width=400, height=417)))
        self.assertTrue(bank.good_enough(photo("X Y", "X Y 2026.jpg")))

    def test_other_player_or_decades_old_photo_is_rejected(self):
        self.assertFalse(bank.good_enough(photo("Yankuba Minteh", "Carlos Baleba and Yankuba Minteh 24012026 (1).jpg")))
        self.assertFalse(bank.good_enough(photo("Gustavo Costas", "Gustavo costas capitan.jpg", taken=1986)))

    def page(self, title, categories, description=""):
        return {"title": "File:" + title, "imageinfo": [{"extmetadata": {
            "Categories": {"value": categories}, "ImageDescription": {"value": description}}}]}

    def test_namesakes_are_not_the_athlete(self):
        name = "Matías Catalán"
        self.assertFalse(bank.is_this_athlete(self.page("Matías Catalán (actor).jpg", "Matías Catalán|Actors", "football film"), name))
        self.assertFalse(bank.is_this_athlete(self.page("Matías Catalán.jpg", "Matías Catalán", "Chilean man"), name))
        self.assertTrue(bank.is_this_athlete(self.page("Matías Catalán.jpg", "Matías Catalán|Talleres footballers"), name))
        # Another player whose longer name contains this one.
        self.assertFalse(bank.is_this_athlete(self.page("Alexis Sánchez Miño.jpg", "Juan Sánchez Miño|Footballers"), "Alexis Sánchez"))

    def test_known_wrong_photos_stay_out(self):
        for filename in ("Matías Catalán (actor).jpg", "Tiger Woods 2026 mugshot 2.jpg", "Endrick Water Beach - geograph.org.uk - 8070323.jpg"):
            self.assertFalse(bank.good_enough(photo("X Y", filename)))

    def test_only_the_persons_own_pages_confirm_who_it_is(self):
        stranger = photo("Unai Emery", "Unai Emery Manager.jpg", taken=2023)
        del stranger["identity"]
        self.assertFalse(bank.good_enough(stranger))
        real = dict(stranger, commons_filename="Unai Emery 2025.jpg")
        links = {"entities": {"Q1": {"sitelinks": {"enwiki": {"title": "Unai Emery"}}}}}
        usage = {"query": {"pages": {
            "1": {"title": "File:Unai Emery Manager.jpg", "globalusage": [{"wiki": "en.wikipedia.org", "title": "Manager_(football)"}]},
            "2": {"title": "File:Unai Emery 2025.jpg", "globalusage": [{"wiki": "en.wikipedia.org", "title": "Unai_Emery"}]}}}}
        with patch.object(bank, "claims_for", return_value={}), patch.object(bank, "commons_photos", return_value=[stranger, real]), \
             patch.object(bank, "_get_json", side_effect=[links, usage]):
            found = bank.find_entity_photo("Unai Emery", "person", qid="Q1")
        self.assertEqual((found["commons_filename"], found["identity"], found.get("alternatives")), ("Unai Emery 2025.jpg", "wikipedia", None))

    def test_nobody_is_champion_for_being_favourite(self):
        import graphics
        self.assertNotEqual(graphics.kicker_for({"headline": "Unai Emery dice que Liverpool es favorito al título"}), "CAMPEÓN")
        self.assertEqual(graphics.kicker_for({"headline": "Boca gana 3-0 y se corona campeón"}), "CAMPEÓN")

    def test_childhood_photo_is_not_used(self):
        claims = {"P569": [{"mainsnak": {"datavalue": {"value": {"time": "+2006-01-02T00:00:00Z"}}}}]}
        kid, adult = photo("C E", "C E 2017.jpg", taken=2017), photo("C E", "C E 2025.jpg", taken=2025)
        with patch.object(bank, "claims_for", return_value=claims), \
                patch.object(bank, "used_in_biography", side_effect=lambda names, *_: set(names)):
            with patch.object(bank, "commons_photos", return_value=[kid]):
                self.assertIsNone(bank.find_entity_photo("C E", "person", qid="Q1"))
            with patch.object(bank, "commons_photos", return_value=[kid, adult]):
                self.assertEqual(bank.find_entity_photo("C E", "person", qid="Q1")["taken"], 2025)

    def test_photo_in_another_clubs_shirt_goes_last(self):
        teams = [{"names": ["chelsea"], "role": "coach", "from": "2024-07", "to": "2026-01", "national": False}]
        chelsea = photo("Enzo Maresca", "Enzo maresca chelsea gent 2024.jpg", taken=2024, teams=teams)
        plain = photo("Enzo Maresca", "Enzo Maresca 2024.jpg", taken=2024, teams=teams, width=700, height=900)
        info = {**chelsea, "alternatives": [plain]}
        for n in range(6):
            item = {"id": str(n), "title": "Enzo Maresca duda de sumar refuerzos para el Manchester City"}
            self.assertEqual(bank.options(info, item)[0]["commons_filename"], "Enzo Maresca 2024.jpg")

    def test_club_as_visual_subject_is_not_a_person(self):
        item = {"title": "Manchester City juega ante Everton", "visual_subject": "Manchester City"}
        self.assertEqual(bank.entities(item)["personas"], [])

    def test_recent_sharp_photo_becomes_primary_and_old_one_is_not_rotated_in(self):
        old = photo("Mauricio Pochettino", "Mauricio Pochettino 2016.jpg", width=560, height=700)
        year = str(bank.datetime.now().year)
        new = photo("Mauricio Pochettino", f"Mauricio Pochettino {year}.jpg")
        store = {}
        bank.remember(store, old)
        bank.remember(store, dict(new, search_version=bank.SEARCH_VERSION))
        entry = store["person:mauricio pochettino"]
        self.assertEqual(entry["commons_filename"], new["commons_filename"])
        self.assertEqual(entry["search_version"], bank.SEARCH_VERSION)
        for n in range(8):
            item = {"id": str(n), "title": "Mauricio Pochettino habla"}
            self.assertEqual(bank.options(entry, item)[0]["commons_filename"], new["commons_filename"])

    def test_stadium_only_for_a_club_in_the_headline(self):
        stadium = dict(photo("Tottenham", "Tottenham Stadium"), entity_kind="club")
        self.assertTrue(bank.club_photo_fits(stadium, {"headline": "Tottenham gana en casa"}))
        self.assertFalse(bank.club_photo_fits(stadium, {"headline": "Perry Groves critica a Arsenal"}))
        self.assertFalse(bank.club_photo_fits(dict(stadium, commons_filename="Dolphins v Jaguars Tottenham Stadium"), {"headline": "Tottenham gana"}))

    def test_clubs_are_not_people(self):
        row = {"id": "Q1", "label": "Central Córdoba", "description": "Argentine football club"}
        with patch.object(bank, "_get_json", return_value={"search": [row]}):
            self.assertIsNone(bank.resolve("Central Córdoba", "person", None))
        row = {"id": "Q2", "label": "Mikel Arteta", "description": "Spanish association football manager and former player"}
        with patch.object(bank, "_get_json", return_value={"search": [row]}):
            self.assertEqual(bank.resolve("Mikel Arteta", "person", None), "Q2")


class WaitTests(unittest.TestCase):
    def test_story_waits_three_runs_only_when_throttled(self):
        import editorial
        item = {"id": "x", "photo_used": False, "visual_entities": {"personas": ["Lautaro Martínez"]}}
        self.assertFalse(editorial.wait_for_photo(item, False))
        self.assertEqual([editorial.wait_for_photo(item, True) for _ in range(4)], [True, True, True, False])
        self.assertFalse(editorial.wait_for_photo({"id": "y", "photo_used": True, "visual_entities": {"personas": ["A B"]}}, True))
        self.assertFalse(editorial.wait_for_photo({"id": "z", "visual_entities": {"personas": []}}, True))


class DownloadTests(unittest.TestCase):
    def test_prefers_a_standard_thumbnail_over_the_original(self):
        base = "https://upload.wikimedia.org/wikipedia/commons/"
        self.assertEqual(portraits.download_urls(base + "a/ab/X.jpg?utm=1", 2000)[:2], [base + "thumb/a/ab/X.jpg/1280px-X.jpg", base + "a/ab/X.jpg"])
        self.assertEqual(portraits.download_urls(base + "thumb/a/ab/X.jpg/1920px-X.jpg", 4000)[1], base + "a/ab/X.jpg")
        self.assertEqual(portraits.download_urls(base + "a/ab/X.jpg", 700)[0], base + "a/ab/X.jpg")

    def test_waits_after_429_then_serves_from_cache(self):
        data = io.BytesIO()
        Image.new("RGB", (800, 1000), "red").save(data, "JPEG")
        busy = Mock(status_code=429, headers={"Retry-After": "3"})
        good = Mock(status_code=200, headers={}, content=data.getvalue())
        session = Mock(get=Mock(side_effect=[busy, good]))
        info = photo("X Y", "X.jpg", width=800)
        with TemporaryDirectory() as root, patch.dict("os.environ", {"PHOTO_CACHE": root + "/cache"}), patch.object(portraits.time, "sleep") as sleep:
            portraits.download_portrait(info, Path(root) / "a.jpg", session)
            sleep.assert_called_once_with(3)
            portraits.download_portrait(info, Path(root) / "b.jpg", session)
            self.assertEqual(session.get.call_count, 2)
            self.assertTrue((Path(root) / "b.jpg").exists())



class FullPhotoTests(unittest.TestCase):
    def render(self, size, subject=None):
        import graphics
        with TemporaryDirectory() as folder:
            path = Path(folder) / "p.png"
            Image.new("RGB", size, (200, 40, 40)).save(path)
            with patch.object(graphics, "_find_subject", return_value=subject):
                return graphics._full_photo(path)

    def test_photo_reaches_both_edges_and_fades_under_the_headline(self):
        for size in ((1920, 1280), (1200, 1600), (900, 900), (600, 1500)):
            card = self.render(size)
            self.assertEqual(card.size, (1080, 1350))
            for x in (0, 540, 1079):
                self.assertEqual(card.getpixel((x, 400))[:3], (200, 40, 40))
        self.assertNotEqual(self.render((1920, 1280)).getpixel((540, 1300))[:3], (200, 40, 40))

    def test_person_at_one_side_stays_in_the_picture(self):
        import graphics
        with TemporaryDirectory() as folder:
            path = Path(folder) / "p.png"
            image = Image.new("RGB", (2000, 1000), (90, 90, 90))
            image.paste((0, 250, 0), (1750, 200, 1900, 900))
            image.save(path)
            with patch.object(graphics, "_find_subject", return_value=(1750, 200, 1900, 900, 1825.0)):
                card = graphics._full_photo(path).convert("RGB")
        self.assertTrue(any(card.getpixel((x, 400))[1] > 200 for x in range(0, 1080, 10)))

if __name__ == "__main__":
    unittest.main()
