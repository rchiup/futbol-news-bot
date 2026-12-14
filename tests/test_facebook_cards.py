import unittest
from unittest.mock import Mock
from pathlib import Path
import requests
import facebook_direct as fb


class Cards(unittest.TestCase):
    def test_rotation(self):
        rows = []
        for i in range(10):
            rows.append(dict(facebook_format=fb.next_format(rows), direct_facebook_page_id=fb.DIFUNDAMOS,
                             direct_facebook_status="published"))
        self.assertEqual([sum(x["facebook_format"] == k for x in rows) for k in ("photo","album","reel")],[7,2,1])

    def test_single_feed_and_no_retry(self):
        for n in (1,2):
            for timeout in (True,False):
                s = Mock()
                response = Mock(status_code=200)
                response.json.return_value = {"id":"123"}
                s.post.side_effect = [response]*n + [requests.Timeout() if timeout else response]
                row = {}
                for _ in range(2):
                    fb.publish_cards(row, [Path(__file__)]*n, "copy", ("root",{},fb.DIFUNDAMOS),"now",Mock(),s)
                self.assertEqual(s.post.call_count,n+1)
                self.assertTrue(s.post.call_args.args[0].endswith("/feed"))
                self.assertEqual(row["direct_facebook_status"],"check_required" if timeout else "published")
