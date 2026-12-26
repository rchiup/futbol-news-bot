import unittest
from datetime import datetime,timezone
from unittest.mock import patch
import narrative as n
import reels
import social_learning as learning

NOW=datetime.now(timezone.utc)
def row():
    return dict(id="var27",headline="El VAR cambia el resultado del partido",caption="El árbitro revisó el penal en el VAR. La decisión llegó en el último minuto del partido.",video_style="youtube",narrative_network="youtube")


class Narrative(unittest.TestCase):
    def test_safe(self):
        self.assertEqual(len(n.drafts(row(),"youtube")),3)
        for extra in [dict(match_result=[1,2]),dict(archive_era=True),dict(headline="Denuncia contra el árbitro")]:
            self.assertFalse(n.drafts({**row(),**extra},"youtube"))
        self.assertFalse(n.drafts({**row(),"headline":"El club podría fichar un delantero"},"tiktok"))

    def test_networks_and_cache(self):
        for network in ("youtube","facebook","tiktok"):
            story=row()
            story.update(video_style="tiktok" if network=="tiktok" else "youtube",narrative_network=network)
            if network=="tiktok":
                story["short_script"]=n.strategy.tiktok_script(story)
            def critic(r,p,opts):
                return {k:[97 if k=="debate" else 89]*8 for k in opts},"test"
            with patch.object(n,"critique",side_effect=critic) as mock:
                for i in range(20):
                    story["id"]=str(i)
                    story.pop("narrative",None)
                    n.prepare(story,network,NOW)
                    if mock.called: break
                n.prepare(story,network,NOW)
                self.assertEqual(mock.call_count,1)
            script=" ".join(reels.narration(story))
            self.assertIn(story["caption"],script)
            self.assertEqual(script.count("?"),1)
            self.assertTrue(script.endswith("…"))
            self.assertFalse(n.selected({**story,"video_style":"instagram"}))
            self.assertFalse(n.selected({**story,"caption":"Otra cosa."}))

    def test_repair(self):
        story=row()
        def reviewer(r,p,opts):
            return {k:[95 if k=="giro" else 50]*8 for k in opts},"test"
        with patch.object(n,"critique",side_effect=reviewer):
            for i in range(20):
                story["id"]=str(i)
                story.pop("narrative",None)
                n.prepare(story,"youtube",NOW)
                if n.selected(story): break
        self.assertIn("VAR. ¿",n.selected(story))
        self.assertEqual(story["narrative"]["youtube"]["kind"],"giro")

    def test_matching(self):
        story=row()
        story.update(narrative={"tiktok":{"kind":"dato","arm":"test"}},direct_tiktok_url="https://www.tiktok.com/@test/video/1234567890")
        samples={"tiktok:1234567890":{"platform":"tiktok"},"tiktok:1234567891":{"platform":"tiktok"}}
        learning.label_external([story],samples)
        self.assertEqual(samples["tiktok:1234567890"]["narrative"],"dato")
        self.assertNotIn("trial",samples["tiktok:1234567891"])
        self.assertFalse(learning.trial_labels(story,"instagram"))

    def test_review_router_and_rejection(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import Mock
        import os,json
        opts=n.drafts(row(),"youtube")
        # state() binds its default path at import time. Isolate both routing and writes.
        read_state = n.free_llm.state
        with (
            TemporaryDirectory() as d,
            patch.object(n.free_llm, "USAGE", Path(d) / "log.json"),
            patch.object(n.free_llm, "state", lambda path=None: read_state(path or n.free_llm.USAGE)),
            patch.dict(os.environ, {"GROQ_API_KEY": "mock", "FREE_LLM_ORDER": "groq"}),
            patch.object(n.requests, "post") as post,
            patch.object(n, "_calls", 0),
        ):
            answer=Mock()
            post.return_value=answer
            answer.json.return_value={"choices":[{"message":{"content":json.dumps({k:[91]*8 for k in opts})}}]}
            self.assertEqual(n.critique(row(),"youtube",opts)[0]["dato"],[91]*8)
            answer.json.return_value={"choices":[{"message":{"content":'{"dato":[999]}'}}]}
            with self.assertRaises(n.free_llm.ContentRejected):
                n.critique(row(),"youtube",opts)

    def test_control_is_original_and_cohorts_are_separate(self):
        story=row()
        with patch.object(n,"critique",return_value=None):
            for i in range(100):
                story["id"]=str(i)
                story.pop("narrative",None)
                n.prepare(story,"youtube",NOW)
                if story["narrative"]["youtube"]["arm"]=="control": break
        self.assertFalse(n.selected(story))
        data={}
        learning.remember(data,"youtube","123",story,{"views":99},NOW,50)
        self.assertEqual(data["observations"]["youtube:123"]["trial"],"control")
        self.assertIn("narrative=original",learning.terms(data["observations"]["youtube:123"]))
        learning.remember(data,"instagram","456",story,{"views":99},NOW,50)
        self.assertNotIn("trial",data["observations"]["instagram:456"])
