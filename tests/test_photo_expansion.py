import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import editorial
import photo_bank as bank
import portraits


class PhotoExpansionTests(unittest.TestCase):
    def setUp(self):
        self.photo = dict(subject="Lionel Messi", entity_kind="person", entity_qid="Q615", identity="wikidata",
                          file_page="https://commons.wikimedia.org/wiki/File:Messi.jpg",
                          image_url="https://upload.wikimedia.org/wikipedia/commons/a/aa/Messi.jpg",license="cc0")
        self.row = dict(title="Lionel Messi gana el partido",visual_subject="Lionel Messi",id="goal",
                        visual_entities={"personas":[]},sport="FUTBOL")

    def test_rotate_and_keep_identity(self):
        b={}
        self.assertTrue(bank.remember(b,self.photo))
        self.assertFalse(bank.remember(b,self.photo))
        self.assertFalse(bank.remember(b,dict(self.photo,entity_qid="Q999")))
        for i in range(7):
            bank.remember(b,dict(self.photo,file_page=self.photo["file_page"]+str(i),image_url=self.photo["image_url"]+str(i)))
        choices=list(bank.cached_options(self.row,b))
        self.assertEqual(len(choices),6)
        self.assertEqual(choices,list(bank.cached_options(self.row,b)))
        self.assertEqual([],list(bank.cached_options(dict(self.row,title="Cristiano Ronaldo gana"),b)))

    def test_failed_first_download_uses_second_file(self):
        backup=dict(self.photo,image_url=self.photo["image_url"]+"2")
        with TemporaryDirectory() as root, patch.object(editorial,"ROOT",Path(root)), patch.object(editorial,"pick_curated",return_value=self.photo), patch.object(editorial,"cached_options",return_value=[self.photo, backup]), patch.object(editorial,"download_portrait",side_effect=[ValueError(),Path(root)/"b.jpg"]), patch.object(editorial,"render_card"):
            editorial.make_card(self.row,lookup=True)
            self.assertEqual(self.row["portrait_info"],backup)
            self.assertTrue(self.row["photo_used"])

    def test_free_index_is_not_an_invented_cc_license(self):
        page = dict(title="Lionel Messi",extract="Lionel Messi es un futbolista argentino.",
                    original={"source":self.photo["image_url"]},pageimage="Messi.jpg",pageprops={"wikibase_item":"Q615"})
        image = dict(mime="image/jpeg",url=self.photo["image_url"],width=1000,height=1200,extmetadata={})
        with patch.object(bank,"_get_json",return_value={"query":{"pages":{"1":page}}}), patch.object(portraits,"_get_json",return_value={"query":{"pages":{"1":{"imageinfo":[image]}}}}):
            p=bank.wiki_portrait("Lionel Messi")
            self.assertTrue(portraits.reusable_rights(p))
            self.assertNotIn("CC BY", portraits.photo_attribution(p))
            self.assertIsNone(portraits._check_commons_file("Lionel Messi","Q615","Messi.jpg"))
            image["extmetadata"]={"LicenseShortName":{"value":"CC BY-NC 4.0"}}
            self.assertIsNone(bank.wiki_portrait("Lionel Messi"))
            image["extmetadata"]={"LicenseShortName":{"value":"CC BY-SA 4.0"},"Artist":{"value":"Juan Pérez"}}
            p=bank.wiki_portrait("Lionel Messi")
            self.assertIn("url_from_name",p["inferred_metadata"])
            self.assertIn("Juan Pérez",portraits.photo_attribution(p))
            page["pageprops"]["disambiguation"]=""
            self.assertIsNone(bank.wiki_portrait("Lionel Messi"))
