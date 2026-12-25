import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import editor_approval
import editorial
import remote_control as rc

NOW = "2026-12-25T15:00:00+00:00"


def story(**extra):
    return {"id": "s1", "status": "draft", "sport": "FUTBOL", "title": "Boca Juniors gana el clásico ante River Plate",
            "description": "Boca Juniors ganó el clásico ante River Plate en La Bombonera con gol de Merentiel.",
            "headline": "Boca Juniors gana el clásico ante River Plate", "caption": "Boca Juniors ganó el clásico ante River Plate.",
            "source_url": "https://example.com/a", "published_at": NOW, **extra}


class RemoteControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def send(self, queue, *orders):
        path = self.folder / "orders.json"
        path.write_text(json.dumps([{"id": i, "type": t, "args": a, "created_at": NOW} for i, t, a in orders]))
        with patch.dict(os.environ, {"REMOTE_ORDERS_FILE": str(path)}):
            return rc.apply(queue, self.folder, editorial.owner_copy_problem, editorial.owner_story_labels, lambda: None)

    def results(self):
        return rc.load_state(self.folder)["results"]

    def test_decisions_once_and_older_issue_does_not_return(self):
        row = story(editor_decisions={"instagram": {"action": "approve", "issue": 7}})
        self.send([row], (10, "decidir", {"id": "s1", "accion": "rechazar"}))
        old = [{"number": 7, "user": {"login": "rchiup"}, "title": "EDITOR approve instagram s1"}]
        editor_approval.apply([row], old)
        self.assertEqual(editor_approval.action(row, "instagram"), "reject")
        editor_approval.apply([row], [{**old[0], "number": 8}])
        self.send([row], (10, "decidir", {"id": "s1", "accion": "rechazar"}))
        self.assertEqual(editor_approval.action(row, "instagram"), "approve")
        self.assertEqual(len(self.results()), 1)

    def test_sent_platforms_are_not_touched(self):
        row = story(status="published", instagram_media_id="1")
        self.send([row], (1, "decidir", {"id": "s1", "accion": "rechazar", "redes": ["instagram"]}),
                  (2, "decidir", {"id": "s1", "accion": "aprobar"}))
        self.assertNotIn("instagram", row["editor_decisions"])
        self.assertEqual([r["ok"] for r in self.results()], [False, True])

    def test_edit_passes_the_same_quality_checks(self):
        row = story()
        self.send([row], (1, "editar", {"id": "s1", "titular": "Boca Juniors se queda con el clásico ante River"}),
                  (2, "editar", {"id": "s1", "titular": "Boca Juniors gana 7-0 el clásico ante River Plate"}),
                  (3, "editar", {"id": "s1", "texto": "Boca Juniors ganó. Más en https://spam.example"}),
                  (4, "editar", {"id": "nope", "texto": "x"}))
        self.assertEqual([r["ok"] for r in self.results()], [True, False, False, False])
        self.assertEqual(row["headline"], "Boca Juniors se queda con el clásico ante River")
        self.assertEqual(row["text_before_owner_edit"]["headline"], "Boca Juniors gana el clásico ante River Plate")

    def test_add_story(self):
        args = {"titular": "Boca Juniors gana el clásico ante River Plate", "texto": "Boca Juniors ganó el clásico ante River Plate.",
                "titulo_fuente": story()["title"], "datos_fuente": story()["description"], "fuente_url": "https://www.ole.com.ar/x"}
        queue = []
        self.send(queue, (5, "agregar", args), (6, "agregar", args), (7, "agregar", {**args, "fuente_url": "https://b.cl/y", "publicar_pronto": True}))
        self.assertEqual([r["ok"] for r in self.results()], [True, False, True])
        self.assertEqual((queue[0]["id"], queue[0]["source"], queue[0]["sport"]), ("manual-mcp-5", "ole.com.ar", "FUTBOL"))
        self.assertFalse(editor_approval.action(queue[0], "instagram"))
        self.assertEqual(editor_approval.action(queue[1], "instagram"), "approve")

    def test_pause_persists_without_the_worker_and_bad_orders_are_harmless(self):
        self.assertTrue(self.send([], (1, "pausa", {"pausar": True}), (2, "otra", {}), (3, "decidir", {})))
        self.assertTrue(rc.apply([], self.folder, None, None, None))
        self.assertFalse(self.send([], (4, "pausa", {"pausar": False})))
        self.assertEqual([r["ok"] for r in self.results()], [True, False, False, True])

    def test_paused_run_publishes_nothing(self):
        queue = self.folder / "queue.json"
        queue.write_text(json.dumps([story()]))
        (self.folder / rc.STATE).write_text(json.dumps({"last_id": 1, "paused": True}))
        with patch.object(editorial, "QUEUE", queue), patch.object(editorial, "PREVIEWS", self.folder / "p"), \
                patch.object(editorial, "fetch_candidates", return_value=[]), patch.object(editorial, "make_card"), \
                patch.dict(os.environ, {"ENABLE_PUBLISH": "true", "AUTO_APPROVE": "true", "REMOTE_ORDERS_FILE": ""}):
            stats = editorial.run(datetime(2026, 12, 25, 15, 30, tzinfo=timezone.utc), session=MagicMock())
        self.assertEqual((stats["published"], stats["auto_publish_enabled"]), (0, False))

    def test_network_failure_never_raises(self):
        with patch.dict(os.environ, {"ACTIONS_ID_TOKEN_REQUEST_URL": ""}):
            os.environ.pop("ACTIONS_ID_TOKEN_REQUEST_URL")
            rc.main("fetch")
        session = MagicMock()
        session.get.return_value.status_code = 500
        session.get.return_value.json.return_value = {"value": "t"}
        with patch.dict(os.environ, {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://x", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "y",
                                     "REMOTE_ORDERS_FILE": str(self.folder / "o.json")}):
            rc.main("fetch", session)
        self.assertFalse((self.folder / "o.json").exists())

    def test_snapshot_is_compact_and_tolerates_missing_files(self):
        self.assertEqual(rc.snapshot(self.folder)["noticias"], [])
        (self.folder / "queue.json").write_text(json.dumps([story(instagram_media_id="1", posted_at=NOW)]))
        shot = rc.snapshot(self.folder, datetime(2026, 12, 25, 16, tzinfo=timezone.utc))
        self.assertEqual(shot["publicadas_24h"]["instagram"], 1)


if __name__ == "__main__":
    unittest.main()
