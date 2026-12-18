"""
Saving a note in a knowledge base: a new note, or the next version of one.

A note is versioned and append only. A save without a slug creates the note
(raw/notes/<slug>/v1.md, the slug comes from the title). A save with a slug
adds the next version on top of `base_version`, the version the caller read;
when someone saved a newer one since, the server refuses with note_moved and
names the newest version, so the caller can read it and save again on it.

Every save carries a request id. The server keeps the first save that lands
under an id and answers a repeat with it, so a save whose answer was lost is
retried with the same id and never lands twice.
"""

import re
import uuid

from .client import RequestFailed, send_request
from .knowledge import KB_ENDPOINT, NOT_FOUND_HINT, kb_uuid
from .utils import envelope

TITLE_MAX = 512
MARKDOWN_MAX_BYTES = 1024 * 1024
SLUG_MAX = 64
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _has_control(text: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in text)


def _check_title(title) -> str:
    if not isinstance(title, str) or not 1 <= len(title) <= TITLE_MAX or _has_control(title):
        raise ValueError(f"title must be 1 to {TITLE_MAX} characters with no control characters.")
    return title


def _check_markdown(markdown) -> str:
    if not isinstance(markdown, str):
        raise ValueError("markdown must be text.")
    if len(markdown.encode("utf-8")) > MARKDOWN_MAX_BYTES:
        raise ValueError("markdown is over 1 MiB. Split the note, or shorten it.")
    return markdown


def _check_slug(slug) -> str:
    text = slug.strip() if isinstance(slug, str) else ""
    if text and (len(text) > SLUG_MAX or not _SLUG.fullmatch(text)):
        raise ValueError("slug must be a note's slug as a save answered it, for example dose-notes.")
    return text


def _check_request_id(request_id) -> str:
    text = request_id.strip() if isinstance(request_id, str) else ""
    if not text:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(text))
    except ValueError:
        raise ValueError("request_id must be the request_id an earlier call returned, or left blank.") from None


def _plain_slug(value):
    return value if isinstance(value, str) and len(value) <= SLUG_MAX and _SLUG.fullmatch(value) else None


def _positive_int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


def _note_path(slug, version):
    return f"raw/notes/{slug}/v{version}.md" if slug and version else None


def save_knowledge_note(client, kb, title, markdown, slug="", base_version=0, request_id="") -> dict:
    kb = kb_uuid(kb)
    title = _check_title(title)
    markdown = _check_markdown(markdown)
    slug = _check_slug(slug)
    if slug:
        if _positive_int(base_version) is None:
            raise ValueError(
                "base_version is required with slug: the version you read (the v<n> in raw/notes/<slug>/v<n>.md)."
            )
    elif base_version:
        raise ValueError("base_version goes with slug. Leave both out to create a new note.")
    request_id = _check_request_id(request_id)

    body = {"title": title, "markdown": markdown, "requestId": request_id}
    if slug:
        endpoint = f"{KB_ENDPOINT}/{kb}/notes/{slug}/versions"
        body["baseVersion"] = base_version
    else:
        endpoint = f"{KB_ENDPOINT}/{kb}/notes"

    try:
        # The server deduplicates by requestId, so a lost answer is retried with the same body.
        answer = send_request(client, "POST", endpoint, data=body, retry=True)
    except RequestFailed as e:
        return {
            "error": e.message,
            "reason": e.reason,
            "request_id": request_id,
            "next_steps": [
                f"The note may have been saved. Call save_knowledge_note again with the same arguments and "
                f"request_id {request_id}: it answers with the saved version and never saves twice."
            ] if e.may_have_arrived else [],
        }

    data = answer.body if isinstance(answer.body, dict) else {}
    if answer.status in (200, 201):
        saved_slug = _plain_slug(data.get("slug"))
        version = _positive_int(data.get("version"))
        commit = data.get("commit")
        path = _note_path(saved_slug, version)
        deduplicated = data.get("deduplicated") is True
        summary = (
            f"Saved version {version} of note {saved_slug}."
            if not deduplicated
            else f"This save had already landed as version {version} of note {saved_slug}; nothing new was written."
        )
        steps = []
        if path:
            steps.append(f"Cite this note as {path}.")
            steps.append(f"To edit it later, call save_knowledge_note with slug={saved_slug} and base_version={version}.")
        return envelope(
            summary=summary,
            data={
                "slug": saved_slug,
                "version": version,
                "path": path,
                "commit": commit if isinstance(commit, str) and _COMMIT.fullmatch(commit) else None,
                "deduplicated": deduplicated,
                "request_id": request_id,
            },
            next_steps=steps,
        )

    reason = data.get("reason") if isinstance(data.get("reason"), str) else None
    message = data.get("message") if isinstance(data.get("message"), str) else None
    result = {"error": message or f"Foundry Connect refused the save (HTTP {answer.status}).", "status": answer.status,
              "reason": reason}
    if reason == "note_moved":
        details = data.get("details") if isinstance(data.get("details"), dict) else {}
        newest = _positive_int(details.get("newestVersion"))
        result["newest_version"] = newest
        if newest:
            result["next_steps"] = [
                f"Read the newest version with read_knowledge_source path {_note_path(slug, newest)}, "
                f"merge your change into it, then save again with base_version={newest} and no request_id."
            ]
        else:
            result["next_steps"] = [
                f"Find the newest raw/notes/{slug}/v<n>.md in the knowledge base's sources, read it, merge "
                f"your change into it, then save again with that base_version and no request_id."
            ]
    elif answer.status == 404 and message is None:
        result["hint"] = NOT_FOUND_HINT
    return result
