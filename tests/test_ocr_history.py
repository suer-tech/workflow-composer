"""Use local object databases only. No external OCR, network, or agent required."""
import json
import os
import subprocess

import pytest

from wf_composer.ocr_history import comparison

ROOT = "OCR-document-parser/src/ocr_platform/"
CONTRACT = ROOT + "services/rtk2_contract.py"
PROFILE = ROOT + "config/pipelines/profiles/rtk2.yaml"
VALIDATION = ROOT + "services/validation_service.py"
WORKER = ROOT + "orchestration/run_processor.py"
API = ROOT + "api/main.py"


def git(root, *args, data=b""):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.hooksPath=" + os.devnull, "-c", "user.name=Test",
         "-c", "user.email=test@localhost", *args],
        input=data, capture_output=True, check=True, env=env,
    ).stdout.decode().strip()


def write(root, path, text):
    dest = root / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")


def commit(root):
    git(root, "add", "-f", ".")
    git(root, "commit", "-qm", "untrusted_subject")
    return git(root, "rev-parse", "HEAD")


def test_rtk_history_tracks_local_case_number_lookup_separately(history):
    root = history[0]
    name = ROOT + "services/case_lookup.py"
    write(root, name, "def rtk_case_field():\n    return None\n")
    base = commit(root)
    write(root, name, "def rtk_case_field():\n    return _canonical(found)\n")
    write(root, CONTRACT, "unrelated_rtk2_change()\n")
    head = commit(root)
    diff, = comparison(root, [base], "rtk")["comparisons"][0]["files"]
    assert diff["path"] == name and "_canonical(found)" in diff["diff"]
    assert diff["added_by"][head[:12]] == [2]
    assert "case_lookup.py" not in json.dumps(comparison(root, [base], "rtk2"))


@pytest.fixture
def history(tmp_path):
    root = tmp_path / "test worktree"
    git(tmp_path, "init", "-q", "--initial-branch=main", str(root))
    write(root, CONTRACT, "def guard_contract():\n    return None\n")
    write(root, PROFILE, "review_required: false\n")
    write(root, VALIDATION, "if not confirmed_absent(info):\n    report()\n")
    write(root, API, "issues = profile_field_issues(fields)\n")
    write(root, WORKER, "issues = validation_service.validate_fields(fields)\n")
    base = commit(root)
    write(root, CONTRACT, "def guard_contract():\n    return _objections_duty()\n")
    write(root, PROFILE, "review_required: true\n")
    write(root, VALIDATION, "message = ABSENT_REVIEW if confirmed_absent(info) else reason\n")
    write(root, ".env", "private_environment")
    write(root, ".gitattributes", "*.py diff=untrusted\n")
    write(root, "OCR-document-parser/tests/test_rtk2_contract.py", "private_sample")
    write(root, ROOT + "services/bankruptcy_application.py", "birth_place = 'separate_profile'\n")
    return root, base, commit(root)


def test_ancestor_uses_committed_blobs_without_drivers_or_workspace_data(history, monkeypatch):
    root, base, head = history
    git(root, "branch", base[:8], head)
    for key in ("diff.external", "diff.untrusted.command", "diff.untrusted.textconv", "core.fsmonitor"):
        git(root, "config", key, "echo external > marker")
    monkeypatch.setenv("GIT_DIR", str(root / "absent"))
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "echo external > marker")
    write(root, CONTRACT, "uncommitted_value")
    result = comparison(root, [base[:8].upper(), base[:8]], "rtk2")
    assert result["status"] == "ok" and result["head"] == head
    entry, = result["comparisons"]
    assert entry["revision"] == base
    changes = {item["path"]: item for item in entry["files"]}
    assert set(changes) == {CONTRACT, PROFILE, VALIDATION}
    assert changes[CONTRACT]["commits"] == [head[:12]]
    assert changes[CONTRACT]["added_by"] == {head[:12]: [2]}
    assert "+2     return _objections_duty()" in changes[CONTRACT]["diff"]
    assert "-1 review_required: false" in changes[PROFILE]["diff"]
    for value in ("private_sample", "private_environment", "separate_profile", "uncommitted_value",
                  "untrusted_subject", "test@localhost"):
        assert value not in json.dumps(result)
    assert not (root / "marker").exists()


def test_origins_distinguish_edits_in_the_same_file(history):
    root, base, first = history
    write(root, CONTRACT, "def guard_contract():\n    return _objections_duty()\n\nreview_required = True\n")
    second = commit(root)
    result = comparison(root, [base], "rtk2")
    record = next(f for f in result["comparisons"][0]["files"] if f["path"] == CONTRACT)
    assert record["added_by"] == {first[:12]: [2], second[:12]: [4]}


def test_linked_worktree_delivery_references_and_status(history, tmp_path):
    root, base, head = history
    work = tmp_path / "linked"
    git(root, "worktree", "add", "--detach", str(work), head)
    result = comparison(work, [base[:12]], "bankruptcy_application")
    assert result["status"] == "ok"
    assert result["get_webhook_head_lines"] == {WORKER: [1], API: [1]}
    changes = {row["path"]: row["diff"] for row in result["comparisons"][0]["files"]}
    assert "ABSENT_REVIEW" in changes[VALIDATION] and CONTRACT not in changes
    assert comparison(work, head, "rtk2")["status"] == "same_revision"
    write(root, "other.txt", "unrelated")
    commit(root)
    assert comparison(root, head, "rtk2")["status"] == "no_changes"


@pytest.mark.parametrize("versions", [None, [], ["--help"], ["abc123"], ["0000000\n"], ["HEAD"],
                                      ["1"*41], ["1234567:secret"], [None], [b"1234567"], ["a"*8, ""]])
def test_invalid_revisions_never_invoke_git(tmp_path, versions, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No Git for invalid input")
    monkeypatch.setattr(subprocess, "run", forbidden)
    result = comparison(tmp_path, versions, "rtk2")
    assert result["status"] == "unavailable" and result["reason"]
    assert comparison(tmp_path, ["abcdef0"], "../.env")["status"] == "unavailable"


def test_unknown_blob_and_unrelated_commit_do_not_trigger_fallback(history):
    root, base, head = history
    foreign = git(root, "commit-tree", "HEAD^{tree}", "-m", "other")
    blob = git(root, "rev-parse", head + ":" + CONTRACT)
    for rev in (foreign, blob, "f"*40):
        result = comparison(root, [rev], "rtk2")
        assert result["status"] == "unavailable" and result["reason"]
        assert "diff" not in json.dumps(result)
    result = comparison(root, [base, foreign], "rtk2")
    assert result["status"] == "partial"
    assert {row["status"] for row in result["comparisons"]} == {"ok", "unavailable"}
    assert comparison(root / "OCR-document-parser", [base], "rtk2")["status"] == "unavailable"


def test_source_symlink_rejected_even_without_checkout(history):
    root, base, _head = history
    blob = git(root, "hash-object", "-w", "--stdin", data=b"../../.env")
    git(root, "update-index", "--add", "--cacheinfo", "120000," + blob + "," + CONTRACT)
    git(root, "commit", "-qm", "replace")
    assert comparison(root, [base], "rtk2")["status"] == "unavailable"


def test_bounded_and_redacted(history):
    root, base, head = history
    write(root, CONTRACT, "secret = 'untrusted_secret'\n" + "".join(
        f"review_required = {i}\n" for i in range(1200)))
    commit(root)
    result = comparison(root, [base, head], "rtk2")
    encoded = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "ok" and len(encoded) <= 10_000
    assert "untrusted_secret" not in encoded and "review_required" in encoded
