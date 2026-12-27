"""Offline integration tests for GitHub reader and merge policy."""

from shipyard_devops_agent.sprint_assessment import assess_pr

SHA = "a" * 40

POLICY = {
    "allowed_paths": ["docs/**", "*.md"],
    "protected_paths": [
        ".github/workflows/**",
        ".shipyard/**",
    ],
    "max_changed_lines": 100,
    "large_pr_lines": 400,
}


class FakeReader:
    def __init__(
        self,
        *,
        files=None,
        checks=None,
        sha=SHA,
    ):
        self.files = (
            [{"filename": "docs/guide.md", "additions": 8, "deletions": 2}]
            if files is None else files
        )
        self.checks = (
            [{"name": "test", "status": "completed", "conclusion": "success"}]
            if checks is None else checks
        )
        self.sha = sha

    def get_pull_request(self, repository, number):
        return {
            "repository": repository,
            "number": number,
            "title": "Improve docs",
            "state": "open",
            "draft": False,
            "head_sha": self.sha,
        }

    def get_changed_files(self, repository, number):
        return self.files

    def get_ci_checks(self, repository, sha):
        assert sha == self.sha
        return self.checks


def run(reader):
    return assess_pr(
        repository="example/demo",
        pr_number=1,
        reader=reader,
        policy=POLICY,
    )


def test_green_docs_still_blocked_without_review_evidence():
    report = run(FakeReader())
    assert report["ci"]["passed"] is True
    assert report["policy_decision"]["rule_id"] == "MERGE-VERDICT"
    assert report["execution_authorized"] is False
    assert report["github_writes_performed"] is False


def test_red_ci_blocks():
    report = run(FakeReader(checks=[
        {"name": "test", "status": "completed", "conclusion": "failure"}
    ]))
    assert report["policy_decision"]["rule_id"] == "MERGE-CI-NOT-GREEN"


def test_missing_ci_blocks():
    report = run(FakeReader(checks=[]))
    assert report["ci"]["passed"] is False
    assert report["policy_decision"]["decision"] == "BLOCK"


def test_protected_path_is_never_authorized():
    report = run(FakeReader(files=[
        {
            "filename": ".github/workflows/ci.yml",
            "additions": 2,
            "deletions": 1,
        }
    ]))
    assert report["execution_authorized"] is False
    assert report["github_writes_performed"] is False


def test_changed_lines_counted_from_github():
    report = run(FakeReader(files=[
        {"filename": "docs/a.md", "additions": 10, "deletions": 3},
        {"filename": "docs/b.md", "additions": 5, "deletions": 2},
    ]))
    assert report["changed_lines"] == 20


def test_no_review_or_injection_evidence_is_claimed():
    report = run(FakeReader())
    assert report["review_evidence_verified"] is False
    assert report["injection_evidence_verified"] is False


def test_invalid_pr_rejected():
    import pytest

    with pytest.raises(ValueError):
        assess_pr(
            repository="example/demo",
            pr_number=0,
            reader=FakeReader(),
            policy=POLICY,
        )


def test_invalid_repository_rejected():
    import pytest

    with pytest.raises(ValueError):
        assess_pr(
            repository="invalid",
            pr_number=1,
            reader=FakeReader(),
            policy=POLICY,
        )
