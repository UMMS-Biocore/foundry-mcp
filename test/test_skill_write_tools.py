"""Tests for the tools that change skills: create, update, move, delete and
revert. Every write carries a change id, so a lost answer is retried and never
lands twice, and no tool replaces text the caller cannot have read."""
import json
import uuid
from unittest.mock import MagicMock, patch

import pytest

from src.foundry_mcp import server, skill_writes, skills
from src.foundry_mcp.client import Answer, RequestFailed

TREE = "3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b"
SKILL = "9a7e1c2d-3e4f-4a6b-8f2b-8c1e5d4a4b6f"
CHILD = "1b2c3d4e-5f60-4a7b-8c9d-0e1f2a3b4c5d"
CHANGE = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
BASE = "/api/v1/skills"
CREATE = f"{BASE}/trees/{TREE}/skills"
ONE = f"{CREATE}/{SKILL}"
FILE = f"{ONE}/file"
NODE = f"{BASE}/trees/{TREE}/node"
HEAD = "a" * 40
NEW = "b" * 40
SKILL_MD = '---\nname: qc\ndescription: Check reads\nmetadata:\n  version: "1.0.0"\n---\n# QC\n'
MD = {"path": "SKILL.md", "content": SKILL_MD}


def _file(path="SKILL.md", content="# QC\n", binary=False, deleted=False, truncated=False,
          files=("SKILL.md", "reference/a.md")):
    return Answer(200, {
        "skill": {"uuid": SKILL, "deleted": deleted}, "versionNumber": 3, "commit": "c" * 40, "headCommit": HEAD,
        "canWrite": True, "skillPath": "lab/qc", "file": {"path": path, "size": len(content)}, "binary": binary,
        "content": None if binary else content, "truncated": truncated,
        "files": [{"path": f, "size": 5} for f in files], "stale": False,
    }, False)


def _wrote(*rows, **extra):
    rows = rows or ((SKILL, "lab/qc", 4),)
    return Answer(200, {"commit": NEW, "baseCommit": HEAD,
                        "skills": [{"uuid": u, "path": p, "versionNumber": n} for u, p, n in rows], **extra}, False)


def _refused(status, reason, details=None):
    return Answer(status, {"message": "Refused.", "reason": reason, "details": details or {}}, False)


def _run(tool, routes, **kwargs):
    """Call a tool with send_request answering from {(method, endpoint) or
    (method, endpoint, path param): Answer or Exception}. Returns the parsed
    result and every call sent as (method, endpoint, params, data)."""
    sent = []

    def send(_client, method, endpoint, params=None, data=None, headers=None, retry=False, attempts=3):
        assert retry is True, "every skill call is safe to repeat"
        sent.append((method, endpoint, params, data))
        exact = (method, endpoint, (params or {}).get("path"))
        answer = routes.get(exact, routes.get((method, endpoint)))
        if answer is None:
            raise AssertionError(f"unexpected call {method} {endpoint} {params}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(server, "get_client", return_value=MagicMock()), \
            patch.object(skills, "send_request", side_effect=send), \
            patch.object(skill_writes, "send_request", side_effect=send):
        result = json.loads(tool(**kwargs))
    return result, sent


def _writes(sent):
    return [call for call in sent if call[0] != "GET"]


def _create(answer, **kwargs):
    args = {"tree_uuid": TREE, "path": "lab/qc", "files": [MD], **kwargs}
    return _run(server.skill_create, {("POST", CREATE): answer}, **args)


def _update(answer, routes=None, **kwargs):
    args = {"tree_uuid": TREE, "skill_uuid": SKILL, "base_commit": HEAD, "files": [MD], **kwargs}
    return _run(server.skill_update, {("GET", FILE, "SKILL.md"): _file(), ("PUT", ONE): answer, **(routes or {})},
                **args)


class TestSkillCreate:
    def test_create_sends_the_files_and_a_change_id(self):
        out, sent = _create(_wrote((SKILL, "lab/qc", 1)))
        [(method, endpoint, params, body)] = sent
        assert (method, endpoint, params) == ("POST", CREATE, None)
        assert uuid.UUID(body["changeId"]).version == 4
        assert body == {"changeId": body["changeId"], "path": "lab/qc", "files": [MD]}
        assert out["data"] == {"commit": NEW, "skills": [{"skill_uuid": SKILL, "path": "lab/qc", "version": 1}],
                               "change_id": body["changeId"]}

    def test_create_needs_skill_md(self):
        out, sent = _create(_wrote(), files=[{"path": "reference/a.md", "content": "a"}])
        assert "SKILL.md" in out["error"] and sent == []

    def test_a_file_with_an_unknown_key_sends_nothing(self):
        """Dropping `encoding` would store the base64 letters as the file's text."""
        out, sent = _create(_wrote(), files=[MD, {"path": "a.png", "content": "iVBO", "encoding": "base64"}])
        assert "encoding" in out["error"] and sent == []

    def test_a_taken_path_may_hold_files_of_the_skill_above(self):
        out, _ = _create(_refused(409, "path_occupied", {"path": "lab/qc"}))
        assert "skill_read" in out["next_steps"][0] and "skill above" in out["next_steps"][0]

    @pytest.mark.parametrize("files", [[], ["SKILL.md"], [{"path": "SKILL.md"}], [{"path": "../x", "content": "a"}]])
    def test_malformed_files_send_nothing(self, files):
        out, sent = _create(_wrote(), files=files)
        assert "error" in out and sent == []

    def test_a_bad_change_id_sends_nothing(self):
        out, sent = _create(_wrote(), change_id="again")
        assert "change_id" in out["error"] and sent == []

    def test_parent_missing_names_the_folder(self):
        out, _ = _create(_refused(409, "parent_missing", {"path": "lab"}))
        assert "skill at lab first" in out["next_steps"][0]

    def test_invalid_skill_lists_the_issues(self):
        issues = [{"code": "name_mismatch", "message": "The name must match the folder.", "path": "SKILL.md"},
                  {"code": "description_missing", "message": "A description is needed."}]
        out, _ = _create(_refused(422, "invalid_skill", {"issues": issues}))
        text = " ".join(out["next_steps"])
        assert "The name must match the folder." in text and "A description is needed." in text
        assert out["details"] == {"issues": issues}


class TestLostAnswers:
    def _says_retry(self, out, change_id):
        assert out["change_id"] == change_id
        assert "same arguments" in out["next_steps"][0] and change_id in out["next_steps"][0]

    def test_a_lost_answer_names_the_change_id(self):
        out, sent = _create(RequestFailed("connection_failed", "Could not be reached.", True))
        self._says_retry(out, sent[0][3]["changeId"])

    def test_nothing_sent_asks_for_no_retry(self):
        out, _ = _create(RequestFailed("invalid_hostname", "Not a usable URL.", False))
        assert "next_steps" not in out

    @pytest.mark.parametrize("reason", ["write_uncertain", "lock_timeout"])
    def test_uncertain_and_busy_keep_the_change_id(self, reason):
        out, _ = _create(_refused(503, reason), change_id=CHANGE)
        self._says_retry(out, CHANGE)

    @pytest.mark.parametrize("answer", [Answer(502, None, True), Answer(504, None, True), Answer(200, None, False)])
    def test_an_answer_that_says_nothing_keeps_the_change_id(self, answer):
        out, _ = _create(answer, change_id=CHANGE)
        self._says_retry(out, CHANGE)

    @pytest.mark.parametrize("status,reason", [(503, "storage_unavailable"), (409, "repository_path_occupied"),
                                               (403, None), (404, None)])
    def test_a_refusal_after_a_lost_try_does_not_hide_the_change(self, status, reason):
        """These are raised before the server looks the change id up."""
        lost = Answer(status, {"message": "Refused.", "reason": reason}, True)
        out, sent = _revert(lost, version="#1")
        assert out["change_id"] == sent[0][3]["changeId"]
        assert "may have been made" in out["next_steps"][0] and "skill_versions" in out["next_steps"][0]
        assert out["change_id"] in out["next_steps"][0]

    @pytest.mark.parametrize("status,reason", [(503, "storage_unavailable"), (403, None)])
    def test_the_same_refusal_of_a_retry_does_not_hide_it_either(self, status, reason):
        out, _ = _revert(_refused(status, reason), version="#1", change_id=CHANGE)
        assert "may have been made" in out["next_steps"][0] and CHANGE in out["next_steps"][0]

    @pytest.mark.parametrize("status,reason", [(503, "storage_unavailable"), (403, None)])
    def test_a_first_try_that_is_refused_is_only_refused(self, status, reason):
        out, _ = _revert(_refused(status, reason), version="#1")
        assert "next_steps" not in out

    def test_a_refusal_made_after_the_lookup_is_final(self):
        lost = Answer(409, {"message": "Refused.", "reason": "conflict", "details": {"currentHead": NEW}}, True)
        out, _ = _update(lost)
        assert "no change_id" in out["next_steps"][0]

    @pytest.mark.parametrize("failure", [RequestFailed("connection_failed", "Could not be reached.", True),
                                         Answer(503, None, True)])
    def test_a_retry_that_fails_on_a_read_keeps_the_change_id(self, failure):
        for out, sent in (_update(_wrote(), {("GET", FILE, "SKILL.md"): failure}, change_id=CHANGE),
                          _delete(_wrote(), versions=failure, change_id=CHANGE),
                          _delete(_wrote(), children=failure, change_id=CHANGE)):
            self._says_retry(out, CHANGE)
            assert _writes(sent) == []

    def test_a_first_try_that_fails_on_a_read_changed_nothing(self):
        out, _ = _delete(_wrote(), versions=Answer(503, None, True))
        assert "change_id" not in out and "next_steps" not in out

    def test_a_retry_sends_the_id_it_was_given(self):
        _, sent = _create(_wrote(), change_id=CHANGE)
        assert sent[0][3]["changeId"] == CHANGE


class TestSkillUpdate:
    def test_update_puts_and_removes_in_one_change(self):
        out, sent = _update(_wrote(), remove=["reference/a.md"], semver="1.0.1")
        [(method, endpoint, params, body)] = _writes(sent)
        assert (method, endpoint, params) == ("PUT", ONE, None)
        assert body == {"changeId": body["changeId"], "baseCommit": HEAD, "put": [MD], "remove": ["reference/a.md"],
                        "semver": "1.0.1"}
        assert out["data"]["skills"] == [{"skill_uuid": SKILL, "path": "lab/qc", "version": 4}]

    @pytest.mark.parametrize("base", ["", "HEAD", "abc123"])
    def test_update_needs_a_base_commit(self, base):
        out, sent = _update(_wrote(), base_commit=base)
        assert "skill_read" in out["error"] and sent == []

    def test_nothing_to_put_or_remove_sends_nothing(self):
        out, sent = _update(_wrote(), files=[])
        assert "error" in out and sent == []

    @pytest.mark.parametrize("current", [
        _file("reference/a.md", "x" * 100_001),
        _file("reference/a.md", "x" * 50, truncated=True),
        _file("reference/a.md", binary=True),
    ])
    def test_update_refuses_a_file_too_long_to_have_been_read(self, current):
        out, sent = _update(_wrote(), {("GET", FILE, "reference/a.md"): current},
                            files=[{"path": "reference/a.md", "content": "short"}])
        assert "reference/a.md" in out["error"]
        assert _writes(sent) == []

    def test_update_refuses_a_skill_md_too_long_to_have_been_read(self):
        out, sent = _update(_wrote(), {("GET", FILE, "SKILL.md"): _file(content="x" * 100_001)})
        assert "SKILL.md" in out["error"] and _writes(sent) == []

    def test_a_long_file_that_already_holds_the_text_is_sent(self):
        """The retry of a change that landed must reach the server."""
        text = "x" * 100_001
        _, sent = _update(_wrote(), {("GET", FILE, "reference/a.md"): _file("reference/a.md", text)},
                          files=[{"path": "reference/a.md", "content": text}], change_id=CHANGE)
        assert len(_writes(sent)) == 1

    def test_a_new_file_is_sent(self):
        put = [{"path": "reference/new.md", "content": "new"}]
        _, sent = _update(_wrote(), {("GET", NODE): Answer(404, None, False)}, files=put)
        assert _writes(sent)[0][3]["put"] == put

    def test_a_file_of_a_nested_skill_is_not_replaced_unseen(self):
        node = Answer(200, {"node": {"path": "lab/qc/deep", "skillUuid": CHILD}}, False)
        out, sent = _update(_wrote(), {("GET", NODE, "lab/qc/deep"): node},
                            files=[{"path": "deep/notes/a.md", "content": "a"}])
        assert CHILD in json.dumps(out) and "deep/notes/a.md" in out["error"]
        assert _writes(sent) == []

    @pytest.mark.parametrize("files", [[], [MD]])
    def test_a_file_of_a_nested_skill_is_not_removed(self, files):
        node = Answer(200, {"node": {"path": "lab/qc/deep", "skillUuid": CHILD}}, False)
        out, sent = _update(_wrote(), {("GET", NODE, "lab/qc/deep"): node}, files=files,
                            remove=["deep/reference/a.md"])
        assert CHILD in json.dumps(out) and "deep/reference/a.md" in out["error"]
        assert _writes(sent) == []

    def test_the_retry_of_a_removal_that_landed_is_sent(self):
        _, sent = _update(_wrote(), {("GET", FILE, "SKILL.md"): _file(files=("SKILL.md",)),
                                     ("GET", NODE): Answer(404, None, False)},
                          files=[], remove=["reference/a.md"], change_id=CHANGE)
        assert _writes(sent)[0][3]["remove"] == ["reference/a.md"]

    def test_the_new_commit_is_offered_for_text_stored_as_sent(self):
        out, _ = _update(_wrote())
        assert f"base_commit {NEW}" in out["next_steps"][1]

    def test_a_version_written_for_the_caller_must_be_read_first(self):
        """The caller's SKILL.md still holds the old version, so the new commit would let it undo this one."""
        out, _ = _update(_wrote(), semver="1.0.1")
        assert NEW not in " ".join(out["next_steps"])
        assert "skill_read" in out["next_steps"][1] and "base_commit" in out["next_steps"][1]

    def test_the_retry_on_a_skill_deleted_since_is_sent(self):
        _, sent = _update(_wrote(), {("GET", FILE, "SKILL.md"): _file(deleted=True)}, change_id=CHANGE)
        assert len(_writes(sent)) == 1

    def test_a_deleted_skill_points_at_revert(self):
        out, sent = _update(_wrote(), {("GET", FILE, "SKILL.md"): _file(deleted=True)})
        assert "deleted" in out["error"] and "skill_revert" in out["next_steps"][0]
        assert _writes(sent) == []

    def test_conflict_says_read_again(self):
        out, _ = _update(_refused(409, "conflict", {"currentHead": NEW}))
        step = out["next_steps"][0]
        assert "skill_read" in step and "base_commit" in step and "no change_id" in step

    def test_a_used_change_id_is_dropped(self):
        out, _ = _update(_refused(409, "change_id_reused"), change_id=CHANGE)
        assert "no change_id" in out["next_steps"][0] and "skill_versions" in out["next_steps"][0]

    def test_a_public_version_names_the_highest(self):
        out, _ = _update(_refused(422, "public_version_not_raised", {"highest": "1.2.0"}))
        assert "1.2.0" in out["next_steps"][0] and "semver" in out["next_steps"][0]


MOVE = f"{ONE}/move"
REVERT = f"{ONE}/revert"
VERSIONS = f"{ONE}/versions"
BROWSE = f"{BASE}/trees/{TREE}/browse"
BRANCH = ((SKILL, "lab/qc", 5), (CHILD, "lab/qc/deep", 2), ("2" + CHILD[1:], "lab/qc/wide", 2))


def _versions(deleted=False):
    rows = [{"versionNumber": 1, "path": "lab/qc", "deletion": False}]
    if deleted:
        rows.append({"versionNumber": 2, "path": "lab/qc", "deletion": True})
    return Answer(200, {"skill": {"uuid": SKILL, "path": None if deleted else "lab/qc", "deleted": deleted},
                        "versions": rows, "stale": False}, False)


def _children(*paths, more=None):
    return Answer(200, {"tree": {"uuid": TREE, "title": "Lab"}, "path": "lab/qc", "nextCursor": more, "stale": False,
                        "children": [{"path": p, "skillUuid": CHILD, "hasChildren": False} for p in paths]}, False)


def _delete(answer, versions=None, children=None, **kwargs):
    return _run(server.skill_delete, {("GET", VERSIONS): versions or _versions(),
                                      ("GET", BROWSE): children or _children(), ("DELETE", ONE): answer},
                tree_uuid=TREE, skill_uuid=SKILL, **kwargs)


def _revert(answer, **kwargs):
    return _run(server.skill_revert, {("POST", REVERT): answer}, tree_uuid=TREE, skill_uuid=SKILL, **kwargs)


class TestSkillMove:
    def test_move_sends_the_new_path(self):
        out, sent = _run(server.skill_move, {("POST", MOVE): _wrote((SKILL, "methods/qc", 5))}, tree_uuid=TREE,
                         skill_uuid=SKILL, to_path="methods/qc", base_commit=HEAD)
        [(_, _, _, body)] = sent
        assert body == {"changeId": body["changeId"], "to": "methods/qc", "baseCommit": HEAD}
        assert "methods/qc" in out["summary"]

    def test_move_reports_every_skill_moved(self):
        out, _ = _run(server.skill_move, {("POST", MOVE): _wrote(*BRANCH)}, tree_uuid=TREE, skill_uuid=SKILL,
                      to_path="lab/qc")
        assert len(out["data"]["skills"]) == 3
        assert all(path in out["summary"] for _, path, _ in BRANCH)

    def test_a_taken_path_asks_for_another(self):
        out, _ = _run(server.skill_move, {("POST", MOVE): _refused(409, "path_occupied", {"path": "methods/qc"})},
                      tree_uuid=TREE, skill_uuid=SKILL, to_path="methods/qc")
        assert "another to_path" in out["next_steps"][0]

    def test_conflict_says_read_again(self):
        conflict = _refused(409, "conflict", {"currentHead": NEW})
        for name, (out, _) in {
            "skill_move": _run(server.skill_move, {("POST", MOVE): conflict}, tree_uuid=TREE, skill_uuid=SKILL,
                               to_path="methods/qc", base_commit=HEAD),
            "skill_delete": _delete(conflict, base_commit=HEAD),
            "skill_revert": _revert(conflict, version="#1", base_commit=HEAD),
        }.items():
            step = out["next_steps"][0]
            assert "skill_read" in step and f"call {name} with the new base_commit and no change_id" in step

    def test_a_move_that_renames_says_the_last_part_stays(self):
        issues = [{"code": "name_folder_mismatch", "message": 'name must equal the folder name "new".',
                   "path": "lab/new/SKILL.md"}]
        out, _ = _run(server.skill_move, {("POST", MOVE): _refused(422, "invalid_skill", {"issues": issues})},
                      tree_uuid=TREE, skill_uuid=SKILL, to_path="lab/new")
        assert "last part" in out["next_steps"][0]


class TestSkillDelete:
    def test_delete_sends_the_change_id_as_a_query(self):
        out, sent = _delete(_wrote((SKILL, "lab/qc", 5)))
        [(method, _, params, body)] = _writes(sent)
        assert method == "DELETE" and body is None
        assert params == {"changeId": out["data"]["change_id"]}
        assert any("skill_revert" in step for step in out["next_steps"])

    def test_delete_refuses_a_branch_unless_told(self):
        children = _children("lab/qc/deep", "lab/qc/wide")
        out, sent = _delete(_wrote(*BRANCH), children=children)
        assert "lab/qc/deep" in out["error"] and "lab/qc/wide" in out["error"]
        assert "include_nested=true" in out["next_steps"][0]
        assert _writes(sent) == []
        out, sent = _delete(_wrote(*BRANCH), children=children, include_nested=True)
        assert len(_writes(sent)) == 1
        assert all(path in out["summary"] for _, path, _ in BRANCH)

    def test_a_long_branch_says_there_are_more(self):
        out, _ = _delete(_wrote(), children=_children("lab/qc/deep", more="n2"))
        assert "more" in out["error"]

    def test_delete_sends_the_base_commit(self):
        _, sent = _delete(_wrote(), base_commit=HEAD)
        assert _writes(sent)[0][2]["baseCommit"] == HEAD

    def test_an_out_of_date_browse_does_not_prove_there_is_nothing_below(self):
        stale = _children()
        stale.body["stale"] = True
        out, sent = _delete(_wrote(), children=stale)
        assert "out of date" in out["error"] and _writes(sent) == []
        _, sent = _delete(_wrote(), children=stale, include_nested=True)
        assert len(_writes(sent)) == 1

    def test_already_deleted_points_at_revert(self):
        out, sent = _delete(_wrote(), versions=_versions(deleted=True))
        assert "already deleted" in out["summary"] and "skill_revert" in out["next_steps"][0]
        assert _writes(sent) == []

    def test_the_retry_of_a_delete_that_landed_gets_its_result(self):
        out, sent = _delete(_wrote((SKILL, "lab/qc", 2)), versions=_versions(deleted=True), change_id=CHANGE)
        assert _writes(sent)[0][2] == {"changeId": CHANGE}
        assert out["data"]["commit"] == NEW

    def test_a_retry_with_an_unknown_id_says_already_deleted(self):
        out, _ = _delete(Answer(404, {"message": "The skill does not exist."}, False),
                         versions=_versions(deleted=True), change_id=CHANGE)
        assert "already deleted" in out["summary"]


class TestSkillRevert:
    def test_revert_sends_the_version_in_the_body(self):
        out, sent = _revert(_wrote(semver="1.0.4"), version="#3", semver="1.0.4", base_commit=HEAD)
        [(_, _, params, body)] = sent
        assert params is None
        assert body == {"changeId": body["changeId"], "version": "#3", "semver": "1.0.4", "baseCommit": HEAD}
        assert "#3" in out["summary"] and out["data"]["semver"] == "1.0.4"

    def test_restore_needs_no_version(self):
        out, sent = _revert(_wrote((SKILL, "lab/qc", 4), semver=None))
        assert list(sent[0][3]) == ["changeId"]
        assert "lab/qc" in out["summary"]

    def test_restore_with_the_parent_gone(self):
        out, _ = _revert(_refused(409, "parent_missing", {"path": "lab"}))
        assert "skill at lab first" in out["next_steps"][0] and "skill_deleted_list" in out["next_steps"][0]

    def test_restore_onto_a_taken_path(self):
        out, _ = _revert(_refused(409, "path_occupied", {"path": "lab/qc"}))
        assert "path" in out["next_steps"][0] and "same folder name" in out["next_steps"][0]

    def test_revert_onto_a_nested_skill_names_it(self):
        """A live skill cannot take a path, so the step must not only offer one."""
        out, _ = _revert(_refused(409, "path_occupied", {"path": "lab/qc/deep"}), version="#1")
        step = out["next_steps"][0]
        assert "lab/qc/deep" in step and "another version" in step

    def test_a_reverted_text_must_be_read_before_a_change(self):
        out, _ = _revert(_wrote(semver="1.0.4"), version="#3")
        assert NEW not in " ".join(out["next_steps"])
        assert "skill_read" in out["next_steps"][0] and "base_commit" in out["next_steps"][0]
