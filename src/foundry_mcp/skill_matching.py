"""
Skill inclusion and activation: which skills a scope includes, excludes or
turns off by default, a person's own on/off switch, and the scopes an account
may decide for.

These are settings, not changes: setting the same value twice leaves the same
result, so none of them carries a change id and a lost answer is simply sent
again.

Tree editors and scope managers are people the owner side names. Adding one
who is already named, or removing one who is not, is answered 204 like the
first time, so these calls are also safe to send again.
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


# ---- Tree editors and scope managers -------------------------------------

MANAGED_KINDS = ("organization", "group")
EMAIL_MAX = 100


class _PeopleRefused(SkillRefused):
    """A refused editor or scope manager call. Its steps name the tool that shows the current state."""

    def __init__(self, cause: SkillRefused, subject: str, write: bool):
        super().__init__(cause.status, cause.reason, cause.details, cause.message)
        self.subject = subject
        self.write = write

    def next_steps(self) -> list:
        editor = self.subject == "editor"
        look = "skill_editors_list" if editor else "skill_scope_managers_list"
        if self.status is None:
            if self.write:
                return [f"Foundry Connect gave no answer. {look} shows whether it went through, and sending the "
                        "same call again is safe."]
            return ["Foundry Connect gave no answer. Try again."]
        if editor:
            if self.status == 409 and self.reason == "not_applicable":
                return ["Editors exist for organization and group trees only. A private tree is yours alone and a "
                        "public tree is changed by its managers. skills_catalog shows each tree's owner_kind."]
            if self.status == 404:
                return ["This account cannot read that tree. skills_catalog shows the trees it can."]
            if self.status == 403:
                return ["Only a tree manager sees or changes editors. skills_catalog shows can_manage for each tree."]
            if self.status == 400:
                return ["The person must be a member of the organization or group that owns the tree. "
                        "skill_editor_candidates searches the members who can be added."]
        else:
            if self.status == 404:
                return ["That organization or group is not a scope for this account: it may not exist, or be "
                        "inactive or system generated. skill_scopes_list shows the scopes this account may use."]
            if self.status == 403:
                return ["Only the owner side of an organization or group delegates: an organization admin, the "
                        "group owner or a site admin. skill_scopes_list shows can_delegate for each scope."]
            if self.status == 400:
                return ["The person must be a current member of that organization or group. "
                        "skill_scope_managers_list shows who already is a delegate."]
        return super().next_steps()


def _people_read(client, endpoint: str, subject: str, params: dict = None) -> dict:
    try:
        return _get(client, endpoint, params)
    except SkillRefused as e:
        raise _PeopleRefused(e, subject, False) from e


def _people_write(client, method: str, endpoint: str, subject: str) -> None:
    """PUT or DELETE one person. The server answers 204 for a repeat too, so a lost answer is sent again."""
    look = "skill_editors_list" if subject == "editor" else "skill_scope_managers_list"
    try:
        answer = send_request(client, method, endpoint, retry=True)
    except RequestFailed as e:
        message = e.message
        if e.may_have_arrived:
            message += f" The change may have been made: {look} shows it, and sending the same call again is safe."
        raise _PeopleRefused(SkillRefused(None, e.reason, None, message), subject, True) from e
    if 200 <= answer.status < 300:
        return
    reason, details, message = refusal_parts(answer, "This account may not do that.")
    raise _PeopleRefused(SkillRefused(answer.status, reason, details, message), subject, True)


def _email(email) -> str:
    text = email.strip().lower() if isinstance(email, str) else ""
    if not text or "@" not in text or len(text) > EMAIL_MAX:
        raise ValueError(f"email must be an email address of at most {EMAIL_MAX} characters.")
    return text


def _q(q) -> str:
    text = q.strip() if isinstance(q, str) else ""
    if len(text) > SCOPES_Q_MAX:
        raise ValueError(f"q must be at most {SCOPES_Q_MAX} characters.")
    return text


def _people(rows) -> list:
    return [{"user_id": r.get("userId"), "name": r.get("name"), "email": r.get("email"),
             "added_by": r.get("addedBy"), "date_added": r.get("dateAdded")}
            for r in rows or [] if isinstance(r, dict)]


def _one_person(rows, email: str, none_message: str) -> dict:
    """The single row whose email is exactly this one, ignoring case. Raises when there is none or several."""
    found = [r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("email"), str)
             and r["email"].strip().lower() == email and isinstance(r.get("userId"), int)]
    if not found:
        raise ValueError(none_message)
    if len(found) > 1:
        named = ", ".join(f"{r.get('name')} ({r['email']})" for r in found)
        raise ValueError(f"More than one member has the email {email}: {named}. Nothing was sent. Ask the "
                         "owner's administrator which account is meant.")
    return found[0]


def _managed(kind, scope_id) -> tuple:
    """(kind, id as it goes in the path) of an organization or group scope."""
    text = kind.strip() if isinstance(kind, str) else ""
    if text not in MANAGED_KINDS:
        raise ValueError(f"scope_kind must be one of {', '.join(MANAGED_KINDS)}.")
    scope = _scope(text, scope_id)
    return text, scope["organizationId"] if text == "organization" else str(scope["groupId"])


_EDITOR_RULE = ("A tree editor never decides what the members of a group see: only the group owner, an "
                "organization admin and their delegates set scope rows with skill_set_inclusion.")


def skill_editors_list(client, tree_uuid) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    editors = _people(_people_read(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editors", "editor").get("editors"))
    steps = ["Add one with skill_editor_add and remove one with skill_editor_remove, both by email.", _EDITOR_RULE]
    return envelope(summary=f"{len(editors)} editor(s) can change skills in this tree.",
                    data={"tree_uuid": tree_uuid, "editors": editors}, next_steps=steps)


def skill_editor_candidates(client, tree_uuid, q="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    text = _q(q)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editor-candidates", "editor",
                            {"q": text} if text else None)
    people = [{"user_id": r.get("userId"), "name": r.get("name"), "email": r.get("email")}
              for r in response.get("candidates") or [] if isinstance(r, dict)]
    steps = ["At most 20 are listed: pass q, a part of a name or email, to narrow them."]
    if people:
        steps.insert(0, "Make one an editor with skill_editor_add and their email.")
    return envelope(summary=f"{len(people)} member(s) of the tree's owner can be added as editors.",
                    data={"tree_uuid": tree_uuid, "candidates": people}, next_steps=steps)


def skill_editor_add(client, tree_uuid, email) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    email = _email(email)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editor-candidates", "editor", {"q": email})
    person = _one_person(response.get("candidates"), email,
                         f"No member of the tree's owner with the email {email} can be added. Editors are named "
                         "among the owner's members, and someone who is already an editor is not offered again. "
                         "skill_editors_list shows the current editors and skill_editor_candidates searches the "
                         "members.")
    _people_write(client, "PUT", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editors/{person['userId']}", "editor")
    data = {"tree_uuid": tree_uuid, "user_id": person["userId"], "name": person.get("name"), "email": person["email"]}
    return envelope(summary=f"{person.get('name')} ({person['email']}) is now an editor of this tree.", data=data,
                    next_steps=["skill_editors_list shows the editors now.", _EDITOR_RULE])


def skill_editor_remove(client, tree_uuid, email) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    email = _email(email)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editors", "editor")
    person = _one_person(response.get("editors"), email,
                         f"{email} is not an editor of this tree, so there is nothing to remove. "
                         "skill_editors_list shows the editors.")
    _people_write(client, "DELETE", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/editors/{person['userId']}", "editor")
    data = {"tree_uuid": tree_uuid, "user_id": person["userId"], "name": person.get("name"), "email": person["email"]}
    return envelope(summary=f"{person.get('name')} ({person['email']}) is no longer an editor of this tree.",
                    data=data, next_steps=["skill_editors_list shows the editors now."])


def skill_scope_managers_list(client, scope_kind, scope_id) -> dict:
    kind, ident = _managed(scope_kind, scope_id)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/scopes/{kind}/{ident}/managers", "scope")
    managers = _people(response.get("managers"))
    steps = ["Name one with skill_scope_manager_add and remove one with skill_scope_manager_remove, both by email. "
             "A delegate sets skill inclusion for the scope with skill_set_inclusion but cannot delegate to others.",
             "Only current members are listed: someone who left the scope no longer appears."]
    return envelope(summary=f"{len(managers)} delegate(s) may set skill inclusion for this {kind}.",
                    data={"scope_kind": kind, "scope_id": ident, "managers": managers}, next_steps=steps)


def skill_scope_manager_add(client, scope_kind, scope_id, email) -> dict:
    kind, ident = _managed(scope_kind, scope_id)
    email = _email(email)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/scopes/{kind}/{ident}/candidates", "scope", {"q": email})
    person = _one_person(response.get("candidates"), email,
                         f"No member of this {kind} with the email {email} can be made a delegate. Delegates are "
                         "named among the members, and someone who already is one is not offered again. "
                         "skill_scope_managers_list shows the current delegates.")
    _people_write(client, "PUT", f"{SKILLS_ENDPOINT}/scopes/{kind}/{ident}/managers/{person['userId']}", "scope")
    data = {"scope_kind": kind, "scope_id": ident, "user_id": person["userId"], "name": person.get("name"),
            "email": person["email"]}
    return envelope(summary=f"{person.get('name')} ({person['email']}) may now set skill inclusion for this "
                            f"{kind} (skill_set_inclusion).",
                    data=data, next_steps=["skill_scope_managers_list shows the delegates now."])


def skill_scope_manager_remove(client, scope_kind, scope_id, email) -> dict:
    kind, ident = _managed(scope_kind, scope_id)
    email = _email(email)
    response = _people_read(client, f"{SKILLS_ENDPOINT}/scopes/{kind}/{ident}/managers", "scope")
    person = _one_person(response.get("managers"), email,
                         f"{email} is not a delegate of this {kind}, so there is nothing to remove. "
                         "skill_scope_managers_list shows the delegates.")
    _people_write(client, "DELETE", f"{SKILLS_ENDPOINT}/scopes/{kind}/{ident}/managers/{person['userId']}", "scope")
    data = {"scope_kind": kind, "scope_id": ident, "user_id": person["userId"], "name": person.get("name"),
            "email": person["email"]}
    return envelope(summary=f"{person.get('name')} ({person['email']}) no longer sets skill inclusion for this {kind}.",
                    data=data, next_steps=["skill_scope_managers_list shows the delegates now."])
