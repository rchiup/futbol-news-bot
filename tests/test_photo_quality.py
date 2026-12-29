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
    return {"subject": name, "entity_kind": "person", "license": "cc0", "width": 1200, "height": 1600,
            "commons_filename": filename, "file_page": "https://commons.wikimedia.org/wiki/File:" + filename.replace(" ", "_"),
            "image_url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/" + filename.replace(" ", "_"), **extra}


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

    def test_clubs_are_not_people(self):
        row = {"id": "Q1", "label": "Central Córdoba", "description": "Argentine football club"}
        with patch.object(bank, "_get_json", return_value={"search": [row]}):
            self.assertIsNone(bank.resolve("Central Córdoba", "person", None))
        row = {"id": "Q2", "label": "Mikel Arteta", "description": "Spanish association football manager and former player"}
        with patch.object(bank, "_get_json", return_value={"search": [row]}):
            self.assertEqual(bank.resolve("Mikel Arteta", "person", None), "Q2")


class DownloadTests(unittest.TestCase):
    def test_waits_after_429_then_serves_from_cache(self):
        data = io.BytesIO()
        Image.new("RGB", (800, 1000), "red").save(data, "JPEG")
        busy = Mock(status_code=429, headers={"Retry-After": "3"})
        good = Mock(status_code=200, headers={}, content=data.getvalue())
        session = Mock(get=Mock(side_effect=[busy, good]))
        info = photo("X Y", "X.jpg")
        with TemporaryDirectory() as root, patch.dict("os.environ", {"PHOTO_CACHE": root + "/cache"}), patch.object(portraits.time, "sleep") as sleep:
            portraits.download_portrait(info, Path(root) / "a.jpg", session)
            sleep.assert_called_once_with(3)
            portraits.download_portrait(info, Path(root) / "b.jpg", session)
            self.assertEqual(session.get.call_count, 2)
            self.assertTrue((Path(root) / "b.jpg").exists())


if __name__ == "__main__":
    unittest.main()
