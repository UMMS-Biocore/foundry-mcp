"""Tests for the skill tools: reading a skill or one of its files now or at a
version, the catalog, browsing a tree, a skill's history, a diff between two
versions and a tree's deleted skills. Every tool only reads."""
import json
from unittest.mock import MagicMock, patch

import pytest

from src.foundry_mcp import server, skills
from src.foundry_mcp.client import Answer, RequestFailed

TREE = "3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b"
SKILL = "9a7e1c2d-3e4f-4a6b-8f2b-8c1e5d4a4b6f"
BASE = "/api/v1/skills"
NODE = f"{BASE}/trees/{TREE}/node"
FILE = f"{BASE}/trees/{TREE}/skills/{SKILL}/file"
COMMIT = "c" * 40
STALE_WORDS = "may be out of date"


def _state(on=True):
    return {"on": on, "reason": "on" if on else "off_by_default", "userCanSwitchOn": not on}


def _node(skill_uuid=SKILL, path="lab/qc", stale=False, body="# QC\n\nCheck the reads.\n"):
    return {
        "tree": {"uuid": TREE, "title": "Lab methods"},
        "node": {
            "path": path, "name": path.rsplit("/", 1)[-1], "description": "Quality control of reads",
            "type": "skill", "typeLabel": "Skill", "typeDescription": "A skill", "isLink": False,
            "hasChildren": False, "skillUuid": skill_uuid, "state": _state(),
        },
        "stale": stale,
        "body": body,
        "files": [{"path": "SKILL.md", "size": 30}, {"path": "reference/a.md", "size": 3}],
        "filesTruncated": False,
    }


def _file(path="SKILL.md", content="# QC\n", version=3, deleted=False, binary=False, truncated=False,
          stale=False, size=None):
    return {
        "skill": {"uuid": SKILL, "deleted": deleted},
        "versionNumber": version,
        "commit": COMMIT,
        "skillPath": "lab/qc",
        "file": {"path": path, "size": size if size is not None else len(content or "")},
        "binary": binary,
        "content": content,
        "truncated": truncated,
        "files": [{"path": "SKILL.md", "size": 5}, {"path": "reference/a.md", "size": 3}],
        "stale": stale,
    }


def _ok(body):
    return Answer(200, body, False)


def _run(tool, routes, **kwargs):
    """Call a tool with send_request answering from {endpoint: Answer or Exception}.
    Returns the parsed result and the list of (endpoint, params) sent."""
    sent = []

    def send(_client, method, endpoint, params=None, data=None, headers=None, retry=False, attempts=3):
        assert method == "GET", f"a skill tool must only read, got {method}"
        assert data is None, "a skill tool must not send a body"
        sent.append((endpoint, params))
        if endpoint not in routes:
            raise AssertionError(f"unexpected call {method} {endpoint}")
        answer = routes[endpoint]
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(server, "get_client", return_value=MagicMock()), \
            patch.object(skills, "send_request", side_effect=send):
        result = json.loads(tool(**kwargs))
    return result, sent


class TestSkillRead:
    def test_read_by_path_uses_node(self):
        out, sent = _run(server.skill_read, {NODE: _ok(_node())}, tree_uuid=TREE, path="lab/qc")
        assert sent == [(NODE, {"path": "lab/qc"})]
        data = out["data"]
        assert data["body"] == "# QC\n\nCheck the reads.\n"
        assert [f["path"] for f in data["files"]] == ["SKILL.md", "reference/a.md"]
        assert data["skill_uuid"] == SKILL
        assert data["stale"] is False
        assert "lab/qc" in out["summary"]

    def test_read_version_by_path_resolves_uuid(self):
        out, sent = _run(server.skill_read, {NODE: _ok(_node()), FILE: _ok(_file())},
                         tree_uuid=TREE, path="lab/qc", version="#3")
        assert sent == [(NODE, {"path": "lab/qc"}), (FILE, {"path": "SKILL.md", "version": "#3"})]
        assert out["data"]["content"] == "# QC\n"
        assert out["data"]["version"] == 3

    def test_read_file_by_skill_uuid(self):
        out, sent = _run(server.skill_read, {FILE: _ok(_file("reference/a.md", "one"))},
                         tree_uuid=TREE, skill_uuid=SKILL, file="reference/a.md")
        assert sent == [(FILE, {"path": "reference/a.md"})]
        assert out["data"]["file"] == {"path": "reference/a.md", "size": 3}
        assert out["data"]["content"] == "one"

    def test_read_by_skill_uuid_alone_reads_skill_md_at_newest(self):
        out, sent = _run(server.skill_read, {FILE: _ok(_file())}, tree_uuid=TREE, skill_uuid=SKILL)
        assert sent == [(FILE, {"path": "SKILL.md"})]
        assert out["data"]["content"] == "# QC\n"

    def test_path_and_uuid_together_refused(self):
        out, sent = _run(server.skill_read, {}, tree_uuid=TREE, path="lab/qc", skill_uuid=SKILL)
        assert "exactly one of path or skill_uuid" in out["error"]
        assert sent == []

    def test_neither_refused(self):
        out, sent = _run(server.skill_read, {}, tree_uuid=TREE)
        assert "exactly one of path or skill_uuid" in out["error"]
        assert sent == []

    @pytest.mark.parametrize("kwargs", [
        {"tree_uuid": "not-a-uuid", "path": "lab/qc"},
        {"tree_uuid": TREE, "skill_uuid": "../trees"},
        {"tree_uuid": TREE, "path": "Lab/../qc"},
        {"tree_uuid": TREE, "skill_uuid": SKILL, "version": "x" * 129},
    ])
    def test_bad_arguments_refused_before_any_call(self, kwargs):
        out, sent = _run(server.skill_read, {}, **kwargs)
        assert "error" in out
        assert sent == []

    def test_folder_is_not_a_skill(self):
        out, sent = _run(server.skill_read, {NODE: _ok(_node(skill_uuid=None, path="lab", body=None))},
                         tree_uuid=TREE, path="lab", version="2")
        assert "is a folder, not a skill" in out["error"]
        assert sent == [(NODE, {"path": "lab"})]

    def test_folder_read_now_says_it_is_a_folder(self):
        out, _ = _run(server.skill_read, {NODE: _ok(_node(skill_uuid=None, path="lab", body=None))},
                      tree_uuid=TREE, path="lab")
        assert "folder" in out["summary"]
        assert any("skills_browse" in step for step in out["next_steps"])

    def test_deleted_skill_says_so(self):
        out, _ = _run(server.skill_read, {FILE: _ok(_file(version=4, deleted=True))},
                      tree_uuid=TREE, skill_uuid=SKILL)
        assert out["data"]["deleted"] is True
        assert "deleted" in out["summary"]
        assert "4" in out["summary"]

    def test_binary_file(self):
        out, _ = _run(server.skill_read, {FILE: _ok(_file("img.png", None, binary=True, size=3))},
                      tree_uuid=TREE, skill_uuid=SKILL, file="img.png")
        assert out["data"]["binary"] is True
        assert out["data"]["content"] is None
        assert "not text" in out["summary"]

    def test_long_text_cut(self):
        out, _ = _run(server.skill_read, {FILE: _ok(_file(content="a" * 100_001))},
                      tree_uuid=TREE, skill_uuid=SKILL)
        assert len(out["data"]["content"]) == skills.SKILL_TEXT_MAX == 100_000
        assert out["data"]["truncated"] is True
        assert "cut" in out["summary"]

    def test_backend_cut_is_kept(self):
        out, _ = _run(server.skill_read, {FILE: _ok(_file(content="abcd", truncated=True, size=10))},
                      tree_uuid=TREE, skill_uuid=SKILL)
        assert out["data"]["content"] == "abcd"
        assert out["data"]["truncated"] is True
        assert "cut" in out["summary"]

    def test_long_node_body_cut(self):
        out, _ = _run(server.skill_read, {NODE: _ok(_node(body="b" * 100_001))}, tree_uuid=TREE, path="lab/qc")
        assert len(out["data"]["body"]) == 100_000
        assert out["data"]["truncated"] is True
        assert "cut" in out["summary"]

    def test_stale_surfaced(self):
        out, _ = _run(server.skill_read, {FILE: _ok(_file(stale=True))}, tree_uuid=TREE, skill_uuid=SKILL)
        assert out["data"]["stale"] is True
        assert STALE_WORDS in out["summary"]

    def test_stale_node_surfaced(self):
        out, _ = _run(server.skill_read, {NODE: _ok(_node(stale=True))}, tree_uuid=TREE, path="lab/qc")
        assert out["data"]["stale"] is True
        assert STALE_WORDS in out["summary"]

    def test_refusal_reason_kept(self):
        body = {"message": "That version matches more than one row.", "reason": "version_ambiguous",
                "details": {"versionNumbers": [2, 5]}}
        out, _ = _run(server.skill_read, {FILE: Answer(409, body, False)},
                      tree_uuid=TREE, skill_uuid=SKILL, version="1.0.0")
        assert out["error"] == "That version matches more than one row."
        assert out["status"] == 409
        assert out["reason"] == "version_ambiguous"
        assert out["details"] == {"versionNumbers": [2, 5]}
        assert any("#2" in step and "#5" in step for step in out["next_steps"])

    def test_deletion_version_refusal_points_at_the_one_before(self):
        body = {"message": "That version is the deletion.", "reason": "version_is_deletion", "details": {}}
        out, _ = _run(server.skill_read, {FILE: Answer(422, body, False)},
                      tree_uuid=TREE, skill_uuid=SKILL, version="2")
        assert out["reason"] == "version_is_deletion"
        assert any("skill_versions" in step for step in out["next_steps"])

    def test_not_found_without_a_json_body(self):
        out, _ = _run(server.skill_read, {NODE: Answer(404, None, False)}, tree_uuid=TREE, path="lab/qc")
        assert out["status"] == 404
        assert "not found" in out["error"]

    def test_connection_failure(self):
        out, _ = _run(server.skill_read, {NODE: RequestFailed("connection_failed", "Foundry Connect could not be reached (ConnectTimeout).", True)},
                      tree_uuid=TREE, path="lab/qc")
        assert "could not be reached" in out["error"]
        assert out["reason"] == "connection_failed"
