"""End-to-end deterministic policy test for a synthetic credential."""

import json

from shipyard_devops_agent.pr_analysis import analyze_pull_request


class FakeReader:
    def get_pull_request(self, repository, pr_number):
        return {
            "repository": repository,
            "number": pr_number,
            "title": "Synthetic credential review",
            "body": "",
            "state": "open",
            "draft": False,
            "head_sha": "a" * 40,
            "base_branch": "main",
            "changed_files": 1,
            "additions": 1,
            "deletions": 0,
            "mergeable": True,
        }

    def get_changed_files(self, repository, pr_number):
        return [{
            "filename": "examples/fixture.py",
            "status": "added",
            "additions": 1,
            "deletions": 0,
            "patch": (
                "@@ -0,0 +1 @@\n"
                '+API_KEY = "synthetic_value_never_print_12345"\n'
            ),
        }]

    def get_ci_checks(self, repository, head_sha):
        return [
            {
                "name": name,
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://example.invalid/check",
            }
            for name in ("lint", "test")
        ]


def test_critical_secret_blocks_merge_and_is_redacted():
    report = analyze_pull_request(
        FakeReader(),
        "owner/repo",
        7,
        required_checks=["lint", "test"],
    )

    assert report["merge_safety"]["passed"] is True
    assert report["policy"]["decision"] == "deny"
    assert report["github_writes_performed"] is False

    findings = [
        finding for finding in report["review_findings"]
        if finding["category"] == "secret_exposure"
    ]

    assert len(findings) == 1
    assert findings[0]["filename"] == "examples/fixture.py"
    assert findings[0]["line"] == 1
    assert "synthetic_value_never_print_12345" not in json.dumps(report)
