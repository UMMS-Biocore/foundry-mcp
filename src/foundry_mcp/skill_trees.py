"""
Skill trees: make one, change its title, description and tags, delete and
restore it, list the deleted ones, and find the owners a tree may be made for.

A tree update is a change like the ones in skill_writes.py: it carries a change
id, so an answer that was lost is sent again with the same id and never lands
twice, and it names the commit it was read at, so a tree that moved on is
refused. The slug of a tree is permanent and is not a parameter of any tool.
"""

import re

from .client import RequestFailed, send_request
from .skill_writes import _change_id, _text, _write
from .skills import SKILLS_ENDPOINT, SkillRefused, _uuid, refusal_parts
from .utils import envelope

OWNER_KINDS = ("organization", "group", "private", "public")
_SLUG = re.compile(r"[a-z0-9-]{1,64}")
TITLE_MAX = 256
DESCRIPTION_MAX = 1024
TAGS_MAX = 20
TAG_MAX_LENGTH = 64
OWNERS_MAX = 50
OWNERS_Q_MAX = 100


def _call(client, method: str, endpoint: str, params: dict = None, body: dict = None, retry: bool = False,
          forbidden: str = "This account may not do that to a skill tree.") -> dict:
    """Send one tree request. Answers the body (empty for a 204), or raises SkillRefused."""
    try:
        answer = send_request(client, method, endpoint, params=params, data=body, retry=retry)
    except RequestFailed as e:
        message = e.message
        if e.may_have_arrived and method != "GET":
            message += " The change may have been made: look with skills_catalog before trying again."
        raise SkillRefused(None, e.reason, None, message) from e
    if 200 <= answer.status < 300:
        return answer.body if isinstance(answer.body, dict) else {}
    reason, details, message = refusal_parts(answer, forbidden)
    raise SkillRefused(answer.status, reason, details, message)


class _RestoreRefused(SkillRefused):
    """A restore that found nothing to restore, or whose answer was lost."""

    def __init__(self, cause: SkillRefused):
        super().__init__(cause.status, cause.reason, cause.details, cause.message)

    def next_steps(self) -> list:
        return ["The tree may already be back, or this account may not manage it. Check skill_tree_deleted_list: "
                "a tree not listed there is not deleted, and skills_catalog shows whether it is back."]


def _tree_row(t: dict) -> dict:
    return {
        "uuid": t.get("uuid"),
        "slug": t.get("slug"),
        "title": t.get("title"),
        "description": t.get("description"),
        "tags": t.get("tags") or [],
        "owner_kind": t.get("kind"),
        "owner_name": t.get("ownerName"),
        "deleted_at": t.get("dateDeleted"),
    }


def _owner(kind, owner_id) -> dict:
    kind = kind.strip() if isinstance(kind, str) else ""
    if kind not in OWNER_KINDS:
        raise ValueError(f"owner_kind must be one of {', '.join(OWNER_KINDS)}, as skill_owners_list answers it.")
    text = owner_id.strip() if isinstance(owner_id, str) else ("" if owner_id is None else str(owner_id))
    if kind == "public":
        if text:
            raise ValueError("A public tree has no owner_id: leave it blank.")
        return {"kind": "public"}
    if kind == "organization":
        return {"kind": kind, "organizationId": _uuid(text, "owner_id")}
    if not (text.isascii() and text.isdigit()) or int(text) < 1:
        raise ValueError("owner_id must be the id skill_owners_list answered for that owner.")
    return {"kind": kind, "groupId": int(text)} if kind == "group" else {"kind": kind, "userId": int(text)}


def _tags(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > TAGS_MAX or not all(
            isinstance(t, str) and 1 <= len(t) <= TAG_MAX_LENGTH for t in value):
        raise ValueError(f"tags must be a list of at most {TAGS_MAX} tags of 1 to {TAG_MAX_LENGTH} characters.")
    return value


def _title(value, required: bool):
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        if required:
            raise ValueError("title is required.")
        return None
    if len(text) > TITLE_MAX:
        raise ValueError(f"title must be at most {TITLE_MAX} characters.")
    return text


def _description(value):
    text = value.strip() if isinstance(value, str) else ""
    if len(text) > DESCRIPTION_MAX:
        raise ValueError(f"description must be at most {DESCRIPTION_MAX} characters.")
    return text or None


def skill_tree_create(client, owner_kind, owner_id, slug, title, description="", tags=None) -> dict:
    owner = _owner(owner_kind, owner_id)
    slug = slug.strip() if isinstance(slug, str) else ""
    if not _SLUG.fullmatch(slug):
        raise ValueError("slug must be 1 to 64 lower case letters, digits and '-'. It can never be changed.")
    body = {"owner": owner, "slug": slug, "title": _title(title, True)}
    new_description, new_tags = _description(description), _tags(tags)
    if new_description:
        body["description"] = new_description
    if new_tags is not None:
        body["tags"] = new_tags
    # Not repeated on a lost answer: a second try would meet the first one's slug.
    tree = _tree_row(_call(client, "POST", f"{SKILLS_ENDPOINT}/trees", body=body))
    return envelope(
        summary=f"Created the {owner['kind']} skill tree {tree['title']} ({tree['slug']}).", data=tree,
        next_steps=[f"Add a skill with skill_create and tree_uuid {tree['uuid']}.",
                    "The slug is permanent. The title, description and tags change with skill_tree_update."])


def skill_tree_update(client, tree_uuid, base_commit, title="", description="", tags=None, change_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    if not (isinstance(base_commit, str) and re.fullmatch(r"[0-9a-f]{40}", base_commit.strip())):
        raise ValueError("base_commit must be the head_commit skills_catalog (or skills_browse) answered for the "
                         "tree. Read it first, so the change is made on the tree as it is now.")
    base_commit = base_commit.strip()
    fields = {}
    new_title, new_description, new_tags = _title(title, False), _description(description), _tags(tags)
    if new_title:
        fields["title"] = new_title
    if new_description:
        fields["description"] = new_description
    if new_tags is not None:
        fields["tags"] = new_tags
    if not fields:
        raise ValueError("Pass at least one of title, description or tags to change. The slug is permanent.")
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    body = {"changeId": change_id, "baseCommit": base_commit, **fields}
    response = _write(client, "PATCH", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}", change_id, "tree_update", body,
                      retrying=retrying)
    data = {**_tree_row(response), "commit": response["commit"],
            "head_commit": response.get("headCommit") if isinstance(response.get("headCommit"), str) else None,
            "change_id": change_id}
    head = data["head_commit"] or data["commit"]
    return envelope(summary=f"Updated the skill tree {data['title']}: {', '.join(fields)}.", data=data,
                    next_steps=[f"For a further change, call skill_tree_update with base_commit {head}."])


def skill_tree_delete(client, tree_uuid) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    _call(client, "DELETE", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}")
    return envelope(summary="Deleted the skill tree. It can be restored.", data={"uuid": tree_uuid, "deleted": True},
                    next_steps=[f"To bring it back, call skill_tree_restore with tree_uuid {tree_uuid}."])


def skill_tree_restore(client, tree_uuid) -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    # Not repeated on a lost answer: a tree that is already back answers 404.
    try:
        tree = _tree_row(_call(client, "POST", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/restore"))
    except SkillRefused as e:
        if e.status == 404 or e.status is None:
            raise _RestoreRefused(e) from e
        raise
    return envelope(summary=f"Restored the skill tree {tree['title']}.", data=tree,
                    next_steps=["Call skills_catalog to see it and its head_commit."])


def skill_tree_deleted_list(client) -> dict:
    response = _call(client, "GET", f"{SKILLS_ENDPOINT}/trees/deleted", retry=True)
    rows = [{k: v for k, v in _tree_row(t).items() if k not in ("description", "tags")}
            for t in response.get("trees") or [] if isinstance(t, dict)]
    steps = ["Bring one back with skill_tree_restore and its uuid as tree_uuid."] if rows else []
    return envelope(summary=f"{len(rows)} deleted skill tree(s) you manage, newest deletion first.",
                    data={"trees": rows}, next_steps=steps)


def skill_owners_list(client, q="") -> dict:
    text = q.strip() if isinstance(q, str) else ""
    if len(text) > OWNERS_Q_MAX:
        raise ValueError(f"q must be at most {OWNERS_Q_MAX} characters.")
    response = _call(client, "GET", f"{SKILLS_ENDPOINT}/owners", params={"q": text} if text else None, retry=True)
    owners = [{"kind": o.get("kind"), "id": o.get("id"), "name": o.get("name")}
              for o in response.get("owners") or [] if isinstance(o, dict)]
    truncated = bool(response.get("truncated"))
    summary = f"{len(owners)} owner(s) a skill tree may be made for."
    steps = ["Make a tree with skill_tree_create, passing an owner's kind as owner_kind and its id as owner_id."] \
        if owners else []
    if truncated:
        summary += f" Only the first {OWNERS_MAX} are shown."
        steps.append("Pass q, a part of the owner's name, to narrow the list.")
    return envelope(summary=summary, data={"owners": owners, "truncated": truncated}, next_steps=steps)
