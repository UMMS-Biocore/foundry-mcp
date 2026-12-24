"""
Changing skills: create, update, move, delete, and revert or restore.

Every change carries a change id. The server keeps the result under it and
answers a repeat with that result, so a change whose answer was lost is sent
again with the same id and never lands twice. The id is kept only while the
outcome is unknown. After a plain refusal the next attempt needs a new one,
because a conflict is stored under its id and would be answered again.

An update replaces whole files, so it never replaces text the caller cannot
have read: a file longer than skill_read shows, a file that is not text, or a
file that belongs to a skill nested under the one being changed.
"""

import re
import uuid

from .client import RequestFailed, send_request
from .skills import (
    SKILL_TEXT_MAX,
    SKILLS_ENDPOINT,
    SkillRefused,
    _file_path,
    _get,
    _SKILL_PATH,
    _skill_path,
    _uuid,
    _version,
    refusal_parts,
)
from .utils import envelope

SKILL_FILE = "SKILL.md"
_COMMIT = re.compile(r"[0-9a-f]{40}")
# The server may have made the change, or is busy with another one.
_KEEP_ID_REASONS = frozenset({"write_uncertain", "lock_timeout"})
# Raised before the server looks the change id up, so they say nothing about an
# earlier try. Any other reason is final: a change that was made is answered first.
_BEFORE_LOOKUP_REASONS = frozenset({"storage_unavailable", "repository_path_occupied"})


class SkillWriteRefused(SkillRefused):
    """A change that was refused, or whose outcome is unknown (`unknown`)."""

    def __init__(self, status, reason, details, message, change_id: str, unknown: bool, action: str,
                 private_create: bool = False):
        super().__init__(status, reason, details, message)
        self.change_id = change_id
        self.unknown = unknown
        self.action = action
        self.private_create = private_create

    def _look(self) -> str:
        """The tool that shows whether the change was made."""
        if self.action == "tree_update":
            return "skills_catalog"
        return "skills_browse" if self.action == "create" else "skill_versions"

    def next_steps(self) -> list:
        steps = self._steps()
        tree = self.details.get("treeUuid") if isinstance(self.details, dict) else None
        if self.private_create and isinstance(tree, str) and tree:
            # The private tree is settled by now: a retry goes to it by name. Only a change whose outcome is
            # unknown keeps its id. A plain refusal is dealt with first, and the next try is a new change.
            if self.unknown:
                head = (f"Your private tree is {tree}. Call skill_create again with tree_uuid {tree} and change_id "
                        f"{self.change_id}.")
            else:
                head = (f"Your private tree is {tree}. Once what was refused is dealt with, call skill_create with "
                        f"tree_uuid {tree} and no change_id.")
            return [head] + steps
        return steps

    def _tree_required_steps(self) -> list:
        trees = self.details.get("trees") if isinstance(self.details, dict) else None
        named = ", ".join(f"{t.get('title')} ({t.get('uuid')})" for t in trees or [] if isinstance(t, dict))
        return [f"You have more than one private tree{f': {named}' if named else ''}. Ask the person which one "
                "to save into, then call skill_create again with tree_uuid set to it and no change_id."]

    def _steps(self) -> list:
        details = self.details if isinstance(self.details, dict) else {}
        path = details.get("path")
        if self.reason == "tree_required" and self.action == "create":
            return self._tree_required_steps()
        if self.action == "tree_update" and not self.unknown:
            if self.reason == "conflict":
                return ["Someone changed the tree since you read it. Read it again with skills_catalog, merge your "
                        "change into what is there now, then call skill_tree_update with the new head_commit as "
                        "base_commit and no change_id."]
        if self.unknown and self.status is not None and (400 <= self.status < 500
                                                         or self.reason in _BEFORE_LOOKUP_REASONS):
            return [f"An earlier try of this change may have been made. Look with {self._look()} first. If it was not, "
                    f"and what refused this one is settled, call skill_{self.action} again with the same arguments and "
                    f"change_id {self.change_id}."]
        if self.unknown:
            return [f"Call skill_{self.action} again with the same arguments and change_id {self.change_id}: it "
                    "answers with the change if it was made, and never makes it twice."]
        if self.reason == "invalid_skill":
            issues = [i for i in details.get("issues") or [] if isinstance(i, dict) and i.get("message")]
            if self.action == "move" and any(i.get("code") == "name_folder_mismatch" for i in issues):
                return ["A move cannot rename a skill. Call skill_move with a to_path whose last part is the skill's "
                        "present name, and no change_id."]
            return [f"Fix {i['path']}: {i['message']}" if i.get("path") else f"Fix: {i['message']}" for i in issues]
        if self.reason == "conflict":
            if self.action == "update":
                return ["Someone changed the skill since you read it. Read it again with skill_read (no version), "
                        "merge your change into the new text, then call skill_update with the new base_commit and "
                        "no change_id."]
            return [f"Someone changed the skill since you read it. Read it again with skill_read, check that the "
                    f"change is still wanted, then call skill_{self.action} with the new base_commit and no change_id."]
        if self.reason == "change_id_reused":
            return [f"That change_id belongs to a change with other arguments, which may have been made. Look with "
                    f"{self._look()} first. If this one is still needed, call skill_{self.action} with no change_id."]
        if self.reason == "parent_missing" and path:
            if self.action == "revert":
                return [f"The folder above is gone. Restore or create the skill at {path} first: skill_deleted_list "
                        f"finds a deleted one, skill_revert restores it. Then restore this one."]
            return [f"Every folder above a skill is a skill. Create a skill at {path} first."]
        if self.reason == "path_occupied":
            if self.action == "revert":
                return [f"Something else is at {path or 'that path'} now. For a deleted skill, call skill_revert again "
                        "with path set to a free path that ends in the same folder name, and no change_id. For a live "
                        "skill, a nested skill is where that version had files: choose another version, or move or "
                        "delete the nested skill first."]
            if self.action == "move":
                return ["Choose another to_path. skills_browse shows what a folder holds."]
            return ["Read what is there with skill_read and change it with skill_update, or choose another path. When "
                    "skill_read finds no skill there, the folder holds files of the skill above it."]
        if self.reason == "public_version_not_raised":
            highest = details.get("highest")
            above = f"a version above {highest}" if highest else "a higher version"
            if self.action == "create":
                return [f"Set metadata.version in SKILL.md to {above}."]
            return [f"Call skill_{self.action} again with semver set to {above} and no change_id."]
        return super().next_steps()


def _change_id(value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(text))
    except ValueError:
        raise ValueError("change_id must be the change_id an earlier call returned, or left blank.") from None


def _base_commit(value, required: bool = False):
    text = value.strip() if isinstance(value, str) else ""
    if not text and not required:
        return None
    if not _COMMIT.fullmatch(text):
        raise ValueError("base_commit must be the base_commit skill_read answered. Read the file with skill_read "
                         "first, so the change is made on the text as it is now.")
    return text


def _text(value):
    return value.strip() or None if isinstance(value, str) else None


def _put_files(files) -> list:
    if not isinstance(files, list):
        raise ValueError("files must be a list of {path, content}.")
    out = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("content"), str):
            raise ValueError("Each of files must be {path, content}, with content as text.")
        extra = sorted(str(k) for k in f if k not in ("path", "content"))
        if extra:
            raise ValueError(f"Each of files must be only {{path, content}}, not {', '.join(extra)}. Files that are "
                             "not text cannot be written here.")
        out.append({"path": _file_path(f.get("path")), "content": f["content"]})
    return out


def _write(client, method: str, endpoint: str, change_id: str, action: str, body: dict = None,
           params: dict = None, retrying: bool = False, private_create: bool = False) -> dict:
    """Send one change. Answers the body, or raises SkillWriteRefused, which
    says whether the change may have been made. `retrying` says the caller
    sent it before."""
    try:
        # Safe to repeat: the server answers a repeated changeId with the first result.
        answer = send_request(client, method, endpoint, params=params, data=body, retry=True)
    except RequestFailed as e:
        raise SkillWriteRefused(None, e.reason, None, e.message, change_id, e.may_have_arrived or retrying,
                                action, private_create) from e
    data = answer.body if isinstance(answer.body, dict) else {}
    if 200 <= answer.status < 300:
        if isinstance(data.get("commit"), str):
            return data
        raise SkillWriteRefused(answer.status, None, None, "Foundry Connect's answer could not be read, so the change "
                                "may have been made.", change_id, True, action, private_create)
    reason, details, message = refusal_parts(answer, "This account may not change that skill tree.")
    # A server or gateway error with no reason says nothing about the change.
    unknown = reason in _KEEP_ID_REASONS or (reason is None and answer.status >= 500)
    if answer.earlier_attempt_lost or retrying:
        # A 400 is about the arguments, which were the same in the earlier try.
        unknown = unknown or reason in _BEFORE_LOOKUP_REASONS or (reason is None and answer.status != 400)
    raise SkillWriteRefused(answer.status, reason, details, message, change_id, unknown, action, private_create)


def _read_first(retrying: bool, change_id: str, action: str, read, *args):
    """Run a read a change makes before it is sent. When that fails on a retry,
    the earlier try may still have been made, so the change id is kept."""
    try:
        return read(*args)
    except SkillRefused as e:
        if not retrying:
            raise
        raise SkillWriteRefused(e.status, e.reason, e.details, e.message, change_id, True, action) from e


def _skills(response: dict) -> list:
    return [{"skill_uuid": s.get("uuid"), "path": s.get("path"), "version": s.get("versionNumber")}
            for s in response.get("skills") or [] if isinstance(s, dict)]


def _named(rows: list) -> str:
    return ", ".join(f"{r['path']} (version {r['version']})" for r in rows)


def _data(response: dict, change_id: str) -> dict:
    return {"commit": response["commit"], "skills": _skills(response), "change_id": change_id}


def _edit_step(commit: str) -> str:
    """Only for text stored exactly as it was sent: this commit passes the
    conflict check, so older text sent with it would undo the change."""
    return f"For a further change made on this text, call skill_update with base_commit {commit}."


def _reread_step(skill_uuid: str, why: str) -> str:
    return (f"{why} Before a further change, read it again with skill_read, skill_uuid {skill_uuid} and "
            'file="SKILL.md", and use the text and the base_commit it answers.')


def skill_create(client, tree_uuid, path, files, change_id="") -> dict:
    """A blank tree_uuid saves into the caller's private tree, which the first
    save makes."""
    private = not _text(tree_uuid)
    if not private:
        tree_uuid = _uuid(tree_uuid, "tree_uuid")
    path = _skill_path(path)
    files = _put_files(files)
    if not any(f["path"] == SKILL_FILE for f in files):
        raise ValueError("files must include SKILL.md: a folder is a skill because it has one.")
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    body = {"changeId": change_id, "path": path, "files": files}
    endpoint = f"{SKILLS_ENDPOINT}/private/skills" if private else f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills"
    response = _write(client, "POST", endpoint, change_id, "create", body, retrying=retrying, private_create=private)
    data = _data(response, change_id)
    where = ""
    if private and isinstance(response.get("treeUuid"), str):
        data["tree_uuid"] = tree_uuid = response["treeUuid"]
        where = f" in your private tree {tree_uuid}"
    read = f"Read it back with skill_read, tree_uuid {tree_uuid} and path {path}." if private and where \
        else f"Read it back with skill_read and path {path}."
    return envelope(summary=f"Created {_named(data['skills']) or path}{where}.", data=data,
                    next_steps=[read, _edit_step(data["commit"])])


def _nested_owner(client, tree_uuid: str, folder: str, file: str):
    """The skill nested under `folder` that `file` would fall in, or None."""
    here = folder
    for name in file.split("/")[:-1]:
        here = f"{here}/{name}"
        # A folder that cannot be a skill path holds no skill, and neither does anything below it.
        if not _SKILL_PATH.fullmatch(here):
            return None
        try:
            node = _get(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/node", {"path": here}).get("node")
        except SkillRefused as e:
            if e.status == 404:
                continue
            raise
        if isinstance(node, dict) and isinstance(node.get("skillUuid"), str):
            return {"path": here, "skill_uuid": node["skillUuid"]}
    return None


def _unread(current: dict, content: str):
    """Why the caller cannot have read all of this file, or None. A file that
    already holds the text being written loses nothing, and is what the retry
    of a change that landed finds."""
    if current.get("binary"):
        return "it is not text"
    now = current.get("content")
    if current.get("truncated") or (isinstance(now, str) and len(now) > SKILL_TEXT_MAX):
        return None if now == content else f"it is longer than the {SKILL_TEXT_MAX} characters skill_read shows"
    return None


def _refuse_unread(client, tree_uuid: str, skill_uuid: str, files: list, remove: list, retrying: bool):
    """An error when the update would replace something the caller cannot have
    read, or touch a nested skill's file, else None. Reads each replaced file
    at the newest version."""
    endpoint = f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}/file"
    skill_md = _get(client, endpoint, {"path": SKILL_FILE})
    skill = skill_md.get("skill") if isinstance(skill_md.get("skill"), dict) else {}
    # A retry goes on to the server, which still answers a change made before the deletion.
    if skill.get("deleted") and not retrying:
        return {"error": "The skill is deleted, so it cannot be changed.",
                "next_steps": [f"Restore it with skill_revert and skill_uuid {skill_uuid}, then read it and change it."]}
    owned = {f.get("path") for f in skill_md.get("files") or [] if isinstance(f, dict)} | {SKILL_FILE}
    for path in [f["path"] for f in files] + remove:
        if path not in owned:
            nested = _nested_owner(client, tree_uuid, str(skill_md.get("skillPath")), path)
            if nested:
                return {"error": f"{path} belongs to the nested skill {nested['path']}, not to this one.",
                        "next_steps": [f"Read that file with skill_read and skill_uuid {nested['skill_uuid']}, then "
                                       "call skill_update with that skill_uuid and a path inside its folder."]}
    for f in files:
        if f["path"] not in owned:
            continue
        try:
            current = skill_md if f["path"] == SKILL_FILE else _get(client, endpoint, {"path": f["path"]})
        except SkillRefused as e:
            if e.status == 404:
                continue
            raise
        why = _unread(current, f["content"])
        if why:
            return {"error": f"{f['path']} was not replaced: {why}, so you cannot have read all of it and the rest "
                             "would be lost.",
                    "next_steps": ["Put new text in another file of the skill, or ask the person to edit this file in "
                                   "Foundry Connect."]}
    return None


def skill_update(client, tree_uuid, skill_uuid, base_commit, files=None, remove=None, semver="",
                 change_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    skill_uuid = _uuid(skill_uuid, "skill_uuid")
    base_commit = _base_commit(base_commit, required=True)
    files = _put_files(files or [])
    if remove is not None and not isinstance(remove, list):
        raise ValueError("remove must be a list of file paths.")
    remove = [_file_path(r) for r in remove or []]
    if not files and not remove:
        raise ValueError("Pass files to write, or remove with the file paths to take out.")
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    refused = _read_first(retrying, change_id, "update", _refuse_unread, client, tree_uuid, skill_uuid, files, remove,
                          retrying)
    if refused:
        return refused
    body = {"changeId": change_id, "baseCommit": base_commit}
    if files:
        body["put"] = files
    if remove:
        body["remove"] = remove
    if _text(semver):
        body["semver"] = _text(semver)
    response = _write(client, "PUT", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}", change_id, "update",
                      body, retrying=retrying)
    data = _data(response, change_id)
    after = (_reread_step(skill_uuid, "The version was written into SKILL.md, so the text you sent is out of date.")
             if "semver" in body else _edit_step(data["commit"]))
    return envelope(summary=f"Updated {_named(data['skills'])}.", data=data,
                    next_steps=[f"Read it back with skill_read and skill_uuid {skill_uuid}.", after])


def skill_move(client, tree_uuid, skill_uuid, to_path, base_commit="", change_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    skill_uuid = _uuid(skill_uuid, "skill_uuid")
    to_path = _skill_path(to_path, "to_path")
    base_commit = _base_commit(base_commit)
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    body = {"changeId": change_id, "to": to_path}
    if base_commit:
        body["baseCommit"] = base_commit
    response = _write(client, "POST", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}/move", change_id,
                      "move", body, retrying=retrying)
    data = _data(response, change_id)
    return envelope(summary=f"Moved {len(data['skills'])} skill(s). Now at: {_named(data['skills'])}.", data=data,
                    next_steps=[f"See the new place with skills_browse and path {to_path}."])


def _already_deleted(skill_uuid: str, last_path) -> dict:
    return envelope(summary=f"The skill{f' {last_path}' if last_path else ''} is already deleted. Nothing was changed.",
                    data={"skill_uuid": skill_uuid, "last_path": last_path, "deleted": True},
                    next_steps=[f"To bring it back, call skill_revert with skill_uuid {skill_uuid} and no version."])


def _nested_below(client, tree_uuid: str, path: str) -> tuple:
    """(paths of what is directly under a skill, whether there are more,
    whether the answer may be out of date)."""
    response = _get(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/browse", {"path": path})
    children = [c.get("path") for c in response.get("children") or [] if isinstance(c, dict)]
    return children, bool(response.get("nextCursor")), bool(response.get("stale"))


def skill_delete(client, tree_uuid, skill_uuid, include_nested=False, base_commit="", change_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    skill_uuid = _uuid(skill_uuid, "skill_uuid")
    base_commit = _base_commit(base_commit)
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    one = f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}"
    history = _read_first(retrying, change_id, "delete", _get, client, f"{one}/versions")
    skill = history.get("skill") if isinstance(history.get("skill"), dict) else {}
    rows = [v for v in history.get("versions") or [] if isinstance(v, dict)]
    deleted = bool(skill.get("deleted"))
    path = skill.get("path") or (max(rows, key=lambda v: v.get("versionNumber") or 0).get("path") if rows else None)
    # A retry goes on to the server, which answers the delete that landed.
    if deleted and not retrying:
        return _already_deleted(skill_uuid, path)
    if not deleted and include_nested is not True:
        children, more, stale = _read_first(retrying, change_id, "delete", _nested_below, client, tree_uuid, path)
        if children:
            named = ", ".join(str(c) for c in children) + (" and more" if more else "")
            return {"error": f"{path} was not deleted: it holds nested skills that would be deleted with it "
                             f"({named}, with everything below them).",
                    "next_steps": ["Tell the user what would go. If they want all of it deleted, call skill_delete "
                                   "again with include_nested=true."]}
        if stale:
            return {"error": f"{path} was not deleted: the list of skills nested under it may be out of date just now.",
                    "next_steps": ["Call skill_delete again in a moment with the same arguments."]}
    params = {"changeId": change_id}
    if base_commit:
        params["baseCommit"] = base_commit
    try:
        response = _write(client, "DELETE", one, change_id, "delete", params=params, retrying=retrying)
    except SkillWriteRefused as e:
        if deleted and e.status == 404:
            return _already_deleted(skill_uuid, path)
        raise
    data = _data(response, change_id)
    steps = [f"To bring a deleted skill back, call skill_revert with its skill_uuid. {path} is {skill_uuid}."]
    if len(data["skills"]) > 1:
        steps.append("Each skill is restored on its own, the one highest in the tree first.")
    return envelope(summary=f"Deleted {len(data['skills'])} skill(s): {_named(data['skills'])}. Their history is kept.",
                    data=data, next_steps=steps)


def skill_revert(client, tree_uuid, skill_uuid, version="", path="", semver="", base_commit="", change_id="") -> dict:
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    skill_uuid = _uuid(skill_uuid, "skill_uuid")
    version = _version(version) if _text(version) else None
    path = _skill_path(path) if _text(path) else None
    base_commit = _base_commit(base_commit)
    retrying = bool(_text(change_id))
    change_id = _change_id(change_id)
    body = {"changeId": change_id}
    for name, value in (("version", version), ("path", path), ("semver", _text(semver)), ("baseCommit", base_commit)):
        if value:
            body[name] = value
    response = _write(client, "POST", f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}/revert", change_id,
                      "revert", body, retrying=retrying)
    data = {**_data(response, change_id), "semver": response.get("semver")}
    source = f"the files of version {version}" if version else "its last files"
    return envelope(summary=f"{_named(data['skills'])} now holds {source}. Skills nested under it were not changed.",
                    data=data, next_steps=[_reread_step(skill_uuid, "Text read before this is out of date.")])
