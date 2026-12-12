import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock
import publish_cooldowns as c
class CooldownTests(unittest.TestCase):
    def tearDown(self):
        c.configure([])
    def test_retry_after_persisted(self):
        queue=[{}]
        c.configure(queue)
        now=datetime.now(timezone.utc)
        self.assertTrue(c.observe("buffer",Mock(status_code=429,headers={"Retry-After":"1800"}),now))
        c.configure(queue)
        self.assertFalse(c.available("buffer",now))
        self.assertTrue(c.available("zernio",now))
        self.assertTrue(c.available("buffer",now+timedelta(minutes=31)))
    def test_non_429(self):
        c.configure([{}])
        self.assertFalse(c.observe("buffer",Mock(status_code=200,headers={}),datetime.now(timezone.utc)))
        self.assertTrue(c.available("buffer"))

    def test_restored_capacity_does_not_override_new_429(self):
        now = datetime.now(timezone.utc)
        queue = [{"provider_cooldowns":{"buffer":(now+timedelta(days=10)).isoformat()}}]
        c.configure(queue)
        check = Mock(return_value=True)
        c.recheck_buffer(now, check)
        self.assertTrue(c.available("buffer",now))
        c.observe("buffer", Mock(status_code=429, headers={"Retry-After":"86400"}), now)
        c.configure(queue)
        c.recheck_buffer(now,check)
        check.assert_called_once()
        self.assertFalse(c.available("buffer",now))

    def test_failed_probe_preserves_pause_across_runs(self):
        now = datetime.now(timezone.utc)
        queue = [{"provider_cooldowns":{"buffer":(now+timedelta(days=10)).isoformat()}}]
        check = Mock(return_value=False)
        for _ in range(2):
            c.configure(queue)
            c.recheck_buffer(now,check)
        check.assert_called_once()
        self.assertFalse(c.available("buffer",now))
