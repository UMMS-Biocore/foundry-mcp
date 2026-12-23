"""Tests for the inclusion, activation and scope discovery tools."""
import json
from unittest.mock import MagicMock, patch

import pytest

from src.foundry_mcp import server, skill_matching, skill_trees, skills
from src.foundry_mcp.client import Answer, RequestFailed

TREE = "3f2b8c1e-5d4a-4b6f-9a7e-1c2d3e4f5a6b"
ORG = "9a7e1c2d-3e4f-4a6b-8f2b-8c1e5d4a4b6f"
BASE = "/api/v1/skills"
INCLUSION = f"{BASE}/trees/{TREE}/inclusion"
ACTIVATION = f"{BASE}/trees/{TREE}/activation"
SCOPES = f"{BASE}/scopes"


def _refused(status, reason=None, message="Refused."):
    body = {"message": message, "details": {}}
    if reason:
        body["reason"] = reason
    return Answer(status, body, False)


def _run(tool, routes, **kwargs):
    sent = []

    def send(_client, method, endpoint, params=None, data=None, headers=None, retry=False, attempts=3):
        sent.append((method, endpoint, params, data, retry))
        answer = routes.get((method, endpoint))
        if answer is None:
            raise AssertionError(f"unexpected call {method} {endpoint} {params}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(server, "get_client", return_value=MagicMock()), \
            patch.object(skills, "send_request", side_effect=send), \
            patch.object(skill_matching, "send_request", side_effect=send), \
            patch.object(skill_trees, "send_request", side_effect=send):
        result = json.loads(tool(**kwargs))
    return result, sent


def _row(path="lab/qc", scope=None, state="excluded", orphaned=False, can_change=True):
    return {"path": path, "scope": scope or {"kind": "organization", "id": ORG, "name": "Core"}, "state": state,
            "setBy": {"id": 3, "name": "Ada"} if can_change else None, "dateSet": "2026-12-01T10:00:00.000Z",
            "orphaned": orphaned, "canChange": can_change}


class TestInclusionList:
    def test_inclusion_list_marks_orphans_and_who_may_change_them(self):
        rows = [_row(), _row(path="lab/gone", orphaned=True), _row(path="lab/x", can_change=False)]
        out, sent = _run(server.skill_inclusion_list, {("GET", INCLUSION): Answer(200, {"rows": rows}, False)},
                         tree_uuid=TREE)
        assert sent[0][:2] == ("GET", INCLUSION)
        data = out["data"]["rows"]
        assert [r["orphaned"] for r in data] == [False, True, False]
        assert [r["can_change"] for r in data] == [True, True, False]
        assert data[0]["scope_kind"] == "organization" and data[0]["scope_name"] == "Core"
        assert data[2]["set_by"] is None and data[0]["set_by"] == "Ada"
        assert "1 orphaned" in out["summary"]
        steps = " ".join(out["next_steps"])
        assert "skill_set_inclusion" in steps and "included" in steps

    def test_inclusion_list_with_no_rows(self):
        out, _ = _run(server.skill_inclusion_list, {("GET", INCLUSION): Answer(200, {"rows": []}, False)},
                      tree_uuid=TREE)
        assert out["data"]["rows"] == [] and "orphan" not in out["summary"]

    def test_inclusion_list_rejects_a_bad_uuid(self):
        out, _ = _run(server.skill_inclusion_list, {}, tree_uuid="nope")
        assert "uuid" in out["error"]


class TestSetInclusion:
    def _set(self, **kwargs):
        args = {"tree_uuid": TREE, "path": "lab/qc", "state": "excluded", **kwargs}
        return _run(server.skill_set_inclusion, {("PUT", INCLUSION): Answer(204, None, False)}, **args)

    def test_set_inclusion_sends_the_scope(self):
        _, sent = self._set()
        assert sent[0][3] == {"path": "lab/qc", "scope": {"kind": "tree"}, "state": "excluded"}
        _, sent = self._set(scope_kind="organization", scope_id=ORG, state="off_by_default")
        assert sent[0][3]["scope"] == {"kind": "organization", "organizationId": ORG}
        assert sent[0][3]["state"] == "off_by_default"
        _, sent = self._set(scope_kind="group", scope_id="12", path="")
        assert sent[0][3]["scope"] == {"kind": "group", "groupId": 12} and sent[0][3]["path"] == ""
        assert sent[0][4] is True  # a setting: sending it again is harmless

    @pytest.mark.parametrize("kwargs, message", [
        ({"state": "maybe"}, "state must be one of"), ({"scope_kind": "private"}, "scope_kind must be one of"),
        ({"scope_kind": "organization", "scope_id": "x"}, "scope_id must be a uuid"),
        ({"scope_kind": "group", "scope_id": "0"}, "scope_id of a group"),
        ({"scope_kind": "tree", "scope_id": "5"}, "no scope_id"), ({"path": "Bad Path"}, "skill path"),
    ])
    def test_set_inclusion_rejects_bad_input(self, kwargs, message):
        out, _ = _run(server.skill_set_inclusion, {}, **{"tree_uuid": TREE, "path": "lab/qc", "state": "excluded",
                                                         **kwargs})
        assert message in out["error"]

    def test_set_inclusion_clears_an_orphan(self):
        out, sent = self._set(path="lab/gone", state="included")
        assert sent[0][3]["state"] == "included" and sent[0][3]["path"] == "lab/gone"
        assert "gone" in out["summary"]

    def test_set_inclusion_refusal_names_the_right(self):
        routes = {("PUT", INCLUSION): _refused(403, "no_permission", "No.")}
        out, _ = _run(server.skill_set_inclusion, routes, tree_uuid=TREE, path="lab/qc", state="excluded", scope_kind="organization",
                      scope_id=ORG)
        assert out["status"] == 403
        steps = " ".join(out["next_steps"])
        assert "skill_scopes_list" in steps and "tree manager" in steps and "organization or group" in steps
        assert "skills_catalog" not in steps

    def test_set_inclusion_unknown_scope_points_at_the_state_tools(self):
        routes = {("PUT", INCLUSION): _refused(404)}
        out, _ = _run(server.skill_set_inclusion, routes, tree_uuid=TREE, path="lab/qc", state="excluded")
        steps = " ".join(out["next_steps"])
        assert "skill_inclusion_list" in steps and "skill_scopes_list" in steps


class TestRefusalSteps:
    def test_status_400_steps(self):
        out, _ = _run(server.skill_set_inclusion, {("PUT", INCLUSION): _refused(400)}, tree_uuid=TREE,
                      path="lab/qc", state="excluded")
        assert "skills_browse" in " ".join(out["next_steps"])
        out, _ = _run(server.skill_set_active, {("PUT", ACTIVATION): _refused(400)}, tree_uuid=TREE, active="on",
                      path="lab/qc")
        assert "switch that folder on first" in " ".join(out["next_steps"])

    def test_set_active_404_step(self):
        out, _ = _run(server.skill_set_active, {("PUT", ACTIVATION): _refused(404)}, tree_uuid=TREE, active="on")
        assert "skills_catalog" in " ".join(out["next_steps"])

    def test_no_answer_names_the_same_action_in_message_and_step(self):
        lost = RequestFailed("connection_failed", "Foundry Connect did not answer.", True)
        out, _ = _run(server.skill_set_inclusion, {("PUT", INCLUSION): lost}, tree_uuid=TREE, path="lab/qc",
                      state="excluded")
        assert "skill_inclusion_list" in out["error"] and "skill_inclusion_list" in " ".join(out["next_steps"])
        out, _ = _run(server.skill_set_active, {("PUT", ACTIVATION): lost}, tree_uuid=TREE, active="on")
        assert out["status"] is None and "may have been made" in out["error"]
        assert "send skill_set_active again" in out["error"]
        assert "send skill_set_active again" in " ".join(out["next_steps"]).lower()


class TestSetActive:
    def _state(self, **extra):
        return {"on": True, "reason": "on", "userCanSwitchOn": True, "blockers": [], **extra}

    def _set(self, answer=None, **kwargs):
        args = {"tree_uuid": TREE, "active": "on", **kwargs}
        return _run(server.skill_set_active, {("PUT", ACTIVATION): answer or Answer(200, self._state(), False)}, **args)

    def test_set_active_reset_sends_null(self):
        _, sent = self._set(active="reset", path="lab/qc")
        assert sent[0][3] == {"path": "lab/qc", "active": None}
        _, sent = self._set(active="off")
        assert sent[0][3] == {"path": "", "active": False}
        _, sent = self._set(active=" ON ")
        assert sent[0][3]["active"] is True and sent[0][4] is True

    @pytest.mark.parametrize("word", ["true", "yes", "", "toggle", True])
    def test_set_active_rejects_other_words(self, word):
        out, _ = _run(server.skill_set_active, {}, tree_uuid=TREE, active=word)
        assert "on" in out["error"] and "off" in out["error"] and "reset" in out["error"]

    def test_set_active_answers_the_state_with_blockers(self):
        state = {"on": False, "reason": "excluded", "userCanSwitchOn": False, "blockers": [
            {"path": "lab", "scope": {"kind": "organization", "id": ORG, "name": "Core"}, "state": "excluded"},
            {"path": "lab/qc", "scope": {"kind": "tree", "id": "", "name": None}, "state": "off_by_default"},
            {"path": "lab/qc", "scope": {"kind": "group", "id": "4", "name": "Bench"}, "state": "excluded"}]}
        out, _ = self._set(Answer(200, state, False), path="lab/qc")
        assert out["data"]["on"] is False and out["data"]["reason"] == "excluded"
        assert out["data"]["blockers"][0] == {"path": "lab", "scope_kind": "organization", "scope_id": ORG,
                                              "scope_name": "Core", "state": "excluded"}
        assert "lab" in out["summary"] and "Core" in out["summary"] and "2 more" in out["summary"]
        assert "skill_inclusion_list" in " ".join(out["next_steps"])

    def test_set_active_on_state_and_user_off(self):
        out, _ = self._set()
        assert out["data"]["on"] is True and "on" in out["summary"]
        off = self._state(on=False, reason="user_off", switchedOffAt="lab")
        out, _ = self._set(Answer(200, off, False), active="off")
        assert out["data"]["switched_off_at"] == "lab"

    def test_set_active_off_by_default_can_be_switched_on_by_the_person(self):
        state = {"on": False, "reason": "off_by_default", "userCanSwitchOn": True, "blockers": [
            {"path": "lab/qc", "scope": {"kind": "tree", "id": "", "name": None}, "state": "off_by_default"}]}
        out, _ = self._set(Answer(200, state, False), active="off", path="lab/qc")
        steps = " ".join(out["next_steps"])
        assert "switch it on yourself" in steps and "active on" in steps and "cannot be switched on" not in steps
        assert "the tree itself" in out["summary"]

    def test_set_active_switched_off_at_the_whole_tree(self):
        off = self._state(on=False, reason="user_off", switchedOffAt="")
        out, _ = self._set(Answer(200, off, False), active="off", path="lab/qc")
        assert "you switched off the whole tree" in out["summary"]
        assert "path ''" in " ".join(out["next_steps"])

    def test_set_active_excluded_refusal_points_at_inclusion(self):
        routes = {("PUT", ACTIVATION): _refused(403, None, "This skill is excluded and cannot be switched on.")}
        out, _ = _run(server.skill_set_active, routes, tree_uuid=TREE, active="on", path="lab/qc")
        steps = " ".join(out["next_steps"])
        assert "skill_inclusion_list" in steps and "skill_scopes_list" not in steps


class TestScopesList:
    def test_scopes_list_says_who_can_delegate_and_is_usable_with_no_tree(self):
        body = {"scopes": [{"kind": "organization", "id": ORG, "name": "Core", "canDelegate": True},
                           {"kind": "group", "id": "4", "name": "Bench", "canDelegate": False}], "truncated": True}
        out, sent = _run(server.skill_scopes_list, {("GET", SCOPES): Answer(200, body, False)}, q=" co ")
        assert sent[0][2] == {"q": "co"}
        assert out["data"]["scopes"][0] == {"kind": "organization", "id": ORG, "name": "Core", "can_delegate": True}
        assert out["data"]["scopes"][1]["can_delegate"] is False and out["data"]["truncated"] is True
        assert "50" in out["summary"] and "Pass q" in " ".join(out["next_steps"])
        assert "skill_set_inclusion" in " ".join(out["next_steps"])

    def test_scopes_list_with_no_query_and_no_scopes(self):
        out, sent = _run(server.skill_scopes_list,
                         {("GET", SCOPES): Answer(200, {"scopes": [], "truncated": False}, False)})
        assert sent[0][2] is None and out["data"]["scopes"] == []

    def test_scopes_list_rejects_a_long_query(self):
        out, _ = _run(server.skill_scopes_list, {}, q="x" * 101)
        assert "error" in out


def test_a_lost_answer_is_reported_without_a_repeat_claim():
    routes = {("PUT", INCLUSION): RequestFailed("timeout", "Foundry Connect did not answer.", True)}
    out, _ = _run(server.skill_set_inclusion, routes, tree_uuid=TREE, path="lab/qc", state="excluded")
    assert out["status"] is None and "may have been made" in out["error"]
