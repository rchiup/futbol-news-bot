from unittest import TestCase
from news_novelty import same_story


class ArchiveDates(TestCase):
    def test_news_and_retrospective(self):
        old = dict(archive_era="Madrid 2018", headline="River y Boca cerraron una era", source_url="archive")
        new = dict(headline="River y Boca se disputan la clasificación al Mundial de Clubes 2029")
        self.assertFalse(same_story(old,new))
        self.assertFalse(same_story(new,old))
        self.assertTrue(same_story(old,dict(new,source_url="archive")))
