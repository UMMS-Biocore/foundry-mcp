"""
Reading skills: the lab knowledge Foundry Connect keeps as trees of folders,
each skill a folder with a SKILL.md and its supporting files, versioned in git.

Every function here only reads. Each one sends GET through `send_request`, so
a refusal keeps the server's `reason` and `details` (a version reference that
matches two versions names both, for example). A version reference (a number,
`#3`, a semver or a commit) only ever travels as a query parameter, so the
HTTP client encodes the `#` and it never becomes a URL fragment.

An answer that comes from the last applied index, because the tree could not
be brought up to date, says `stale: true`; every tool passes that on.
"""

import re
import uuid

from .client import RequestFailed, send_request
from .utils import envelope

SKILLS_ENDPOINT = "/api/v1/skills"
# A file or a diff can be up to 1 MiB; only this much text reaches the chat.
SKILL_TEXT_MAX = 100_000
SKILL_PATH_MAX = 512
SKILL_FILE_PATH_MAX = 1024
VERSION_REF_MAX = 128
_SKILL_PATH = re.compile(r"[a-z0-9-]{1,64}(?:/[a-z0-9-]{1,64})*")

STALE_SENTENCE = "This answer may be out of date: Foundry Connect could not bring the skill tree up to date just now."
NOT_FOUND_SENTENCE = (
    "The skill tree or skill was not found. Either the uuid or path is wrong, or this account cannot read it. "
    "skills_catalog lists the trees this account can read."
)


class SkillRefused(Exception):
    """A refusal from the server, or no answer at all (status None)."""

    def __init__(self, status, reason, details, message):
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.details = details
        self.message = message

    def next_steps(self) -> list:
        if self.reason == "version_ambiguous":
            numbers = (self.details or {}).get("versionNumbers") if isinstance(self.details, dict) else None
            if isinstance(numbers, list) and numbers:
                named = " or ".join(f"#{n}" for n in numbers)
                return [f"That reference matches more than one version. Pass version as {named} to pick one."]
        if self.reason == "version_is_deletion":
            return ["That version is the skill's deletion and has no files. "
                    "Call skill_versions and read the version before it."]
        if self.reason == "version_not_found":
            return ["Call skill_versions to see the versions this skill has."]
        if self.status == 404:
            return ["Call skills_catalog for the trees this account can read, then skills_browse to find the skill."]
        return []


def _get(client, endpoint: str, params: dict = None) -> dict:
    """GET a skills route. Answers the body, or raises SkillRefused."""
    query = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        answer = send_request(client, "GET", endpoint, params=query or None, retry=True)
    except RequestFailed as e:
        raise SkillRefused(None, e.reason, None, e.message) from e
    body = answer.body if isinstance(answer.body, dict) else {}
    if 200 <= answer.status < 300:
        return body
    message = body.get("message") if isinstance(body.get("message"), str) and body.get("message").strip() else None
    if message is None:
        if answer.status == 404:
            message = NOT_FOUND_SENTENCE
        elif answer.status == 403:
            message = "This account may not read that."
        else:
            message = f"Foundry Connect refused the request (HTTP {answer.status})."
    reason = body.get("reason") if isinstance(body.get("reason"), str) else None
    return_details = body.get("details") if isinstance(body.get("details"), (dict, list)) else None
    raise SkillRefused(answer.status, reason, return_details, message.strip())


def _uuid(value, name: str) -> str:
    text = value.strip() if isinstance(value, str) else ""
    try:
        return str(uuid.UUID(text))
    except ValueError:
        raise ValueError(f"{name} must be a uuid, as skills_catalog or skills_browse answered it.") from None


def _skill_path(value, name: str = "path", allow_root: bool = False) -> str:
    text = value.strip().strip("/") if isinstance(value, str) else ""
    if text == "" and allow_root:
        return ""
    if len(text) > SKILL_PATH_MAX or not _SKILL_PATH.fullmatch(text):
        raise ValueError(
            f"{name} must be a skill path: lower case names of letters, digits and '-' joined by '/', "
            "for example lab/qc."
        )
    return text


def _file_path(value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > SKILL_FILE_PATH_MAX or text.startswith("/") or ".." in text.split("/"):
        raise ValueError("file must be a path inside the skill folder, such as SKILL.md or reference/a.md.")
    return text


def _version(value, name: str = "version") -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(text) <= VERSION_REF_MAX:
        raise ValueError(f"{name} must be a version number (3 or #3), a semver or a commit, at most "
                         f"{VERSION_REF_MAX} characters.")
    return text


def _cap(text, already_truncated: bool):
    """Cut text at SKILL_TEXT_MAX. Answers (text, truncated)."""
    if isinstance(text, str) and len(text) > SKILL_TEXT_MAX:
        return text[:SKILL_TEXT_MAX], True
    return text, bool(already_truncated)


def _freshness(response: dict) -> dict:
    return {"stale": bool(response.get("stale"))}


def _with_freshness(summary: str, response: dict) -> str:
    return f"{summary} {STALE_SENTENCE}" if response.get("stale") else summary


def _files(entries) -> list:
    if not isinstance(entries, list):
        return []
    return [{"path": f.get("path"), "size": f.get("size")} for f in entries if isinstance(f, dict)]


def _read_node(client, tree_uuid: str, path: str) -> dict:
    response = _get(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/node", {"path": path})
    node = response.get("node") if isinstance(response.get("node"), dict) else {}
    body, truncated = _cap(response.get("body"), False)
    skill_uuid = node.get("skillUuid")
    data = {
        "tree": response.get("tree"),
        "path": node.get("path", path),
        "name": node.get("name"),
        "description": node.get("description"),
        "type": node.get("type"),
        "is_link": bool(node.get("isLink")),
        "has_children": bool(node.get("hasChildren")),
        "skill_uuid": skill_uuid,
        "state": node.get("state"),
        "body": body,
        "truncated": truncated,
        "files": _files(response.get("files")),
        "files_truncated": bool(response.get("filesTruncated")),
        **_freshness(response),
    }
    steps = []
    if skill_uuid is None:
        summary = f"{data['path']} is a folder, not a skill: it has no SKILL.md of its own."
        if data["has_children"]:
            steps.append(f"Call skills_browse with path {data['path']} to see what it holds.")
        else:
            steps.append(f"Call skills_browse with the folder above {data['path']} to see what is there.")
    else:
        summary = f"Skill {data['path']}: its current SKILL.md body and {len(data['files'])} file(s)."
        if body is None:
            summary = f"Skill {data['path']}: its SKILL.md body could not be read here."
        if truncated:
            summary += f" The body is cut to the first {SKILL_TEXT_MAX} characters."
        if data["files_truncated"]:
            summary += " The file list is cut."
        steps.append(f"Read another file with skill_read, skill_uuid {skill_uuid} and file set to its path.")
        steps.append(f"Call skill_versions with skill_uuid {skill_uuid} for its history.")
        if data["has_children"]:
            steps.append(f"It holds nested skills: call skills_browse with path {data['path']}.")
    return envelope(summary=_with_freshness(summary, response), data=data, next_steps=steps)


def _read_file(client, tree_uuid: str, skill_uuid: str, file: str, version) -> dict:
    endpoint = f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/skills/{skill_uuid}/file"
    response = _get(client, endpoint, {"path": file, "version": version})
    skill = response.get("skill") if isinstance(response.get("skill"), dict) else {}
    deleted = bool(skill.get("deleted"))
    binary = bool(response.get("binary"))
    content, truncated = (None, False) if binary else _cap(response.get("content"), response.get("truncated"))
    file_info = response.get("file") if isinstance(response.get("file"), dict) else {}
    number = response.get("versionNumber")
    skill_path = response.get("skillPath")
    data = {
        "skill_uuid": skill.get("uuid", skill_uuid),
        "deleted": deleted,
        "version": number,
        "commit": response.get("commit"),
        "skill_path": skill_path,
        "file": {"path": file_info.get("path", file), "size": file_info.get("size")},
        "binary": binary,
        "content": content,
        "truncated": truncated,
        "files": _files(response.get("files")),
        **_freshness(response),
    }
    summary = f"{data['file']['path']} of skill {skill_path} at version {number}."
    if deleted:
        summary += f" The skill is deleted; version {number} is its last content." if version is None else \
            " The skill has since been deleted."
    if binary:
        summary += " This file is not text and cannot be shown."
    elif truncated:
        summary += f" The text is cut (at most {SKILL_TEXT_MAX} characters reach the chat; the server cuts at 1 MiB)."
    steps = [f"Call skill_versions with skill_uuid {data['skill_uuid']} for the other versions."]
    return envelope(summary=_with_freshness(summary, response), data=data, next_steps=steps)


def skill_read(client, tree_uuid: str, path: str = None, skill_uuid: str = None,
               version: str = None, file: str = None) -> dict:
    """
    Read a skill or one of its files. A `path` with neither `version` nor
    `file` reads the node (the current SKILL.md body and the file list).
    Anything else reads one file at a version (SKILL.md and the newest
    version that is not a deletion by default), resolving `path` to the
    skill's uuid first.
    """
    path = path.strip() if isinstance(path, str) and path.strip() else None
    skill_uuid = skill_uuid.strip() if isinstance(skill_uuid, str) and skill_uuid.strip() else None
    version = version if isinstance(version, str) and version.strip() else None
    file = file if isinstance(file, str) and file.strip() else None
    if (path is None) == (skill_uuid is None):
        raise ValueError("Pass exactly one of path or skill_uuid with tree_uuid.")
    tree_uuid = _uuid(tree_uuid, "tree_uuid")
    if path is not None:
        path = _skill_path(path)
    else:
        skill_uuid = _uuid(skill_uuid, "skill_uuid")
    if version is not None:
        version = _version(version)
    if file is not None:
        file = _file_path(file)

    if path is not None and version is None and file is None:
        return _read_node(client, tree_uuid, path)
    if path is not None:
        response = _get(client, f"{SKILLS_ENDPOINT}/trees/{tree_uuid}/node", {"path": path})
        node = response.get("node") if isinstance(response.get("node"), dict) else {}
        skill_uuid = node.get("skillUuid")
        if not isinstance(skill_uuid, str):
            return {
                "error": f"{path} is a folder, not a skill, so it has no versions or files of its own.",
                "next_steps": [f"Call skills_browse with path {path} to find the skills under it."],
            }
    return _read_file(client, tree_uuid, skill_uuid, file or "SKILL.md", version)
