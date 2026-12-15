import unittest
from unittest.mock import Mock, patch

import warm_photo_bank as w


class SparqlBackoffTests(unittest.TestCase):
    def _response(self, status, payload=None, retry_after=None):
        r = Mock()
        r.status_code = status
        r.headers = {"Retry-After": retry_after} if retry_after else {}
        r.json.return_value = payload or {}
        r.raise_for_status.side_effect = None if status < 400 else Exception(f"HTTP {status}")
        return r

    def test_retries_after_rate_limit_then_returns_rows(self):
        session = Mock()
        rows = {"results": {"bindings": [{"person": {"value": "Q1"}}]}}
        session.get.side_effect = [self._response(429, retry_after="1"), self._response(200, rows)]
        with patch.object(w.time, "sleep") as sleep:
            self.assertEqual(w.sparql("SELECT 1", session), rows["results"]["bindings"])
        sleep.assert_called_once_with(1)

    def test_gives_up_after_attempts(self):
        session = Mock()
        session.get.side_effect = [self._response(500), self._response(500), self._response(500)]
        with patch.object(w.time, "sleep"), self.assertRaises(Exception):
            w.sparql("SELECT 1", session)

    def test_roster_query_only_current_players(self):
        session = Mock()
        search = self._response(200, {"search": [{"id": "Q18752", "label": "Argentine Primera División",
                                                    "description": "top football league in Argentina"}]})
        session.get.side_effect = [search, self._response(200, {"results": {"bindings": []}})]
        w.discover_roster("Argentine Primera División", session=session)
        query = session.get.call_args_list[1].kwargs["params"]["query"]
        self.assertIn("FILTER NOT EXISTS { ?membership pq:P582 ?end. }", query)
        self.assertIn("YEAR(?born) >= 1975", query)
        self.assertNotIn("ORDER BY", query)


if __name__ == "__main__":
    unittest.main()
