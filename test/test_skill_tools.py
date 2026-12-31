"""Tests for the skill tools: reading a skill or one of its files now or at a
version, the catalog, browsing a tree, a skill's history, a diff between two
versions and a tree's deleted skills. Every tool here only reads."""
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

    def test_node_passes_children_kinds_and_agents(self):
        node = _node()
        node["files"] = [{"path": "SKILL.md", "size": 30, "kind": "persona"},
                         {"path": "scripts/a.py", "size": 3, "kind": "code"}]
        node["children"] = [{
            "path": "lab/qc/reads", "name": "reads", "description": "Read level checks", "type": "skill",
            "isLink": False, "hasChildren": False, "skillUuid": SKILL, "state": _state(),
        }]
        node["childrenTruncated"] = True
        node["agents"] = [{"name": "qc-bot", "useFor": "Checking reads"}]
        out, _ = _run(server.skill_read, {NODE: _ok(node)}, tree_uuid=TREE, path="lab/qc")
        data = out["data"]
        assert [f["kind"] for f in data["files"]] == ["persona", "code"]
        assert data["children"] == [{
            "path": "lab/qc/reads", "name": "reads", "description": "Read level checks", "type": "skill",
            "is_link": False, "has_children": False, "skill_uuid": SKILL, "on": True,
            "blockers": [],
        }]
        assert data["children_truncated"] is True
        assert data["agents"] == [{"name": "qc-bot", "use_for": "Checking reads"}]
        steps = " ".join(out["next_steps"])
        assert "only the child that fits" in steps
        assert "cut" in out["summary"]

    def _parent(self, children=None, truncated=False, with_children=True):
        node = _node()
        node["node"]["hasChildren"] = True
        if with_children:
            node["children"] = children if children is not None else [{
                "path": "lab/qc/reads", "name": "reads", "description": "d", "type": "skill",
                "isLink": False, "hasChildren": False, "skillUuid": SKILL, "state": _state(),
            }]
            node["childrenTruncated"] = truncated
        out, _ = _run(server.skill_read, {NODE: _ok(node)}, tree_uuid=TREE, path="lab/qc")
        return " ".join(out["next_steps"])

    def test_parent_with_inline_children_does_not_say_to_browse(self):
        steps = self._parent()
        assert "only the child that fits" in steps
        assert "skills_browse" not in steps

    def test_truncated_children_still_point_at_browse_for_the_rest(self):
        steps = self._parent(truncated=True)
        assert "only the child that fits" in steps
        assert "skills_browse" in steps

    def test_older_backend_with_has_children_still_points_at_browse(self):
        steps = self._parent(with_children=False)
        assert "skills_browse" in steps
        assert "only the child that fits" not in steps

    def test_older_backend_without_children_still_reads(self):
        out, _ = _run(server.skill_read, {NODE: _ok(_node())}, tree_uuid=TREE, path="lab/qc")
        data = out["data"]
        for key in ("children", "children_truncated", "agents"):
            assert key not in data
        assert all("kind" not in f for f in data["files"])

    def test_guidance_says_read_parent_then_one_child(self):
        doc = server.skill_read.__doc__
        assert "parent" in doc and "every child" in doc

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

    def test_node_read_points_at_the_file_read_before_an_edit(self):
        out, _ = _run(server.skill_read, {NODE: _ok(_node())}, tree_uuid=TREE, path="lab/qc")
        assert any('file="SKILL.md"' in step and "skill_update" in step for step in out["next_steps"])

    def test_file_read_says_what_a_change_needs(self):
        body = {**_file(), "headCommit": "a" * 40, "canWrite": True}
        out, _ = _run(server.skill_read, {FILE: _ok(body)}, tree_uuid=TREE, skill_uuid=SKILL)
        assert out["data"]["base_commit"] == "a" * 40 and out["data"]["can_write"] is True
        assert any("skill_update" in step and "a" * 40 in step for step in out["next_steps"])

    @pytest.mark.parametrize("extra", [
        {"canWrite": True, "headCommit": None}, {"canWrite": False, "headCommit": "a" * 40},
        {"canWrite": True, "headCommit": "a" * 40, "truncated": True}, {}])
    def test_file_read_offers_no_change_it_cannot_make(self, extra):
        out, _ = _run(server.skill_read, {FILE: _ok({**_file(), **extra})}, tree_uuid=TREE, skill_uuid=SKILL,
                      version="1")
        assert not any("skill_update" in step and "a" * 40 in step for step in out["next_steps"])

    def test_connection_failure(self):
        out, _ = _run(server.skill_read, {NODE: RequestFailed("connection_failed", "Foundry Connect could not be reached (ConnectTimeout).", True)},
                      tree_uuid=TREE, path="lab/qc")
        assert "could not be reached" in out["error"]
        assert out["reason"] == "connection_failed"


CATALOG = f"{BASE}/catalog"
BROWSE = f"{BASE}/trees/{TREE}/browse"
VERSIONS = f"{BASE}/trees/{TREE}/skills/{SKILL}/versions"
DIFF = f"{BASE}/trees/{TREE}/skills/{SKILL}/diff"
DELETED = f"{BASE}/trees/{TREE}/deleted"


def _entry(uuid=TREE, title="Lab methods", on=True):
    return {"uuid": uuid, "slug": "lab-methods", "title": title, "description": "How the lab works",
            "tags": ["qc"], "ownerKind": "organization", "ownerName": "Core", "skillCount": 4, "state": _state(on)}


def _child(path="lab/qc", skill_uuid=SKILL, has_children=False):
    return {"path": path, "name": path.rsplit("/", 1)[-1], "description": "Quality control", "type": "skill",
            "typeLabel": "Skill", "typeDescription": "A skill", "isLink": False, "hasChildren": has_children,
            "skillUuid": skill_uuid, "state": _state()}


def _version_row(n, deletion=False, semver=None):
    return {"versionNumber": n, "semver": semver, "commit": f"{n:040d}", "path": "lab/qc",
            "changeSummary": f"change {n}", "author": {"id": 7, "name": "A. Person"},
            "dateCreated": f"2026-12-0{n}T10:00:00.000Z", "deletion": deletion}


class TestSkillsCatalog:
    def test_lists_trees_and_passes_include_inactive_only_when_true(self):
        out, sent = _run(server.skills_catalog, {CATALOG: _ok({"entries": [_entry()], "nextCursor": None})})
        assert sent == [(CATALOG, None)]
        tree = out["data"]["trees"][0]
        assert tree["uuid"] == TREE and tree["title"] == "Lab methods"
        assert tree["skill_count"] == 4 and tree["on"] is True
        assert out["data"]["next_cursor"] is None
        _, sent = _run(server.skills_catalog, {CATALOG: _ok({"entries": [], "nextCursor": None})},
                       include_inactive=True, type="protocol")
        assert sent == [(CATALOG, {"includeInactive": "true", "type": "protocol"})]

    def test_next_cursor_adds_a_next_step(self):
        out, _ = _run(server.skills_catalog, {CATALOG: _ok({"entries": [_entry()], "nextCursor": "abc"})})
        assert out["data"]["next_cursor"] == "abc"
        assert any("cursor" in step and "abc" in step for step in out["next_steps"])

    def test_bad_type_refused_before_any_call(self):
        out, sent = _run(server.skills_catalog, {}, type="Not A Type")
        assert "error" in out and sent == []


class TestSkillsBrowse:
    def test_passes_path_cursor_type_and_keeps_child_fields(self):
        body = {"tree": {"uuid": TREE, "title": "Lab methods"}, "path": "lab",
                "children": [_child(), _child("lab/align", None, True)], "nextCursor": "n2", "stale": False}
        out, sent = _run(server.skills_browse, {BROWSE: _ok(body)}, tree_uuid=TREE, path="lab", cursor="n1",
                         type="skill")
        assert sent == [(BROWSE, {"path": "lab", "cursor": "n1", "type": "skill"})]
        child = out["data"]["children"][0]
        assert child == {"path": "lab/qc", "name": "qc", "description": "Quality control", "type": "skill",
                         "is_link": False, "has_children": False, "skill_uuid": SKILL, "on": True,
                         "blockers": []}
        assert out["data"]["children"][1]["skill_uuid"] is None
        assert out["data"]["next_cursor"] == "n2"
        assert out["data"]["stale"] is False

    @pytest.mark.parametrize("can_write", [True, False])
    def test_says_whether_the_caller_may_write(self, can_write):
        body = {"tree": {"uuid": TREE, "title": "Lab methods", "canWrite": can_write}, "path": "", "children": [],
                "nextCursor": None, "stale": False}
        out, _ = _run(server.skills_browse, {BROWSE: _ok(body)}, tree_uuid=TREE)
        assert out["data"]["can_write"] is can_write
        assert out["data"]["tree"] == {"uuid": TREE, "title": "Lab methods"}

    def test_root_sends_no_path(self):
        body = {"tree": {"uuid": TREE, "title": "Lab methods"}, "path": "", "children": [], "nextCursor": None,
                "stale": True}
        out, sent = _run(server.skills_browse, {BROWSE: _ok(body)}, tree_uuid=TREE)
        assert sent == [(BROWSE, None)]
        assert out["data"]["stale"] is True
        assert STALE_WORDS in out["summary"]


class TestSkillVersions:
    def test_oldest_first_and_names_the_newest_readable_version(self):
        body = {"skill": {"uuid": SKILL, "path": None, "deleted": True},
                "versions": [_version_row(3, deletion=True), _version_row(1, semver="1.0.0"), _version_row(2)],
                "stale": False}
        out, sent = _run(server.skill_versions, {VERSIONS: _ok(body)}, tree_uuid=TREE, skill_uuid=SKILL)
        assert sent == [(VERSIONS, None)]
        rows = out["data"]["versions"]
        assert [r["version"] for r in rows] == [1, 2, 3]
        assert rows[0] == {"version": 1, "semver": "1.0.0", "path": "lab/qc", "summary": "change 1",
                           "author": "A. Person", "date": "2026-12-01T10:00:00.000Z", "deletion": False}
        assert rows[2]["deletion"] is True
        assert out["data"]["deleted"] is True
        assert "version 2" in out["summary"]
        assert "deleted" in out["summary"]


class TestSkillDiff:
    def test_passes_from_and_to_unchanged(self):
        body = {"from": 1, "to": 3, "diff": "--- a/SKILL.md\n+++ b/SKILL.md\n@@ -1 +1 @@\n-a\n+b\n",
                "truncated": False, "stale": False}
        out, sent = _run(server.skill_diff, {DIFF: _ok(body)}, tree_uuid=TREE, skill_uuid=SKILL,
                         from_version="#1", to_version="1.2.0")
        assert sent == [(DIFF, {"from": "#1", "to": "1.2.0"})]
        assert out["data"]["diff"].startswith("--- a/SKILL.md")
        assert out["data"]["from"] == 1 and out["data"]["to"] == 3
        assert out["data"]["truncated"] is False

    def test_empty_diff_says_no_differences(self):
        body = {"from": 2, "to": 2, "diff": "", "truncated": False, "stale": False}
        out, _ = _run(server.skill_diff, {DIFF: _ok(body)}, tree_uuid=TREE, skill_uuid=SKILL,
                      from_version="2", to_version="2")
        assert "no differences" in out["summary"]

    @pytest.mark.parametrize("diff,backend_cut", [("x" * 100_001, False), ("short", True)])
    def test_cut_diff_says_so(self, diff, backend_cut):
        body = {"from": 1, "to": 2, "diff": diff, "truncated": backend_cut, "stale": False}
        out, _ = _run(server.skill_diff, {DIFF: _ok(body)}, tree_uuid=TREE, skill_uuid=SKILL,
                      from_version="1", to_version="2")
        assert out["data"]["truncated"] is True
        assert len(out["data"]["diff"]) <= skills.SKILL_TEXT_MAX
        assert "cut" in out["summary"]

    def test_missing_version_refused_before_any_call(self):
        out, sent = _run(server.skill_diff, {}, tree_uuid=TREE, skill_uuid=SKILL, from_version="", to_version="2")
        assert "error" in out and sent == []


class TestSkillDeletedList:
    @pytest.mark.parametrize("status", [403, 404])
    def test_not_an_editor(self, status):
        out, _ = _run(server.skill_deleted_list, {DELETED: Answer(status, {"message": "nope"}, False)},
                      tree_uuid=TREE)
        assert "only editors of the tree can list deleted skills" in out["error"].lower()
        assert out["status"] == status

    def test_lists_rows_with_a_next_step(self):
        body = {"skills": [{"uuid": SKILL, "lastPath": "lab/qc", "dateDeleted": "2026-12-10T00:00:00.000Z",
                            "lastVersionNumber": 3}], "stale": False}
        out, sent = _run(server.skill_deleted_list, {DELETED: _ok(body)}, tree_uuid=TREE)
        assert sent == [(DELETED, None)]
        assert out["data"]["skills"] == [{"uuid": SKILL, "last_path": "lab/qc",
                                          "deleted_at": "2026-12-10T00:00:00.000Z", "last_version": 3}]
        assert any("skill_revert" in step for step in out["next_steps"])
        assert any("skill_versions" in step for step in out["next_steps"])


WALK_ORDER = ["skills_catalog", "skills_browse", "skill_read", "skill_versions", "skill_diff", "skill_deleted_list"]


class TestSkillTextNeedsApproval:
    """Other people write skills, so no text here may send a client to follow
    one before the user has seen it and said yes."""

    def _reads(self):
        by_path, _ = _run(server.skill_read, {NODE: _ok(_node())}, tree_uuid=TREE, path="lab/qc")
        by_uuid, _ = _run(server.skill_read, {FILE: _ok(_file())}, tree_uuid=TREE, skill_uuid=SKILL)
        a_file, _ = _run(server.skill_read, {FILE: _ok(_file("reference/a.md", "one"))},
                         tree_uuid=TREE, skill_uuid=SKILL, file="reference/a.md")
        return [by_path, by_uuid, a_file]

    def test_every_read_says_so_before_any_other_step(self):
        for out in self._reads():
            assert out["next_steps"][0] == skills.APPROVAL_SENTENCE

    def test_the_sentence_asks_to_show_and_wait_for_a_yes(self):
        text = skills.APPROVAL_SENTENCE
        assert "whole text" in text and "says yes" in text and "Do not follow" in text

    def test_cut_text_is_never_offered_for_use(self):
        long = "x" * (skills.SKILL_TEXT_MAX + 1)
        by_path, _ = _run(server.skill_read, {NODE: _ok(_node(body=long))}, tree_uuid=TREE, path="lab/qc")
        by_uuid, _ = _run(server.skill_read, {FILE: _ok(_file(content=long))}, tree_uuid=TREE, skill_uuid=SKILL)
        for out in (by_path, by_uuid):
            assert out["next_steps"][0] == skills.CUT_SENTENCE
            assert skills.APPROVAL_SENTENCE not in out["next_steps"]

    def test_a_diff_with_text_says_so_too(self):
        route = f"{BASE}/trees/{TREE}/skills/{SKILL}/diff"
        out, _ = _run(server.skill_diff, {route: _ok({"from": 1, "to": 2, "diff": "+new"})},
                      tree_uuid=TREE, skill_uuid=SKILL, from_version="1", to_version="2")
        assert out["next_steps"] == [skills.APPROVAL_SENTENCE]

    def test_a_folder_has_no_skill_text_to_approve(self):
        node = _node()
        node["node"]["skillUuid"] = None
        out, _ = _run(server.skill_read, {NODE: _ok(node)}, tree_uuid=TREE, path="lab/qc")
        assert skills.APPROVAL_SENTENCE not in out["next_steps"]

    def test_instructions_look_only_when_asked_and_wait_for_a_yes(self):
        text = server.SERVER_INSTRUCTIONS
        assert "only when the user asks" in text
        assert "whole text" in text and "says yes" in text
        assert "might be covered" not in text

    def test_tool_text_and_recipe_say_the_same(self):
        assert "says yes" in server.skill_read.__doc__
        assert "Start here when a task might" not in server.skills_catalog.__doc__
        recipe = json.loads(server.get_started(topic="use_skills"))["data"]["recipes"][0]
        assert "user asks" in recipe["when"]
        assert "might be covered" not in recipe["when"]
        steps = " ".join(recipe["steps"])
        assert "whole text" in steps and "says yes" in steps


class TestSkillGuidance:
    def test_server_instructions_point_at_the_catalog(self):
        text = server.mcp.instructions or ""
        assert "skills_catalog" in text
        assert "skills_browse" in text and "skill_read" in text

    def test_use_skills_recipe_names_the_tools_in_walk_order(self):
        out = json.loads(server.get_started(topic="use_skills"))
        recipes = out["data"]["recipes"]
        assert [r["id"] for r in recipes] == ["use_skills"]
        text = " ".join(recipes[0]["steps"])
        positions = [text.index(name + "(") for name in WALK_ORDER]
        assert positions == sorted(positions)

    @pytest.mark.parametrize("topic", ["skill", "skills", "lab knowledge", "Lab Knowledge for QC"])
    def test_keywords_map_to_the_topic(self, topic):
        out = json.loads(server.get_started(topic=topic))
        assert [r["id"] for r in out["data"]["recipes"]] == ["use_skills"]

    def test_knowledge_alone_still_maps_to_knowledge_bases(self):
        out = json.loads(server.get_started(topic="knowledge"))
        assert [r["id"] for r in out["data"]["recipes"]] == ["answer_from_a_knowledge_base"]
