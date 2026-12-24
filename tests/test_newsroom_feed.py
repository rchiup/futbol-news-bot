import unittest
from newsroom_feed import stories
from social_learning import candidate_model


class Newsroom(unittest.TestCase):
    def test_public_only(self):
        row=dict(status="published",instagram_media_id="one",id="one",headline="Boca gana",caption="Boca ganó el partido.",posted_at="2026-12-24T10:00:00Z",source_url="https://example.com/report",article_context="private")
        self.assertEqual(len(stories([row])),1)
        self.assertNotIn("private",str(stories([row])))
        for change in (dict(status="draft"),dict(quality_hold="held"),dict(source_url="javascript:bad"),dict(instagram_media_id=None)):
            self.assertFalse(stories([dict(row,**change)]))

    def test_time_validation(self):
        rows=[dict(topic="messi" if i%2 else "chile",views=500 if i%2 else 1,at="2026-12-01T00:00:00Z") for i in range(120)]
        self.assertFalse(candidate_model(rows[:50])["active"])
        self.assertTrue(candidate_model(rows)["active"])
        for row in rows[-24:]:
            row["views"]=1 if row["views"]==500 else 500
        self.assertFalse(candidate_model(rows)["active"])
