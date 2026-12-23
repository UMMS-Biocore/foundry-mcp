"""Tests for the skill tree tools: create, update, delete and restore a tree, the
list of deleted trees, owner discovery, and skill_create without a tree."""
import json
import uuid
from unittest.mock import MagicMock, patch

import pytest

from src.foundry_mcp import server, skill_trees, skill_writes, skills
from src.foundry_mcp.client import Answer, RequestFailed

TREE = "3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b"
OTHER = "1b2c3d4e-5f60-4a7b-8c9d-0e1f2a3b4c5d"
ORG = "9a7e1c2d-3e4f-4a6b-8f2b-8c1e5d4a4b6f"
SKILL = "5d4a3f2b-8c1e-4b6f-9a7e-1c2d3e4f5a6b"
CHANGE = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
BASE = "/api/v1/skills"
TREES = f"{BASE}/trees"
ONE = f"{TREES}/{TREE}"
DELETED = f"{TREES}/deleted"
OWNERS = f"{BASE}/owners"
PRIVATE = f"{BASE}/private/skills"
CREATE = f"{ONE}/skills"
HEAD = "a" * 40
NEW = "b" * 40
SKILL_MD = '---\nname: qc\ndescription: Check reads\nmetadata:\n  version: "1.0.0"\n---\n# QC\n'
MD = {"path": "SKILL.md", "content": SKILL_MD}


def _tree(**extra):
    return {"uuid": TREE, "slug": "lab", "title": "Lab", "description": "How the lab works", "tags": ["qc"],
            "kind": "organization", "ownerName": "Core", "dateCreated": "2026-12-01T10:00:00.000Z",
            "dateDeleted": None, **extra}


def _refused(status, reason, details=None):
    return Answer(status, {"message": "Refused.", "reason": reason, "details": details or {}}, False)


def _run(tool, routes, **kwargs):
    """Call a tool with send_request answering from {(method, endpoint): Answer or Exception}.
    Returns the parsed result and every call sent as (method, endpoint, params, data)."""
    sent = []

    def send(_client, method, endpoint, params=None, data=None, headers=None, retry=False, attempts=3):
        sent.append((method, endpoint, params, data))
        answer = routes.get((method, endpoint))
        if answer is None:
            raise AssertionError(f"unexpected call {method} {endpoint} {params}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(server, "get_client", return_value=MagicMock()), \
            patch.object(skills, "send_request", side_effect=send), \
            patch.object(skill_writes, "send_request", side_effect=send), \
            patch.object(skill_trees, "send_request", side_effect=send):
        result = json.loads(tool(**kwargs))
    return result, sent


def _wrote(**extra):
    return Answer(200, {"commit": NEW, "baseCommit": HEAD,
                        "skills": [{"uuid": SKILL, "path": "lab/qc", "versionNumber": 1}], **extra}, False)


class TestTreeCreate:
    def _create(self, **kwargs):
        args = {"owner_kind": "organization", "owner_id": ORG, "slug": "lab", "title": "Lab", **kwargs}
        return _run(server.skill_tree_create, {("POST", TREES): Answer(201, _tree(), False)}, **args)

    def test_tree_create_sends_the_owner(self):
        out, sent = self._create()
        [(method, endpoint, _, body)] = sent
        assert (method, endpoint) == ("POST", TREES)
        assert body == {"owner": {"kind": "organization", "organizationId": ORG}, "slug": "lab", "title": "Lab"}
        assert out["data"]["uuid"] == TREE and out["data"]["slug"] == "lab"

        _, sent = self._create(owner_kind="group", owner_id="12")
        assert sent[0][3]["owner"] == {"kind": "group", "groupId": 12}
        _, sent = self._create(owner_kind="private", owner_id="7", description="Mine", tags=["a"])
        assert sent[0][3]["owner"] == {"kind": "private", "userId": 7}
        assert sent[0][3]["description"] == "Mine" and sent[0][3]["tags"] == ["a"]
        _, sent = self._create(owner_kind="public", owner_id="")
        assert sent[0][3]["owner"] == {"kind": "public"}

    @pytest.mark.parametrize("kwargs", [
        {"owner_kind": "team"}, {"owner_kind": "organization", "owner_id": "not-a-uuid"},
        {"owner_kind": "group", "owner_id": "x"}, {"owner_kind": "group", "owner_id": ""},
        {"owner_kind": "private", "owner_id": "0"}, {"slug": "Bad Slug"}, {"title": " "}, {"tags": "a"},
    ])
    def test_a_bad_argument_sends_nothing(self, kwargs):
        out, sent = self._create(**kwargs)
        assert "error" in out and sent == []

    def test_an_owner_id_with_a_public_tree_is_refused(self):
        out, sent = self._create(owner_kind="public", owner_id="3")
        assert "error" in out and sent == []

    def test_a_taken_slug_is_not_retried_blindly(self):
        out, _ = _run(server.skill_tree_create, {("POST", TREES): _refused(409, "slug_taken")},
                      owner_kind="public", owner_id="", slug="lab", title="Lab")
        assert out["reason"] == "slug_taken" and out["status"] == 409


class TestTreeUpdate:
    def _update(self, answer=None, **kwargs):
        answer = answer or Answer(200, {**_tree(title="New"), "commit": NEW, "headCommit": NEW}, False)
        args = {"tree_uuid": TREE, "base_commit": HEAD, "title": "New", **kwargs}
        return _run(server.skill_tree_update, {("PATCH", ONE): answer}, **args)

    def test_tree_update_needs_a_base_commit_and_one_field(self):
        for base in ("", "abc", "A" * 40):
            out, sent = self._update(base_commit=base)
            assert "skills_catalog" in out["error"] and "head_commit" in out["error"] and sent == []
        out, sent = self._update(title="")
        assert "error" in out and sent == []
        out, sent = self._update()
        [(method, endpoint, _, body)] = sent
        assert (method, endpoint) == ("PATCH", ONE)
        assert body == {"changeId": body["changeId"], "baseCommit": HEAD, "title": "New"}
        assert uuid.UUID(body["changeId"]).version == 4
        assert out["data"]["commit"] == NEW and out["data"]["head_commit"] == NEW
        assert out["data"]["change_id"] == body["changeId"]
        assert any(NEW in step and "skill_tree_update" in step for step in out["next_steps"])

    def test_only_the_given_fields_are_sent(self):
        _, sent = self._update(title="", description="D", tags=["x", "y"])
        assert sent[0][3] == {"changeId": sent[0][3]["changeId"], "baseCommit": HEAD, "description": "D",
                              "tags": ["x", "y"]}
        _, sent = self._update(title="", tags=[])
        assert sent[0][3]["tags"] == []

    def test_tree_update_slug_is_not_a_parameter(self):
        with pytest.raises(TypeError):
            skill_trees.skill_tree_update(MagicMock(), TREE, HEAD, slug="x")
        assert "slug" not in server.skill_tree_update.__code__.co_varnames[:server.skill_tree_update.__code__.co_argcount]

    def test_tree_update_lost_answer_keeps_the_change_id(self):
        lost = RequestFailed("connection_failed", "Foundry Connect could not be reached (ConnectTimeout).", True)
        out, sent = self._update(lost)
        assert out["change_id"] == sent[0][3]["changeId"]
        assert "skill_tree_update" in out["next_steps"][0] and out["change_id"] in out["next_steps"][0]
        again, sent2 = self._update(change_id=out["change_id"])
        assert sent2[0][3]["changeId"] == out["change_id"] and "error" not in again

    def test_tree_update_conflict_says_read_again(self):
        out, _ = self._update(_refused(409, "conflict"))
        text = " ".join(out["next_steps"])
        assert "skills_catalog" in text and "head_commit" in text and "skill_tree_update" in text
        assert "skill_update" not in text.replace("skill_tree_update", "")

    def test_a_bad_change_id_sends_nothing(self):
        out, sent = self._update(change_id="again")
        assert "change_id" in out["error"] and sent == []


class TestTreeDeleteRestoreList:
    def test_tree_delete_and_restore_call_the_routes(self):
        out, sent = _run(server.skill_tree_delete, {("DELETE", ONE): Answer(204, None, False)}, tree_uuid=TREE)
        assert sent == [("DELETE", ONE, None, None)]
        assert "skill_tree_restore" in " ".join(out["next_steps"]) and TREE in " ".join(out["next_steps"])
        out, sent = _run(server.skill_tree_restore, {("POST", f"{ONE}/restore"): Answer(200, _tree(), False)},
                         tree_uuid=TREE)
        assert sent == [("POST", f"{ONE}/restore", None, None)]
        assert out["data"]["uuid"] == TREE

    def test_a_restore_is_sent_once_and_a_404_says_to_check_the_lists(self):
        out, sent = _run(server.skill_tree_restore, {("POST", f"{ONE}/restore"): _refused(404, "not_found")},
                         tree_uuid=TREE)
        assert len(sent) == 1 and "skill_tree_deleted_list" in out["next_steps"][0]
        assert "skills_catalog" in out["next_steps"][0]

    def test_delete_of_an_unmanaged_tree_is_a_refusal(self):
        out, _ = _run(server.skill_tree_delete, {("DELETE", ONE): _refused(404, "not_found")}, tree_uuid=TREE)
        assert out["status"] == 404

    def test_a_bad_uuid_sends_nothing(self):
        out, sent = _run(server.skill_tree_delete, {}, tree_uuid="nope")
        assert "tree_uuid" in out["error"] and sent == []

    def test_tree_deleted_list_shows_uuid_title_and_date(self):
        gone = _tree(dateDeleted="2026-12-20T09:00:00.000Z")
        out, sent = _run(server.skill_tree_deleted_list,
                         {("GET", DELETED): Answer(200, {"trees": [gone]}, False)})
        assert sent == [("GET", DELETED, None, None)]
        assert out["data"]["trees"] == [{"uuid": TREE, "title": "Lab", "slug": "lab", "owner_kind": "organization",
                                         "owner_name": "Core", "deleted_at": "2026-12-20T09:00:00.000Z"}]
        assert "skill_tree_restore" in " ".join(out["next_steps"])

    def test_an_empty_deleted_list_has_no_next_step(self):
        out, _ = _run(server.skill_tree_deleted_list, {("GET", DELETED): Answer(200, {"trees": []}, False)})
        assert out["data"]["trees"] == [] and "next_steps" not in out


class TestOwners:
    OWNERS_BODY = {"owners": [{"kind": "private", "id": "7", "name": "Me"},
                              {"kind": "organization", "id": ORG, "name": "Core"},
                              {"kind": "public", "id": None, "name": "Public"}], "truncated": False}

    def test_owners_list_names_kind_and_id(self):
        out, sent = _run(server.skill_owners_list, {("GET", OWNERS): Answer(200, self.OWNERS_BODY, False)})
        assert sent == [("GET", OWNERS, None, None)]
        assert out["data"]["owners"] == [{"kind": "private", "id": "7", "name": "Me"},
                                         {"kind": "organization", "id": ORG, "name": "Core"},
                                         {"kind": "public", "id": None, "name": "Public"}]
        assert out["data"]["truncated"] is False
        assert "skill_tree_create" in " ".join(out["next_steps"])

    def test_q_is_passed_and_bounded(self):
        _, sent = _run(server.skill_owners_list, {("GET", OWNERS): Answer(200, self.OWNERS_BODY, False)}, q=" co ")
        assert sent == [("GET", OWNERS, {"q": "co"}, None)]
        out, sent = _run(server.skill_owners_list, {}, q="x" * 101)
        assert "error" in out and sent == []

    def test_owners_list_says_when_truncated(self):
        out, _ = _run(server.skill_owners_list,
                      {("GET", OWNERS): Answer(200, {**self.OWNERS_BODY, "truncated": True}, False)})
        assert out["data"]["truncated"] is True
        assert "50" in out["summary"] and any("q" in step for step in out["next_steps"])


class TestCreateWithoutATree:
    def _create(self, answer, routes=None, **kwargs):
        args = {"path": "lab/qc", "files": [MD], **kwargs}
        return _run(server.skill_create, {("POST", PRIVATE): answer, **(routes or {})}, **args)

    def test_create_without_a_tree_uses_the_private_route(self):
        out, sent = self._create(_wrote(treeUuid=TREE))
        [(method, endpoint, _, body)] = sent
        assert (method, endpoint) == ("POST", PRIVATE)
        assert body == {"changeId": body["changeId"], "path": "lab/qc", "files": [MD]}
        assert out["data"]["tree_uuid"] == TREE and out["data"]["commit"] == NEW
        assert any(TREE in step for step in out["next_steps"])

    def test_a_given_tree_still_uses_its_own_route(self):
        out, sent = _run(server.skill_create, {("POST", CREATE): _wrote()}, tree_uuid=TREE, path="lab/qc",
                         files=[MD])
        assert sent[0][1] == CREATE and "tree_uuid" not in out["data"]

    def test_a_bad_tree_uuid_is_refused_not_treated_as_blank(self):
        out, sent = self._create(_wrote(treeUuid=TREE), tree_uuid="nope")
        assert "tree_uuid" in out["error"] and sent == []

    def test_an_answer_without_a_tree_uuid_still_reports_the_change(self):
        out, _ = self._create(_wrote())
        assert out["data"]["commit"] == NEW and "tree_uuid" not in out["data"]

    def test_create_without_a_tree_names_the_tree_on_failure(self):
        issues = [{"code": "x", "message": "A description is needed.", "path": "SKILL.md"}]
        out, sent = self._create(_refused(422, "invalid_skill", {"issues": issues, "treeUuid": TREE}))
        change_id = sent[0][3]["changeId"]
        first = out["next_steps"][0]
        assert TREE in first and "tree_uuid" in first and "no change_id" in first and change_id not in first
        assert "A description is needed." in " ".join(out["next_steps"][1:])

    def test_a_conflict_on_the_private_route_does_not_contradict_itself(self):
        out, _ = self._create(_refused(409, "conflict", {"treeUuid": TREE}))
        text = " ".join(out["next_steps"])
        assert "no change_id" in out["next_steps"][0] and "same" not in text

    def test_an_unknown_outcome_keeps_the_change_id(self):
        out, sent = self._create(_refused(409, "write_uncertain", {"treeUuid": TREE}))
        change_id = sent[0][3]["changeId"]
        assert TREE in out["next_steps"][0] and change_id in out["next_steps"][0]
        assert "no change_id" not in out["next_steps"][0]

    def test_tree_required_lists_the_trees(self):
        trees = [{"uuid": TREE, "title": "My skills"}, {"uuid": OTHER, "title": "Scratch"}]
        out, _ = self._create(_refused(409, "tree_required", {"trees": trees}))
        text = " ".join(out["next_steps"])
        for t in trees:
            assert t["uuid"] in text and t["title"] in text
        assert "tree_uuid" in text and out["reason"] == "tree_required"

    def test_tree_required_without_details_still_says_what_to_do(self):
        out, _ = self._create(Answer(409, {"message": "m", "reason": "tree_required"}, False))
        assert "tree_uuid" in " ".join(out["next_steps"])


def _state(on=True):
    return {"on": on, "reason": "on" if on else "excluded", "userCanSwitchOn": True, "blockers": []}


class TestCatalogAndBrowseFields:
    def test_catalog_and_browse_pass_the_new_fields(self):
        blocker = {"path": "lab", "scope": {"kind": "organization", "id": ORG, "name": "Core"},
                   "state": "excluded"}
        off = {"on": False, "reason": "excluded", "userCanSwitchOn": False, "blockers": [blocker]}
        entry = {"uuid": TREE, "slug": "lab", "title": "Lab", "description": None, "tags": [],
                 "ownerKind": "organization", "ownerName": "Core", "skillCount": 1, "state": off,
                 "canManage": True, "headCommit": HEAD}
        out, _ = _run(server.skills_catalog, {("GET", f"{BASE}/catalog"): Answer(
            200, {"entries": [entry], "nextCursor": None}, False)})
        tree = out["data"]["trees"][0]
        assert tree["can_manage"] is True and tree["head_commit"] == HEAD
        assert tree["blockers"] == [{"path": "lab", "scope": "organization", "scope_name": "Core",
                                     "state": "excluded"}]

        child = {"path": "lab/qc", "name": "qc", "description": "d", "type": "skill", "typeLabel": "Skill",
                 "typeDescription": "", "isLink": False, "hasChildren": False, "skillUuid": SKILL,
                 "state": off}
        body = {"tree": {"uuid": TREE, "title": "Lab", "canWrite": True, "canManage": True, "headCommit": HEAD},
                "path": "", "children": [child], "nextCursor": None, "stale": False,
                "brokenLinks": [{"path": "lab/old", "name": "old"}]}
        out, _ = _run(server.skills_browse, {("GET", f"{ONE}/browse"): Answer(200, body, False)}, tree_uuid=TREE)
        assert out["data"]["can_manage"] is True and out["data"]["head_commit"] == HEAD
        assert out["data"]["broken_links"] == [{"path": "lab/old", "name": "old"}]
        assert out["data"]["children"][0]["blockers"] == tree["blockers"]
        assert any("lab/old" in step for step in out["next_steps"])

    def test_older_backend_answers_leave_the_fields_empty(self):
        entry = {"uuid": TREE, "title": "Lab", "state": _state()}
        out, _ = _run(server.skills_catalog, {("GET", f"{BASE}/catalog"): Answer(
            200, {"entries": [entry], "nextCursor": None}, False)})
        tree = out["data"]["trees"][0]
        assert tree["can_manage"] is False and tree["head_commit"] is None and tree["blockers"] == []
