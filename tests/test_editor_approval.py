import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import editor_approval as a

class ApprovalTests(unittest.TestCase):
    def test_owner_and_platform_and_timeout(self):
        now=datetime.now(timezone.utc)
        row={"id":"story","editor_ready_at":now.isoformat()}
        def issue(n,owner,title):
            return {"number":n,"user":{"login":owner},"title":title}
        with patch.dict("os.environ",{"EDITOR_APPROVAL_ENABLED":"true"}):
            self.assertFalse(a.allowed(row,"youtube",now))
            a.apply([row],[issue(1,"stranger","EDITOR approve all story"),issue(2,"rchiup","EDITOR approve youtube story")])
            self.assertTrue(a.allowed(row,"youtube",now))
            self.assertFalse(a.allowed(row,"tiktok",now))
            self.assertTrue(a.allowed(row,"tiktok",now+timedelta(hours=1)))
            a.apply([row],[issue(3,"rchiup","EDITOR reject youtube story")])
            self.assertFalse(a.allowed(row,"youtube",now+timedelta(hours=2)))
            self.assertFalse(a.allowed(row,"instagram",now+timedelta(hours=2),False))
            a.apply([row],[issue(2,"rchiup","EDITOR approve youtube story")])
            self.assertFalse(a.allowed(row,"youtube",now+timedelta(hours=2)))
