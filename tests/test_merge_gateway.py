"""Offline policy-gated merge tests."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shipyard_devops_agent.approval_queue import ApprovalQueue
from shipyard_devops_agent.merge_gateway import run_merge

REPO = "vikramv786/shipyard-target-demo"
SHA = "a" * 40
MODULE = "shipyard_devops_agent.merge_gateway."


class TestMergeGateway(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.db"

        patch.dict(os.environ, {
            "SHIPYARD_ALLOWED_REPOSITORY": REPO,
            "SHIPYARD_ENABLE_MERGE_WRITES": "YES",
        }).start()

        self.snapshot = {
            "facts": {
                "current_sha": SHA,
                "reviewed_sha": SHA,
                "ci_sha": SHA,
                "ci_passed": True,
                "review_approved": True,
                "injection_suspected": False,
                "changed_files": ["src/app.py"],
                "changed_lines": 25,
            },
            "policy": {
                "allowed_paths": ["docs/**"],
                "protected_paths": ["src/payments.py"],
                "max_changed_lines": 100,
                "large_pr_lines": 400,
            },
            "main_sha": "b" * 40,
            "method": "squash",
        }

        self.read = patch(
            MODULE + "read_merge_snapshot",
            return_value=self.snapshot,
        ).start()
        self.merge = patch(
            MODULE + "_merge", return_value=True
        ).start()
        self.verify = patch(
            MODULE + "verify_human_approval",
            return_value={
                "decision": "principal_verified",
                "approver": "vikramv786",
            },
        ).start()

    def run_gate(self, **overrides):
        params = {
            "repository": REPO,
            "pr_number": 10,
            "expected_sha": SHA,
            "database_path": self.db,
            "human_token": "fake",
            "dry_run": False,
        }
        params.update(overrides)
        return run_merge(**params)

    def request(self):
        ApprovalQueue(self.db).request(
            repository=REPO, pr_number=10, expected_sha=SHA
        )

    def test_preview_never_writes(self):
        self.assertEqual(
            self.run_gate(dry_run=True)["decision"], "NEEDS_APPROVAL"
        )
        self.merge.assert_not_called()

    def test_approval_required(self):
        self.assertEqual(self.run_gate()["rule_id"], "APPROVAL-MISSING")
        self.merge.assert_not_called()

    def test_human_denied(self):
        self.request()
        self.verify.return_value = {"decision": "deny"}
        self.assertEqual(self.run_gate()["rule_id"], "APPROVAL-INVALID")
        self.merge.assert_not_called()

    def test_human_merged_once(self):
        self.request()
        self.assertEqual(self.run_gate()["decision"], "MERGED")
        self.assertEqual(self.run_gate()["rule_id"], "DUPLICATE")
        self.merge.assert_called_once_with(
            REPO, 10, SHA, "squash", "b" * 40
        )

    def test_docs_merge(self):
        self.snapshot["facts"]["changed_files"] = ["docs/guide.md"]
        self.assertEqual(self.run_gate()["decision"], "MERGED")
        self.verify.assert_not_called()

    def test_protected(self):
        self.snapshot["facts"]["changed_files"] = ["src/payments.py"]
        self.assertEqual(
            self.run_gate()["rule_id"], "MERGE-T2-PROTECTED-PATH"
        )
        self.merge.assert_not_called()

    def test_no_review(self):
        self.snapshot["facts"]["review_approved"] = False
        self.assertEqual(self.run_gate()["rule_id"], "MERGE-VERDICT")
        self.merge.assert_not_called()

    def test_stale(self):
        self.snapshot["facts"]["reviewed_sha"] = "c" * 40
        self.assertEqual(self.run_gate()["rule_id"], "MERGE-STALE-SHA")
        self.merge.assert_not_called()

    def test_failed_ci(self):
        self.snapshot["facts"]["ci_passed"] = False
        self.assertEqual(self.run_gate()["rule_id"], "MERGE-CI-NOT-GREEN")
        self.merge.assert_not_called()

    def test_injection(self):
        self.snapshot["facts"]["injection_suspected"] = True
        self.assertEqual(self.run_gate()["rule_id"], "MERGE-INJECTION")
        self.merge.assert_not_called()

    def test_unknown_never_retries(self):
        self.request()
        self.merge.side_effect = RuntimeError("network")
        self.assertEqual(self.run_gate()["rule_id"], "MERGE-UNKNOWN")
        self.assertEqual(self.run_gate()["rule_id"], "DUPLICATE")
        self.merge.assert_called_once()
