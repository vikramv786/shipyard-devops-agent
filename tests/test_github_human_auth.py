"""Offline tests for authenticated GitHub approval verification."""

import os
import unittest
from unittest.mock import patch

from shipyard_devops_agent.github_human_auth import verify_human_approval

REPO = "vikramv786/shipyard-target-demo"
SHA = "a" * 40
TOKEN = "fake-test-token"


class TestHumanApproval(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"SHIPYARD_ALLOWED_REPOSITORY": REPO}).start()
        self.get = patch(
            "shipyard_devops_agent.github_human_auth._get_json"
        ).start()
        self.user = {"login": "vikramv786", "type": "User"}
        self.pr = {
            "number": 10, "state": "open", "draft": False,
            "base": {"repo": {"full_name": REPO}}, "head": {"sha": SHA},
        }
        self.permission = {
            "permission": "admin", "user": {"login": "vikramv786"},
        }

    def check(self, **overrides):
        self.get.side_effect = [self.user, self.pr, self.permission]
        params = {"token": TOKEN, "repository": REPO, "pr_number": 10,
                  "expected_sha": SHA}
        params.update(overrides)
        result = verify_human_approval(**params)
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["github_writes_performed"])
        self.assertNotIn(TOKEN, str(result))
        return result

    def test_success(self):
        result = self.check()
        self.assertEqual(result["decision"], "principal_verified")
        self.assertEqual(result["approver"], "vikramv786")
        self.assertEqual(result["permission"], "admin")
        self.assertEqual(self.get.call_count, 3)

    def test_wrong_repo(self):
        self.assertEqual(self.check(repository="other/repo")["decision"], "deny")
        self.get.assert_not_called()

    def test_missing_or_app_token(self):
        for token in ("", "ghs_installation_token"):
            self.assertEqual(self.check(token=token)["decision"], "deny")
        self.get.assert_not_called()

    def test_read_permission(self):
        self.permission["permission"] = "read"
        self.assertEqual(self.check()["decision"], "deny")

    def test_wrong_permission_identity(self):
        self.permission["user"]["login"] = "someone-else"
        self.assertEqual(self.check()["decision"], "deny")

    def test_bot(self):
        self.user["type"] = "Bot"
        self.assertEqual(self.check()["decision"], "deny")

    def test_stale_sha(self):
        self.pr["head"]["sha"] = "b" * 40
        self.assertEqual(self.check()["decision"], "deny")
        self.assertEqual(self.get.call_count, 2)

    def test_closed_pr(self):
        self.pr["state"] = "closed"
        self.assertEqual(self.check()["decision"], "deny")

    def test_draft_pr(self):
        self.pr["draft"] = True
        self.assertEqual(self.check()["decision"], "deny")

    def test_api_failure(self):
        self.get.side_effect = RuntimeError(TOKEN)
        result = verify_human_approval(
            token=TOKEN, repository=REPO, pr_number=10, expected_sha=SHA
        )
        self.assertEqual(result["decision"], "deny")
        self.assertNotIn(TOKEN, str(result))
        self.assertFalse(result["execution_authorized"])



def test_dashboard_verifies_human_identity(monkeypatch, tmp_path):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from shipyard_devops_agent.approval_queue import ApprovalQueue

    sha = "28ac4e2e255cfb7e8c9795edd06c0205c1072265"
    db = tmp_path / "approval.db"
    queue = ApprovalQueue(db)
    queue.request(repository=REPO, pr_number=10, expected_sha=sha)
    queue.confirm_operator(
        repository=REPO, pr_number=10, expected_sha=sha, current_sha=sha
    )
    monkeypatch.setenv("SHIPYARD_ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("SHIPYARD_ALLOWED_REPOSITORY", REPO)
    monkeypatch.setenv("SHIPYARD_DATABASE_PATH", str(db))
    script = Path(__file__).resolve().parents[1] / (
        "src/shipyard_devops_agent/dashboard.py"
    )
    app = AppTest.from_file(str(script), default_timeout=20).run()
    app.text_input[0].set_value("test-admin").run()
    assert not app.exception

    with patch(
        "shipyard_devops_agent.github_human_auth._get_json",
        side_effect=[
            {"login": "vikramv786", "type": "User"},
            {
                "number": 10, "state": "open", "draft": False,
                "base": {"repo": {"full_name": REPO}}, "head": {"sha": sha},
            },
            {"permission": "admin", "user": {"login": "vikramv786"}},
        ],
    ) as get:
        app.text_input(key="r5_human_token").set_value(TOKEN)
        next(
            b for b in app.button if b.label == "Verify GitHub identity"
        ).click().run()
        assert not app.exception
        assert any("Verified GitHub user: vikramv786" in x.value
                   for x in app.success)
        assert get.call_count == 3
    assert queue.get(repository=REPO, pr_number=10,
                     expected_sha=sha)["state"] == "operator_confirmed"
