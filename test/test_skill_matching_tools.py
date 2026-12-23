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


EDITORS = f"{BASE}/trees/{TREE}/editors"
EDITOR_CANDIDATES = f"{BASE}/trees/{TREE}/editor-candidates"
ORG_MANAGERS = f"{BASE}/scopes/organization/{ORG}/managers"
ORG_CANDIDATES = f"{BASE}/scopes/organization/{ORG}/candidates"
GROUP_MANAGERS = f"{BASE}/scopes/group/4/managers"
GROUP_CANDIDATES = f"{BASE}/scopes/group/4/candidates"
NOT_APPLICABLE = _refused(409, "not_applicable", "Private and public skill trees have no editors.")


def _person(user_id, name, email):
    return {"userId": user_id, "name": name, "email": email, "addedBy": 1, "dateAdded": "2026-12-01T10:00:00.000Z"}


MEMBERS = {"candidates": [{"userId": 7, "name": "Ada Byron", "email": "ada@example.org"},
                          {"userId": 8, "name": "Adam Smith", "email": "adam@example.org"}]}


class TestTreeEditors:
    def test_editors_list_shows_name_and_email_to_managers(self):
        body = {"editors": [_person(7, "Ada Byron", "ada@example.org")]}
        out, sent = _run(server.skill_editors_list, {("GET", EDITORS): Answer(200, body, False)}, tree_uuid=TREE)
        assert out["data"]["editors"] == [{"user_id": 7, "name": "Ada Byron", "email": "ada@example.org",
                                           "added_by": 1, "date_added": "2026-12-01T10:00:00.000Z"}]
        assert out["summary"] == "1 editor(s) can change skills in this tree."
        steps = " ".join(out["next_steps"])
        assert "skill_editor_add" in steps and "skill_editor_remove" in steps
        assert "never decides what the members" in steps and "skill_set_inclusion" in steps
        assert sent[0][0] == "GET" and sent[0][4] is True

    def test_editors_list_with_no_editors(self):
        out, _ = _run(server.skill_editors_list, {("GET", EDITORS): Answer(200, {"editors": []}, False)},
                      tree_uuid=TREE)
        assert out["summary"] == "0 editor(s) can change skills in this tree."
        assert "skill_editor_add" in " ".join(out["next_steps"])

    def test_editor_candidates_pass_the_query(self):
        out, sent = _run(server.skill_editor_candidates, {("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False)},
                         tree_uuid=TREE, q=" ad ")
        assert sent[0][2] == {"q": "ad"}
        assert out["data"]["candidates"][0] == {"user_id": 7, "name": "Ada Byron", "email": "ada@example.org"}
        assert out["summary"] == "2 member(s) of the tree's owner can be added as editors."
        assert "skill_editor_add" in " ".join(out["next_steps"])

    def test_editor_candidates_reject_a_long_query(self):
        out, _ = _run(server.skill_editor_candidates, {}, tree_uuid=TREE, q="x" * 101)
        assert out["error"] == "q must be at most 100 characters."

    def test_editor_add_resolves_the_email_among_candidates(self):
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False), ("PUT", f"{EDITORS}/7"): Answer(204, None, False)}
        out, sent = _run(server.skill_editor_add, routes, tree_uuid=TREE, email=" ADA@Example.org ")
        assert [(m, e) for m, e, *_ in sent] == [("GET", EDITOR_CANDIDATES), ("PUT", f"{EDITORS}/7")]
        assert sent[0][2] == {"q": "ada@example.org"}
        assert sent[1][3] is None and sent[1][4] is True
        assert out["data"] == {"tree_uuid": TREE, "user_id": 7, "name": "Ada Byron", "email": "ada@example.org",
                               "changed": True}
        assert out["summary"] == "Ada Byron (ada@example.org) is now an editor of this tree."
        steps = " ".join(out["next_steps"])
        assert "never decides what the members" in steps and "skill_editors_list" in steps

    def test_editor_add_with_no_match_says_people_are_named_among_the_owners_members(self):
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False), ("GET", EDITORS): Answer(200, {"editors": []}, False)}
        out, sent = _run(server.skill_editor_add, routes, tree_uuid=TREE, email="nobody@example.org")
        assert [m for m, *_ in sent] == ["GET", "GET"]
        assert out["error"] == ("No member of the tree's owner with the email nobody@example.org can be added. "
                                "Editors are named among the owner's members. skill_editors_list shows the "
                                "current editors and skill_editor_candidates searches the members.")

    def test_a_full_candidate_list_says_a_match_may_be_hidden(self):
        full = {"candidates": [{"userId": 100 + i, "name": f"P{i}", "email": f"p{i}@example.org"} for i in range(20)]}
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, full, False), ("GET", EDITORS): Answer(200, {"editors": []}, False)}
        out, _ = _run(server.skill_editor_add, routes, tree_uuid=TREE, email="nobody@example.org")
        assert out["error"].endswith("This search lists at most 20 members, so a match may be hidden: ask the user "
                                     "for the email exactly as it is spelled.")

    def test_a_repeated_editor_add_after_a_lost_answer_is_a_success(self):
        holders = {"editors": [_person(7, "Ada Byron", "ada@example.org")]}
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, {"candidates": []}, False), ("GET", EDITORS): Answer(200, holders, False)}
        out, sent = _run(server.skill_editor_add, routes, tree_uuid=TREE, email="ada@example.org")
        assert "error" not in out and [m for m, *_ in sent] == ["GET", "GET"]
        assert out["summary"] == "Ada Byron (ada@example.org) already is an editor of this tree. Nothing changed."
        assert out["data"]["changed"] is False and out["data"]["user_id"] == 7

    def test_editor_add_with_two_matches_lists_them_and_sends_nothing(self):
        twice = {"candidates": [{"userId": 7, "name": "Ada Byron", "email": "ada@example.org"},
                                {"userId": 9, "name": "Ada B.", "email": "ADA@example.org"}]}
        out, sent = _run(server.skill_editor_add, {("GET", EDITOR_CANDIDATES): Answer(200, twice, False)},
                         tree_uuid=TREE, email="ada@example.org")
        assert len(sent) == 1
        assert out["error"] == ("More than one member has the email ada@example.org: Ada Byron (ada@example.org), "
                                "Ada B. (ADA@example.org). Nothing was sent. Ask the owner's administrator which "
                                "account is meant.")

    @pytest.mark.parametrize("email", ["", "ada", "x" * 101])
    def test_editor_add_rejects_a_bad_email(self, email):
        out, sent = _run(server.skill_editor_add, {}, tree_uuid=TREE, email=email)
        assert out["error"] == "email must be an email address of at most 100 characters."
        assert sent == []

    def test_editor_remove_resolves_among_current_editors(self):
        body = {"editors": [_person(7, "Ada Byron", "ada@example.org"), _person(8, "Adam Smith", "adam@example.org")]}
        routes = {("GET", EDITORS): Answer(200, body, False), ("DELETE", f"{EDITORS}/8"): Answer(204, None, False)}
        out, sent = _run(server.skill_editor_remove, routes, tree_uuid=TREE, email="Adam@example.org")
        assert [(m, e) for m, e, *_ in sent] == [("GET", EDITORS), ("DELETE", f"{EDITORS}/8")]
        assert sent[1][4] is True
        assert out["summary"] == "Adam Smith (adam@example.org) is no longer an editor of this tree."
        assert out["data"]["user_id"] == 8

    def test_a_repeated_editor_remove_after_a_lost_answer_is_a_success(self):
        routes = {("GET", EDITORS): Answer(200, {"editors": []}, False),
                  ("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False)}
        out, sent = _run(server.skill_editor_remove, routes, tree_uuid=TREE, email="ada@example.org")
        assert [m for m, *_ in sent] == ["GET", "GET"]
        assert out["summary"] == "Ada Byron (ada@example.org) is not an editor of this tree, so there is nothing to remove."
        assert out["data"]["changed"] is False

    def test_editor_remove_of_an_email_nobody_has_stays_an_error(self):
        routes = {("GET", EDITORS): Answer(200, {"editors": []}, False),
                  ("GET", EDITOR_CANDIDATES): Answer(200, {"candidates": []}, False)}
        out, _ = _run(server.skill_editor_remove, routes, tree_uuid=TREE, email="nobody@example.org")
        assert out["error"] == ("No editor and no member of the tree's owner has the email nobody@example.org, so "
                                "there is nothing to remove. skill_editors_list shows the editors.")

    @pytest.mark.parametrize("tool,args", [("skill_editors_list", {}), ("skill_editor_candidates", {}),
                                           ("skill_editor_add", {"email": "ada@example.org"}),
                                           ("skill_editor_remove", {"email": "ada@example.org"})])
    def test_editor_tools_on_a_private_tree_say_not_applicable(self, tool, args):
        routes = {("GET", EDITORS): NOT_APPLICABLE, ("GET", EDITOR_CANDIDATES): NOT_APPLICABLE}
        out, _ = _run(getattr(server, tool), routes, tree_uuid=TREE, **args)
        assert out["status"] == 409 and out["reason"] == "not_applicable"
        assert out["error"] == "Private and public skill trees have no editors."
        assert out["next_steps"] == ["Editors exist for organization and group trees only. A private tree is yours "
                                     "alone and a public tree is changed by its managers. skills_catalog shows each "
                                     "tree's owner_kind."]

    def test_editor_refusals_name_the_next_tool(self):
        out, _ = _run(server.skill_editors_list, {("GET", EDITORS): _refused(403)}, tree_uuid=TREE)
        assert out["next_steps"] == ["Only a tree manager sees or changes editors. skills_catalog shows can_manage "
                                     "for each tree."]
        out, _ = _run(server.skill_editors_list, {("GET", EDITORS): _refused(404)}, tree_uuid=TREE)
        assert out["next_steps"] == ["This account cannot read that tree. skills_catalog shows the trees it can."]
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False),
                  ("PUT", f"{EDITORS}/7"): _refused(400, None, "An editor must be a member of the tree's owner.")}
        out, _ = _run(server.skill_editor_add, routes, tree_uuid=TREE, email="ada@example.org")
        assert out["next_steps"] == ["The person must be a member of the organization or group that owns the tree. "
                                     "skill_editor_candidates searches the members who can be added."]

    def test_a_lost_editor_change_says_how_to_check_and_that_a_repeat_is_safe(self):
        lost = RequestFailed("timeout", "Foundry Connect did not answer.", True)
        routes = {("GET", EDITOR_CANDIDATES): Answer(200, MEMBERS, False), ("PUT", f"{EDITORS}/7"): lost}
        out, _ = _run(server.skill_editor_add, routes, tree_uuid=TREE, email="ada@example.org")
        assert out["status"] is None
        assert out["error"] == ("Foundry Connect did not answer. The change may have been made: skill_editors_list "
                                "shows it, and sending the same call again is safe.")
        assert out["next_steps"] == ["Foundry Connect gave no answer. skill_editors_list shows whether it went "
                                     "through, and sending the same call again is safe."]


class TestScopeManagers:
    def test_scope_managers_list_shows_name_and_email(self):
        body = {"managers": [_person(7, "Ada Byron", "ada@example.org")]}
        out, _ = _run(server.skill_scope_managers_list, {("GET", ORG_MANAGERS): Answer(200, body, False)},
                      scope_kind="organization", scope_id=ORG)
        assert out["data"]["managers"][0]["email"] == "ada@example.org"
        assert out["summary"] == "1 delegate(s) may set skill inclusion for this organization."
        steps = " ".join(out["next_steps"])
        assert "skill_scope_manager_add" in steps and "skill_scope_manager_remove" in steps

    @pytest.mark.parametrize("kind,scope_id,managers,candidates",
                             [("organization", ORG, ORG_MANAGERS, ORG_CANDIDATES), ("group", "4", GROUP_MANAGERS, GROUP_CANDIDATES)])
    def test_scope_manager_add_uses_the_scope_candidates(self, kind, scope_id, managers, candidates):
        routes = {("GET", candidates): Answer(200, MEMBERS, False), ("PUT", f"{managers}/7"): Answer(204, None, False)}
        out, sent = _run(server.skill_scope_manager_add, routes, scope_kind=kind, scope_id=scope_id,
                         email="Ada@example.org")
        assert [(m, e) for m, e, *_ in sent] == [("GET", candidates), ("PUT", f"{managers}/7")]
        assert sent[0][2] == {"q": "ada@example.org"} and sent[1][4] is True
        assert out["summary"] == (f"Ada Byron (ada@example.org) may now set skill inclusion for this {kind} "
                                  "(skill_set_inclusion).")

    @pytest.mark.parametrize("kind,scope_id,managers", [("organization", ORG, ORG_MANAGERS), ("group", "4", GROUP_MANAGERS)])
    def test_scope_manager_remove_resolves_among_current_managers(self, kind, scope_id, managers):
        body = {"managers": [_person(7, "Ada Byron", "ada@example.org")]}
        routes = {("GET", managers): Answer(200, body, False), ("DELETE", f"{managers}/7"): Answer(204, None, False)}
        out, sent = _run(server.skill_scope_manager_remove, routes, scope_kind=kind, scope_id=scope_id,
                         email="ada@example.org")
        assert sent[1][0] == "DELETE" and sent[1][4] is True
        assert out["summary"] == f"Ada Byron (ada@example.org) no longer sets skill inclusion for this {kind}."

    def test_scope_manager_add_with_no_match_names_the_members_rule(self):
        routes = {("GET", GROUP_CANDIDATES): Answer(200, MEMBERS, False),
                  ("GET", GROUP_MANAGERS): Answer(200, {"managers": []}, False)}
        out, _ = _run(server.skill_scope_manager_add, routes, scope_kind="group", scope_id="4",
                      email="nobody@example.org")
        assert out["error"] == ("No member of this group with the email nobody@example.org can be made a "
                                "delegate. Delegates are named among the members. skill_scope_managers_list shows "
                                "the current delegates.")

    def test_a_repeated_scope_manager_add_is_a_success(self):
        holders = {"managers": [_person(7, "Ada Byron", "ada@example.org")]}
        routes = {("GET", ORG_CANDIDATES): Answer(200, {"candidates": []}, False),
                  ("GET", ORG_MANAGERS): Answer(200, holders, False)}
        out, _ = _run(server.skill_scope_manager_add, routes, scope_kind="organization", scope_id=ORG,
                      email="ada@example.org")
        assert out["summary"] == "Ada Byron (ada@example.org) already is a delegate of this organization. Nothing changed."
        assert out["data"]["changed"] is False

    def test_a_repeated_scope_manager_remove_is_a_success(self):
        routes = {("GET", ORG_MANAGERS): Answer(200, {"managers": []}, False),
                  ("GET", ORG_CANDIDATES): Answer(200, MEMBERS, False)}
        out, sent = _run(server.skill_scope_manager_remove, routes, scope_kind="organization", scope_id=ORG,
                         email="ada@example.org")
        assert [m for m, *_ in sent] == ["GET", "GET"]
        assert out["summary"] == ("Ada Byron (ada@example.org) is not a delegate of this organization, so there is "
                                  "nothing to remove.")
        assert out["data"]["changed"] is False

    def test_a_removal_of_someone_outside_the_scope_documents_the_limit(self):
        routes = {("GET", ORG_MANAGERS): Answer(200, {"managers": []}, False),
                  ("GET", ORG_CANDIDATES): Answer(200, {"candidates": []}, False)}
        out, _ = _run(server.skill_scope_manager_remove, routes, scope_kind="organization", scope_id=ORG,
                      email="gone@example.org")
        assert out["error"] == ("No delegate and no member of this organization has the email gone@example.org, so "
                                "there is nothing to remove. skill_scope_managers_list shows the delegates. A "
                                "delegate who left the organization or was deactivated no longer appears and holds "
                                "no rights while outside it. An administrator can remove that row in the web app.")

    @pytest.mark.parametrize("tool,extra", [("skill_scope_managers_list", {}),
                                            ("skill_scope_manager_add", {"email": "ada@example.org"}),
                                            ("skill_scope_manager_remove", {"email": "ada@example.org"})])
    def test_a_bad_scope_kind_raises(self, tool, extra):
        for kind in ("tree", "team", ""):
            out, sent = _run(getattr(server, tool), {}, scope_kind=kind, scope_id=ORG, **extra)
            assert out["error"] == "scope_kind must be one of organization, group."
            assert sent == []

    def test_a_bad_scope_id_raises(self):
        out, _ = _run(server.skill_scope_managers_list, {}, scope_kind="group", scope_id="x")
        assert out["error"] == "scope_id of a group must be the id skill_scopes_list answered for it."
        out, _ = _run(server.skill_scope_manager_add, {}, scope_kind="organization", scope_id="x",
                      email="ada@example.org")
        assert "scope_id" in out["error"]

    def test_scope_refusals_name_the_next_tool(self):
        out, _ = _run(server.skill_scope_managers_list, {("GET", ORG_MANAGERS): _refused(403)},
                      scope_kind="organization", scope_id=ORG)
        assert out["next_steps"] == ["Only the owner side of an organization or group delegates: an organization "
                                     "admin, the group owner or a site admin. skill_scopes_list shows can_delegate "
                                     "for each scope."]
        out, _ = _run(server.skill_scope_managers_list, {("GET", ORG_MANAGERS): _refused(404)},
                      scope_kind="organization", scope_id=ORG)
        assert out["next_steps"] == ["That organization or group is not a scope for this account: it may not exist, "
                                     "or be inactive or system generated. skill_scopes_list shows the scopes this "
                                     "account may use."]

    def test_a_lost_scope_manager_change_says_how_to_check(self):
        lost = RequestFailed("timeout", "Foundry Connect did not answer.", True)
        body = {"managers": [_person(7, "Ada Byron", "ada@example.org")]}
        routes = {("GET", ORG_MANAGERS): Answer(200, body, False), ("DELETE", f"{ORG_MANAGERS}/7"): lost}
        out, _ = _run(server.skill_scope_manager_remove, routes, scope_kind="organization", scope_id=ORG,
                      email="ada@example.org")
        assert out["error"] == ("Foundry Connect did not answer. The change may have been made: "
                                "skill_scope_managers_list shows it, and sending the same call again is safe.")


class TestRefusalsOfTheWritePaths:
    def test_the_group_scope_400_names_the_members_rule(self):
        routes = {("GET", GROUP_CANDIDATES): Answer(200, MEMBERS, False),
                  ("PUT", f"{GROUP_MANAGERS}/7"): _refused(400, None, "A scope manager must be a member of the scope.")}
        out, _ = _run(server.skill_scope_manager_add, routes, scope_kind="group", scope_id="4", email="ada@example.org")
        assert out["status"] == 400
        assert out["next_steps"] == ["The person must be a current member of that organization or group. "
                                     "skill_scope_managers_list shows who already is a delegate."]

    @pytest.mark.parametrize("status,step", [
        (403, "Only a tree manager sees or changes editors. skills_catalog shows can_manage for each tree."),
        (404, "This account cannot read that tree. skills_catalog shows the trees it can.")])
    def test_editor_add_and_remove_refusals(self, status, step):
        out, _ = _run(server.skill_editor_add, {("GET", EDITOR_CANDIDATES): _refused(status)}, tree_uuid=TREE,
                      email="ada@example.org")
        assert out["status"] == status and out["next_steps"] == [step]
        out, _ = _run(server.skill_editor_remove, {("GET", EDITORS): _refused(status)}, tree_uuid=TREE,
                      email="ada@example.org")
        assert out["status"] == status and out["next_steps"] == [step]
        routes = {("GET", EDITORS): Answer(200, {"editors": [_person(7, "Ada Byron", "ada@example.org")]}, False),
                  ("DELETE", f"{EDITORS}/7"): _refused(status)}
        out, _ = _run(server.skill_editor_remove, routes, tree_uuid=TREE, email="ada@example.org")
        assert out["status"] == status and out["next_steps"] == [step]

    @pytest.mark.parametrize("status,step", [
        (403, "Only the owner side of an organization or group delegates: an organization admin, the group owner "
              "or a site admin. skill_scopes_list shows can_delegate for each scope."),
        (404, "That organization or group is not a scope for this account: it may not exist, or be inactive or "
              "system generated. skill_scopes_list shows the scopes this account may use.")])
    def test_scope_manager_add_and_remove_refusals(self, status, step):
        out, _ = _run(server.skill_scope_manager_add, {("GET", ORG_CANDIDATES): _refused(status)},
                      scope_kind="organization", scope_id=ORG, email="ada@example.org")
        assert out["status"] == status and out["next_steps"] == [step]
        out, _ = _run(server.skill_scope_manager_remove, {("GET", ORG_MANAGERS): _refused(status)},
                      scope_kind="organization", scope_id=ORG, email="ada@example.org")
        assert out["status"] == status and out["next_steps"] == [step]


@pytest.mark.parametrize("email", ["ada @example.org", "ada@exa\tmple.org", "ada@example.org\nx", "ada@exa\x00mple.org"])
def test_an_email_with_whitespace_or_control_characters_is_rejected(email):
    for tool, args in ((server.skill_editor_add, {"tree_uuid": TREE}),
                       (server.skill_scope_manager_remove, {"scope_kind": "group", "scope_id": "4"})):
        out, sent = _run(tool, {}, email=email, **args)
        assert out["error"] == "email must be an email address of at most 100 characters." and sent == []


def test_a_failed_people_call_logs_no_email(caplog):
    caplog.set_level("ERROR")
    _run(server.skill_editor_add, {("GET", EDITOR_CANDIDATES): _refused(403, "denied", "Nope for ada@example.org.")},
         tree_uuid=TREE, email="ada@example.org")
    _run(server.skill_scope_manager_add, {}, scope_kind="group", scope_id="4", email="bad address@example.org")
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "ada@example.org" not in text and "bad address" not in text
    assert "_PeopleRefused status=403 reason=denied" in text and "ValueError" in text
