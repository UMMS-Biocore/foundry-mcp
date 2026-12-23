"""
Skill inclusion and activation: which skills a scope includes, excludes or
turns off by default, a person's own on/off switch, and the scopes an account
may decide for.

These are settings, not changes: setting the same value twice leaves the same
result, so none of them carries a change id and a lost answer is simply sent
again.
"""

from .client import RequestFailed, send_request
from .skills import SKILLS_ENDPOINT, SkillRefused, _get, _skill_path, _uuid, refusal_parts
from .utils import envelope

SCOPE_KINDS = ("tree", "organization", "group")
STATES = ("included", "excluded", "off_by_default")
ACTIVE_WORDS = {"on": True, "off": False, "reset": None}
SCOPES_MAX = 50
SCOPES_Q_MAX = 100


_CHECK = {"inclusion": "look with skill_inclusion_list",
          "active": "send skill_set_active again with the same arguments, which answers the state it leaves"}


class _SetRefused(SkillRefused):
    """A refused setting. Its steps name the right the refusal is about."""

    def __init__(self, cause: SkillRefused, action: str):
        super().__init__(cause.status, cause.reason, cause.details, cause.message)
        self.action = action

    def next_steps(self) -> list:
        if self.action == "inclusion":
            if self.status == 403:
                return ["Only someone who may decide for that scope can set it: a tree manager for the tree scope, "
                        "the owner side of an organization or group for theirs. skill_scopes_list shows the "
                        "organizations and groups this account may use."]
            if self.status == 404:
                return ["Either the tree or the scope is not known to this account. skill_inclusion_list shows the "
                        "tree's current decisions (and fails the same way for a tree this account cannot read), "
                        "and skill_scopes_list shows the scopes this account may use."]
            if self.status == 400:
                return ["Use a path that is a skill or folder of the tree (skills_browse lists them), or an empty "
                        "path for the whole tree. skill_inclusion_list shows the current decisions."]
        else:
            if self.status == 403:
                return ["A skill that a scope excluded cannot be switched on by a person. skill_inclusion_list "
                        "shows which decision excludes it, and whoever decides for that scope can change it."]
            if self.status == 404:
                return ["This account cannot read that tree. skills_catalog shows the trees it can."]
            if self.status == 400:
                return ["Use a path that is a skill or folder of the tree (skills_browse lists them). If an "
                        "enclosing folder is switched off, switch that folder on first."]
        if self.status is None:
            return [f"Foundry Connect gave no answer. {_CHECK[self.action].capitalize()}, then try again."]
        return super().next_steps()


def _put(client, endpoint: str, body: dict, action: str) -> dict:
    """PUT one setting. Safe to send again. Answers the body (empty for a 204), or raises SkillRefused."""
    try:
        answer = send_request(client, "PUT", endpoint, data=body, retry=True)
    except RequestFailed as e:
        message = e.message
        if e.may_have_arrived:
            message += f" The setting may have been made: {_CHECK[action]} before trying again."
        raise _SetRefused(SkillRefused(None, e.reason, None, message), action) from e
    if 200 <= answer.status < 300:
        return answer.body if isinstance(answer.body, dict) else {}
    reason, details, message = refusal_parts(answer, "This account may not set that.")
    raise _SetRefused(SkillRefused(answer.status, reason, details, message), action)


def _scope(kind, scope_id) -> dict:
    kind = kind.strip() if isinstance(kind, str) else ""
    if kind not in SCOPE_KINDS:
        raise ValueError(f"scope_kind must be one of {', '.join(SCOPE_KINDS)}.")
    text = scope_id.strip() if isinstance(scope_id, str) else ("" if scope_id is None else str(scope_id))
    if kind == "tree":
        if text:
            raise ValueError("The tree scope has no scope_id: leave it blank.")
        return {"kind": "tree"}
    if kind == "organization":
        return {"kind": kind, "organizationId": _uuid(text, "scope_id")}
    if not (text.isascii() and text.isdigit()) or int(text) < 1:
        raise ValueError("scope_id of a group must be the id skill_scopes_list answered for it.")
    return {"kind": kind, "groupId": int(text)}


def _scope_label(kind, name) -> str:
    if kind == "tree":
        return "the tree itself"
    return f"the {kind} {name}" if name else f"an unnamed {kind}"


def _blocker(b: dict) -> dict:
    scope = b.get("scope") if isinstance(b.get("scope"), dict) else {}
    return {"path": b.get("path"), "scope_kind": scope.get("kind"), "scope_id": scope.get("id"),
            "scope_name": scope.get("name"), "state": b.get("state")}


def skill_inclusion_list(client, tree_uuid) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    response = _get(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/inclusion")
    rows = []
    for r in response.get("rows") or []:
        if not isinstance(r, dict):
            continue
        scope = r.get("scope") if isinstance(r.get("scope"), dict) else {}
        set_by = r.get("setBy") if isinstance(r.get("setBy"), dict) else {}
        rows.append({"path": r.get("path"), "scope_kind": scope.get("kind"), "scope_id": scope.get("id"),
                     "scope_name": scope.get("name"), "state": r.get("state"), "set_by": set_by.get("name"),
                     "date_set": r.get("dateSet"), "orphaned": bool(r.get("orphaned")),
                     "can_change": bool(r.get("canChange"))})
    orphans = sum(1 for r in rows if r["orphaned"])
    summary = f"{len(rows)} inclusion decision(s) apply to you on this tree."
    steps = []
    if orphans:
        summary += (f" {orphans} orphaned: no skill or folder is at that path any more, so the decision does "
                    "nothing.")
        steps.append("Clear an orphaned decision with skill_set_inclusion, the same path and scope, and state "
                     "included.")
    if any(r["can_change"] and not r["orphaned"] for r in rows):
        steps.append("Change a decision you may change with skill_set_inclusion. can_change false means a decision "
                     "belongs to a scope you may not decide for.")
    return envelope(summary=summary, data={"rows": rows}, next_steps=steps)


def skill_set_inclusion(client, tree_uuid, path, state, scope_kind="tree", scope_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    path = _skill_path(path, "path", allow_root=True)
    state = state.strip() if isinstance(state, str) else ""
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}. included removes the decision.")
    scope = _scope(scope_kind, scope_id)
    _put(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/inclusion",
         {"path": path, "scope": scope, "state": state}, "inclusion")
    where = f"'{path}'" if path else "the whole tree"
    label = ("the tree itself" if scope["kind"] == "tree"
             else f"the {scope['kind']} (id {scope.get('organizationId') or scope.get('groupId')})")
    if state == "included":
        summary = (f"{where.capitalize()} is included for {label} again: any decision there is gone, "
                   "including one left at a path that no longer exists.")
    else:
        summary = f"Set {where} to {state} for {label}."
    data = {"tree_uuid": tree_uuid, "path": path, "scope_kind": scope["kind"], "state": state}
    return envelope(summary=summary, data=data,
                    next_steps=["skill_inclusion_list shows the decisions that apply now."])


def skill_set_active(client, tree_uuid, active, path="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    word = active.strip().lower() if isinstance(active, str) else ""
    if word not in ACTIVE_WORDS:
        raise ValueError("active must be on, off or reset. reset removes your own switch.")
    path = _skill_path(path, "path", allow_root=True)
    state = _put(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/activation",
                 {"path": path, "active": ACTIVE_WORDS[word]}, "active")
    blockers = [_blocker(b) for b in state.get("blockers") or [] if isinstance(b, dict)]
    data = {"on": bool(state.get("on")), "reason": state.get("reason"),
            "user_can_switch_on": bool(state.get("userCanSwitchOn")), "blockers": blockers}
    if isinstance(state.get("switchedOffAt"), str):
        data["switched_off_at"] = state["switchedOffAt"]
    where = f"'{path}'" if path else "the whole tree"
    steps = []
    if data["on"]:
        summary = f"{where.capitalize()} is on for you."
    elif blockers:
        first = blockers[0]
        summary = (f"{where.capitalize()} is off for you: {first['state']} at '{first['path']}' for "
                   f"{_scope_label(first['scope_kind'], first['scope_name'])}.")
        if len(blockers) > 1:
            summary += f" {len(blockers) - 1} more decision(s) keep it off."
        if state.get("reason") == "off_by_default":
            steps.append("You can switch it on yourself with skill_set_active and active on. Whoever decides for "
                         "that scope can also change it with skill_set_inclusion.")
        else:
            steps.append("skill_inclusion_list shows every decision. Excluded cannot be switched on by a person: "
                         "whoever decides for that scope changes it with skill_set_inclusion.")
    elif data.get("switched_off_at") is not None:
        at = f"'{data['switched_off_at']}'" if data["switched_off_at"] else "the whole tree"
        summary = f"{where.capitalize()} is off for you, because you switched off {at}."
        steps.append(f"Switch it on again with skill_set_active, active on, and path "
                     f"'{data['switched_off_at']}'.")
    else:
        summary = f"{where.capitalize()} is off for you."
    return envelope(summary=summary, data=data, next_steps=steps)


def skill_scopes_list(client, q="") -> dict:
    text = q.strip() if isinstance(q, str) else ""
    if len(text) > SCOPES_Q_MAX:
        raise ValueError(f"q must be at most {SCOPES_Q_MAX} characters.")
    response = _get(client, f"{SKILLS_ENDPOINT}/scopes", params={"q": text} if text else None)
    scopes = [{"kind": s.get("kind"), "id": s.get("id"), "name": s.get("name"),
               "can_delegate": bool(s.get("canDelegate"))} for s in response.get("scopes") or []
              if isinstance(s, dict)]
    truncated = bool(response.get("truncated"))
    summary = f"{len(scopes)} organization(s) and group(s) you may set inclusion for."
    steps = []
    if scopes:
        steps.append("Pass a scope's kind as scope_kind and its id as scope_id to skill_set_inclusion. The tree "
                     "itself needs no id. can_delegate true means you are on its owner side and may hand the scope "
                     "to a member.")
    if truncated:
        summary += f" Only the first {SCOPES_MAX} are shown."
        steps.append("Pass q, a part of the name, to narrow the list.")
    return envelope(summary=summary, data={"scopes": scopes, "truncated": truncated}, next_steps=steps)
