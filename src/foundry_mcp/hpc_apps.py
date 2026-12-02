"""
Cluster app launch tools: launch, list, check and stop an app (marimo by
default) on one of the caller's run environments.

The tools talk to the `/api/v1/hpc-app-launches` routes. The functions here
take the HTTP call and the Foundry Connect web address as arguments, so the
server module stays the only place that knows how a client is made.
"""

import base64
import binascii
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional, Tuple

from mcp.server.fastmcp import Image
from mcp.server.fastmcp.exceptions import ToolError

from .client import RequestFailed
from .compute import _open_link

LAUNCHES = "/api/v1/hpc-app-launches"

# Same shape as LAUNCH_ID_PATTERN in the backend: 26 lowercase base32 characters.
_LAUNCH_ID = re.compile(r"[a-z2-7]{26}")

# A gateway answer with no verdict from the backend: the write may or may not have
# happened, so it is reported as unknown, never as a refusal.
_GATEWAY_STATUSES = (502, 503, 504)

_LAUNCH_MAY_EXIST = (
    "The launch may have been created before the answer was lost. Call hpc_app_list to "
    "check before trying again, so a second job is not started."
)
_STOP_MAY_HAVE_ARRIVED = (
    "The stop may have reached the server before the answer was lost. Call hpc_app_status "
    "to see whether the launch is stopping before trying again."
)

# `call(method, endpoint, **kwargs)` returns (HTTP status, parsed body).
Call = Callable[..., Tuple[int, object]]

# The box exactly as the Foundry Connect consent page labels it.
APP_EXECUTION_LABEL = "Run code in my cluster notebooks"

_RECONNECT = (
    "This connection may not run apps. Reconnect Foundry Connect to your assistant and tick "
    f'"{APP_EXECUTION_LABEL}", then try again.'
)


def _fail(error: str, reason: str, **extra):
    raise ToolError(json.dumps({"error": error, "reason": reason, **extra}))


def _request(call: Call, method: str, endpoint: str, may_have_arrived: str = "", **kwargs):
    try:
        return call(method, endpoint, **kwargs)
    except RequestFailed as e:
        message = e.message
        if e.may_have_arrived:
            message = f"{message} {may_have_arrived or 'Try again.'}"
        _fail(message, e.reason)


def _refused(body, status: int, fallback_reason: str, fallback_message: str, **extra):
    """Raise a ToolError from a refusal, keeping the server's reason and sentence."""
    body = body if isinstance(body, dict) else {}
    error_code = body.get("error")
    if status == 403 and error_code == "execution_not_granted":
        _fail(_RECONNECT, "execution_not_granted", http_status=status)
    reason = body.get("reason") or error_code or fallback_reason
    message = body.get("detail") or body.get("message") or fallback_message
    _fail(message, reason, http_status=status, **extra)


def _outcome_unknown(body, status: int, message: str):
    """Raise outcome_unknown when a write got a gateway answer instead of the backend's.

    A 5xx counts as the backend's refusal only when it carries a typed reason. A
    generic error handler body such as {"error": "Internal Server Error"} may follow
    a launch row that was already written, so it stays unknown.
    """
    typed = isinstance(body, dict) and bool(body.get("reason"))
    if status in _GATEWAY_STATUSES or (status >= 500 and not typed):
        _fail(
            f"Foundry Connect did not answer (HTTP {status}). {message}",
            "outcome_unknown",
            http_status=status,
        )


def _page_link(web_base: str) -> str:
    return f"{web_base}/apps/cluster-launches"


# ---------------------------------------------------------------- nothing secret in an answer

# A key that can hold a login secret, or an address the backend builds for a browser to
# sign in with. Answers point to open_link instead, which is a plain page link.
_SECRET_KEY = re.compile(r"token|ticket|cookie|secret|password|authorization|credential", re.IGNORECASE)
_ADDRESS_KEYS = {"url", "accessurl", "access_url", "appurl", "app_url", "href"}
_SECRET_QUERY = re.compile(r"[?&#](?:t|token|ticket|key|secret|sig|signature|auth|access_token)\w*=", re.IGNORECASE)
_REMOVED = "[removed: use open_link]"


def _scrub(node):
    """A copy of an answer with every secret-bearing key and query string taken out."""
    if isinstance(node, dict):
        clean = {}
        for key, value in node.items():
            lowered = str(key).lower()
            if _SECRET_KEY.search(lowered) or lowered in _ADDRESS_KEYS:
                continue
            clean[key] = _scrub(value)
        return clean
    if isinstance(node, list):
        return [_scrub(item) for item in node]
    if isinstance(node, str) and _SECRET_QUERY.search(node):
        return _REMOVED
    return node


# ---------------------------------------------------------------- next_step

_ASK_AGAIN = "ask before launching again (a new launch uses cluster time)."
_END_NEXT = {
    "wall_time": f"ended at walltime: {_ASK_AGAIN}",
    "idle": f"ended after sitting idle: {_ASK_AGAIN}",
    "user_stopped": f"was stopped: {_ASK_AGAIN}",
    "failed_to_start": "failed to start: tell the person why, and ask before launching again.",
}


def _next_step(launch) -> str:
    launch = launch if isinstance(launch, dict) else {}
    state = launch.get("state")
    if state == "running":
        return "running: use app_execute to work in it, or give the person open_link to open it."
    if state in ("requested", "queued", "starting"):
        return "not running yet: call hpc_app_status again in a few seconds. Do not launch again."
    if state == "stopping":
        return "stopping: call hpc_app_status until it has ended. Do not launch again unless the person asks."
    if state == "ended":
        return _END_NEXT.get(launch.get("endReason")) or f"ended: {_ASK_AGAIN}"
    return "call hpc_app_status to read its state."


def _launch_answer(launch, web_base: str) -> dict:
    launch = _scrub(launch if isinstance(launch, dict) else {})
    return {
        "launch": launch,
        "mounts": launch.get("mounts", []),
        "open_in_foundry_connect": _page_link(web_base),
        "next_step": _next_step(launch),
    }


def _data_root_requests(data_roots) -> List[dict]:
    if data_roots is None:
        return []
    if not isinstance(data_roots, list):
        _fail("data_roots must be a list of data root names.", "invalid_argument")
    requests_out = []
    for entry in data_roots:
        if isinstance(entry, str) and entry.strip():
            requests_out.append({"name": entry.strip()})
        elif isinstance(entry, dict) and isinstance(entry.get("name"), str):
            requests_out.append(entry)
        else:
            _fail("Each data root is a name, or an object with a name.", "invalid_argument")
    return requests_out


def _bounded(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        _fail(f"{name} must be a positive whole number.", "invalid_argument")
    return value


def _optional_size(value, name: str) -> Optional[int]:
    """None for 0 (omitted, so the server picks the size), else a validated positive number."""
    if isinstance(value, int) and not isinstance(value, bool) and value == 0:
        return None
    return _bounded(value, name)


def launch(
    call: Call,
    web_base: str,
    app: str,
    run_environment_id: int,
    data_roots,
    cpus: int,
    memory_mb: int,
    wall_minutes: int,
) -> str:
    # Reject a bad number or root before any request is sent.
    _data_root_requests(data_roots)
    _optional_size(cpus, "cpus")
    _optional_size(memory_mb, "memory_mb")
    _optional_size(wall_minutes, "wall_minutes")
    created = _create_launch(
        call, _read_options(call), app, run_environment_id, data_roots, cpus, memory_mb, wall_minutes
    )
    if isinstance(created, _NeedsChoice):
        return json.dumps(created.answer, indent=2)
    return json.dumps(_launch_answer(created.launch, web_base), indent=2)


def _read_options(call: Call) -> dict:
    status, options = _request(call, "GET", f"{LAUNCHES}/options", retry=True)
    if status != 200:
        _refused(options, status, "options_failed", "Could not read your cluster app options.")
    return options if isinstance(options, dict) else {}


class _NeedsChoice:
    def __init__(self, answer: dict):
        self.answer = answer


class _Created:
    def __init__(self, launch, chosen: dict):
        self.launch = launch
        self.chosen = chosen


def _choose_environment(options: dict, run_environment_id: int):
    """The run environment to use, or _NeedsChoice when the person must pick one."""
    environments = options.get("environments") or []
    if run_environment_id:
        chosen = next((e for e in environments if e.get("profileClusterId") == run_environment_id), None)
        if chosen is None:
            _fail(
                "That run environment is not one you can launch apps on.",
                "run_environment_unavailable",
                environments=environments,
            )
        return chosen
    if len(environments) == 1:
        return environments[0]
    if not environments:
        _fail(
            "You have no run environment with cluster apps turned on.",
            "no_run_environment",
        )
    # More than one: the assistant asks the person, then calls again with the id.
    return _NeedsChoice(
        {
            "needs_choice": "run_environment_id",
            "message": "Ask the person which run environment to use, then call again with run_environment_id.",
            "environments": environments,
        }
    )


def _find_app_row(apps: list, wanted_app: str) -> Optional[dict]:
    return next(
        (a for a in apps if str(a.get("kind", "")).lower() == wanted_app or str(a.get("name", "")).lower() == wanted_app),
        None,
    )


def _create_launch(
    call: Call,
    options: dict,
    app: str,
    run_environment_id: int,
    data_roots,
    cpus: int,
    memory_mb: int,
    wall_minutes: int,
):
    """The one launch path: validates, picks the environment and app, and POSTs.

    Shared by hpc_app_launch and notebook_open. Returns _NeedsChoice when the person must
    pick a run environment, else _Created with the server's launch.
    """
    wanted_app = (app or "marimo").strip().lower()
    roots = _data_root_requests(data_roots)
    body = {"dataRoots": roots}
    # A size left at 0 stays out of the body: the server then uses the app's own declared
    # size, else its kind default. An explicit value is sent unchanged (the server refuses
    # one below the app's minimum, it never raises it).
    for key, value, name in (
        ("cpus", cpus, "cpus"),
        ("memoryMb", memory_mb, "memory_mb"),
        ("wallMinutes", wall_minutes, "wall_minutes"),
    ):
        size = _optional_size(value, name)
        if size is not None:
            body[key] = size

    apps = options.get("apps") or []

    chosen = _choose_environment(options, run_environment_id)
    if isinstance(chosen, _NeedsChoice):
        return chosen

    app_row = _find_app_row(apps, wanted_app)
    if app_row is None:
        _fail(
            f"No launchable app named {wanted_app}.",
            "app_not_available",
            apps=apps,
        )

    body["appId"] = app_row["appId"]
    body["profileClusterId"] = chosen["profileClusterId"]
    # Not retried: a launch has no key, so a retry could start a second job.
    status, created = _request(
        call,
        "POST",
        LAUNCHES,
        data=body,
        may_have_arrived=_LAUNCH_MAY_EXIST,
    )
    if status not in (200, 201):
        _outcome_unknown(created, status, _LAUNCH_MAY_EXIST)
        extra = {}
        reason = created.get("reason") if isinstance(created, dict) else None
        if reason == "resources_exceed_caps" and isinstance(chosen.get("limits"), dict):
            # Hand the environment's limits back so the request can be lowered to fit.
            extra["limits"] = chosen["limits"]
        _refused(created, status, "launch_refused", "The app could not be launched.", **extra)
    return _Created(created, chosen)


def _launch_rows(call: Call) -> list:
    status, body = _request(call, "GET", LAUNCHES, retry=True)
    if status != 200:
        _refused(body, status, "list_failed", "Could not list your cluster apps.")
    return [_scrub(row) for row in body if isinstance(row, dict)] if isinstance(body, list) else []


def _kind_of(launch: dict, options: dict) -> str:
    """The app kind of a launch: from the options' app list by appId, else from its name."""
    for app_row in options.get("apps") or []:
        if app_row.get("appId") == launch.get("appId") and app_row.get("kind"):
            return str(app_row["kind"]).lower()
    name = str(launch.get("appName") or "").lower()
    for kind in ("marimo", "jupyter", "shiny", "rstudio", "dash"):
        if kind in name:
            return kind
    return ""


def _environment_name(launch: dict, options: dict) -> Optional[str]:
    for env in options.get("environments") or []:
        if env.get("profileClusterId") == launch.get("profileClusterId"):
            return env.get("name")
    return None


def _try_options(call: Call) -> dict:
    """The launch options, or {} when they cannot be read (a read of names must not fail a list)."""
    try:
        return _read_options(call)
    except ToolError:
        return {}


def list_launches(call: Call, web_base: str) -> str:
    rows = _launch_rows(call)
    options = _try_options(call)
    for row in rows:
        kind = _kind_of(row, options)
        if kind:
            row["app_kind"] = kind
        name = _environment_name(row, options)
        if name:
            row["run_environment"] = name
    running = [r for r in rows if r.get("state") == "running"]
    if running:
        next_step = (
            "a launch is running: call notebook_open to reuse it, or app_execute to work in it. "
            "Do not launch another one."
        )
    elif any(r.get("state") != "ended" for r in rows):
        next_step = "a launch is on its way: call notebook_open or hpc_app_status until it runs. Do not launch again."
    else:
        next_step = "nothing is running: call notebook_open to start one (confirm the environment and resources first)."
    return json.dumps(
        {"launches": rows, "open_in_foundry_connect": _page_link(web_base), "next_step": next_step},
        indent=2,
    )


def _check_launch_id(launch_id: str) -> str:
    launch_id = launch_id.strip() if isinstance(launch_id, str) else ""
    if not _LAUNCH_ID.fullmatch(launch_id):
        _fail("launch_id must be a launch id as hpc_app_launch or hpc_app_list returned it.", "invalid_launch_id")
    return launch_id


def status_of(call: Call, web_base: str, launch_id: str) -> str:
    launch_id = _check_launch_id(launch_id)
    status, body = _request(call, "GET", f"{LAUNCHES}/{launch_id}", retry=True)
    if status != 200:
        _refused(body, status, "status_failed", "Could not read that launch.")
    return json.dumps(_launch_answer(body, web_base), indent=2)


def stop(call: Call, web_base: str, launch_id: str) -> str:
    launch_id = _check_launch_id(launch_id)
    status, body = _request(
        call, "POST", f"{LAUNCHES}/{launch_id}/stop", may_have_arrived=_STOP_MAY_HAVE_ARRIVED
    )
    if status not in (200, 202):
        _outcome_unknown(body, status, _STOP_MAY_HAVE_ARRIVED)
        _refused(body, status, "stop_failed", "Could not stop that launch.")
    # 202 answers with the launch as it is: stopping, or already ended.
    return json.dumps(_launch_answer(body, web_base), indent=2)


# ---------------------------------------------------------------- notebook operations

# Same shapes as the backend validates (common/src/api/hpcApp.ts).
_OP_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
_NOTEBOOK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.py")
OPERATIONS = (
    "execute", "cells", "create_cell", "edit_cell", "run_cell", "delete_cell", "status", "interrupt",
)
_SHA256 = re.compile(r"[0-9a-f]{64}")

# One POST or GET waits this long on the server, under the 60 s gateway and client limits.
_SERVER_WAIT_SECONDS = 25
_MAX_STATUS_WAIT_SECONDS = 50
_MAX_TIMEOUT_SECONDS = 3600
# The whole app_execute call stays under the same 60 s limits; longer waits go
# through app_operation_status, one bounded call at a time.
_MAX_TOTAL_WAIT_SECONDS = 50

_OUTCOME_UNKNOWN_NEXT = (
    "The result of this operation was lost, so it may or may not have run. Do not run it again. "
    "Call app_execute with op=cells to read the notebook as it is now, check whether the change "
    "landed, and ask the person before doing anything else."
)
_CONFLICT_NEXT = (
    "The cell changed since you last read it, or the person is editing it. Nothing of yours was "
    "written. Show the person their cell from the answer, ask how to proceed, then read the cells "
    "again before editing."
)
_CONFLICT_AFTER_WRITE_NEXT = (
    "Your write was applied, but the cell was also changed by someone else at about the same "
    "time, so one change replaced the other. Do not write it again. Show the person the cell's "
    "current code from the answer and ask how to proceed, then read the cells again before editing."
)
_APPLIED_NEXT = (
    "The cell change was saved; only the run did not finish (see runState and runReason). Do not "
    "create or edit the cell again. Read the cells with op=cells, then use run_cell if it should run."
)
_ANSWER_KEYS = (
    "op", "state", "reason", "truncated", "outputBytes", "events", "result", "replayed",
    "outputRetained", "sessionRestarted",
)


def _running_next(op_id: str) -> str:
    return (
        f"Still running in the background. Call app_operation_status with launch_id and "
        f"op_id {op_id} to wait for the result. Do not start the same operation again."
    )


def _op_fail(error: str, reason: str, op_id: str, **extra):
    _fail(error, reason, op_id=op_id, **extra)


def _op_refused(body, status: int, op_id: str, fallback_reason: str, fallback_message: str):
    body = body if isinstance(body, dict) else {}
    if status == 403 and body.get("error") == "execution_not_granted":
        _op_fail(_RECONNECT, "execution_not_granted", op_id, http_status=status)
    reason = body.get("reason") or body.get("error") or fallback_reason
    message = body.get("detail") or body.get("message") or fallback_message
    _op_fail(message, reason, op_id, http_status=status)


# The declared media type of image content must match its bytes, or a model API
# refuses the whole answer. The format is read from the bytes, never from the
# output's type: a cell thumbnail is always JPEG whatever the original figure was.
_IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def _image_format(raw: bytes):
    for signature, name in _IMAGE_SIGNATURES:
        if raw.startswith(signature):
            return name
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


_DATA_URL = re.compile(r"data:[\w.+/-]*(?:;[\w.+=-]+)*;base64,", re.IGNORECASE)


def _decode(data):
    """Bytes of bare base64 or a base64 data URL, or None when it is neither."""
    if not isinstance(data, str) or not data:
        return None
    prefix = _DATA_URL.match(data[:256])
    if prefix:
        data = data[prefix.end():]
    try:
        return base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        return None


def _take_images(node, images: list):
    """Replace each image payload in the answer with a marker and collect it as Image content."""
    if isinstance(node, list):
        for item in node:
            _take_images(item, images)
        return
    if not isinstance(node, dict):
        return
    mimetype = node.get("mimetype") or node.get("type")
    is_image_event = node.get("t") == "image" or str(mimetype or "").startswith("image/")
    for field in ("data", "thumbnail"):
        if field in node and (is_image_event or field == "thumbnail"):
            raw = _decode(node[field])
            image_format = _image_format(raw) if raw is not None else None
            if image_format is not None:
                images.append(Image(data=raw, format=image_format))
                node[field] = "[image attached]"
    for value in node.values():
        _take_images(value, images)


def _operation_answer(body, op_id: str):
    """The tool answer for an ended or running operation: JSON text, plus images when there are any."""
    body = body if isinstance(body, dict) else {}
    state = body.get("state")
    answer = {"op_id": op_id}
    if state in ("reserved", "running", None):
        answer.update({"state": "running", "next_step": _running_next(op_id)})
        return json.dumps(answer, indent=2)
    answer.update({name: body[name] for name in _ANSWER_KEYS if name in body})
    result = body.get("result") if isinstance(body.get("result"), dict) else {}
    if state == "outcome_unknown":
        answer["next_step"] = _OUTCOME_UNKNOWN_NEXT
    elif state == "conflict":
        after_write = body.get("reason") == "conflict_after_write"
        answer["next_step"] = _CONFLICT_AFTER_WRITE_NEXT if after_write else _CONFLICT_NEXT
    elif result.get("applied") is True:
        answer["next_step"] = _APPLIED_NEXT
    images: list = []
    _take_images(answer, images)
    text = json.dumps(answer, indent=2)
    return [text, *images] if images else text


def _operation_args(op, code, cell_id, expected_code_sha256, after, run) -> dict:
    def need(ok: bool, message: str):
        if not ok:
            _fail(message, "invalid_argument")

    has_code = isinstance(code, str) and code != ""
    has_cell = isinstance(cell_id, str) and cell_id.strip() != ""
    has_sha = isinstance(expected_code_sha256, str) and bool(_SHA256.fullmatch(expected_code_sha256))
    if op == "execute":
        need(has_code, "execute needs code.")
        return {"code": code}
    if op == "create_cell":
        need(has_code, "create_cell needs code.")
        args = {"code": code, "run": bool(run)}
        if isinstance(after, str) and after.strip():
            args["after"] = after.strip()
        return args
    if op == "edit_cell":
        need(has_cell and has_code, "edit_cell needs cell_id and code.")
        need(has_sha, "edit_cell needs expected_code_sha256, the codeSha256 from the last cells read.")
        return {"cellId": cell_id.strip(), "code": code, "expectedCodeSha256": expected_code_sha256, "run": bool(run)}
    if op == "run_cell":
        need(has_cell, "run_cell needs cell_id.")
        return {"cellId": cell_id.strip()}
    if op == "delete_cell":
        need(has_cell, "delete_cell needs cell_id.")
        need(has_sha, "delete_cell needs expected_code_sha256, the codeSha256 from the last cells read.")
        return {"cellId": cell_id.strip(), "expectedCodeSha256": expected_code_sha256}
    return {}


def _int_between(value, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        _fail(f"{name} must be a whole number from {low} to {high}.", "invalid_argument")
    return value


def execute(
    call: Call,
    launch_id: str,
    op: str,
    op_id: str,
    notebook: str,
    code: str,
    cell_id: str,
    expected_code_sha256: str,
    after: str,
    run: bool,
    timeout_seconds: int,
    wait_seconds: int,
):
    launch_id = _check_launch_id(launch_id)
    if op not in OPERATIONS:
        _fail(f"op must be one of: {', '.join(OPERATIONS)}.", "invalid_argument")
    op_id = op_id.strip() if isinstance(op_id, str) else ""
    if not op_id:
        op_id = uuid.uuid4().hex
    elif not _OP_ID.fullmatch(op_id):
        _fail("op_id must be 8 to 64 letters, digits, underscores or hyphens.", "invalid_argument")
    notebook = notebook or "notebook.py"
    if not isinstance(notebook, str) or not _NOTEBOOK.fullmatch(notebook):
        _fail("notebook must be a .py file name directly under /workspace.", "invalid_argument")
    timeout_seconds = _int_between(timeout_seconds, "timeout_seconds", 1, _MAX_TIMEOUT_SECONDS)
    wait_seconds = _int_between(wait_seconds, "wait_seconds", 0, _MAX_TOTAL_WAIT_SECONDS)
    args = _operation_args(op, code, cell_id, expected_code_sha256, after, run)

    body = {
        "opId": op_id,
        "op": op,
        "notebook": notebook,
        "args": args,
        "waitSeconds": min(_SERVER_WAIT_SECONDS, wait_seconds),
        "timeoutSeconds": timeout_seconds,
    }
    lost = (
        f"The answer was lost. The operation may have started. Call app_operation_status with "
        f"op_id {op_id} to read its result. Do not start it again."
    )
    endpoint = f"{LAUNCHES}/{launch_id}/operations"
    # Safe to retry: the server keys the operation on op_id and replays the stored record.
    try:
        status, answer = call("POST", endpoint, data=body, retry=True)
    except RequestFailed as e:
        if e.may_have_arrived:
            _op_fail(f"{e.message} {lost}", "outcome_unknown", op_id)
        _op_fail(e.message, e.reason, op_id)
    if status in _GATEWAY_STATUSES or (status >= 500 and not (isinstance(answer, dict) and answer.get("reason"))):
        _op_fail(f"Foundry Connect did not answer (HTTP {status}). {lost}", "outcome_unknown", op_id, http_status=status)
    if status == 200:
        return _operation_answer(answer, op_id)
    if status != 202:
        _op_refused(answer, status, op_id, "operation_refused", "The operation was refused.")

    waited = min(_SERVER_WAIT_SECONDS, wait_seconds)
    while waited < wait_seconds:
        step = min(_SERVER_WAIT_SECONDS, wait_seconds - waited)
        polled = _poll(call, launch_id, op_id, step)
        if polled is not None:
            return polled
        waited += step
    return _operation_answer({"state": "running"}, op_id)


def _status_unread_next(op_id: str) -> str:
    return (
        f"Its state could not be read, so it may still be running or may have ended. Call "
        f"app_operation_status with launch_id and op_id {op_id} to read it. Do not start the "
        f"same operation again."
    )


def _poll(call: Call, launch_id: str, op_id: str, wait: int):
    """One wait on an operation: its answer when it ended, None while it still runs.

    A lost answer on this read says nothing about the operation itself, which is
    keyed by op_id and may still run, so it is never reported as a refusal.
    """
    try:
        status, body = call(
            "GET", f"{LAUNCHES}/{launch_id}/operations/{op_id}", params={"waitSeconds": wait}, retry=True
        )
    except RequestFailed as e:
        _op_fail(f"{e.message} {_status_unread_next(op_id)}", e.reason, op_id)
    typed = isinstance(body, dict) and bool(body.get("reason"))
    if status in _GATEWAY_STATUSES or (status >= 500 and not typed):
        _op_fail(
            f"Foundry Connect did not answer (HTTP {status}). {_status_unread_next(op_id)}",
            "operation_status_unavailable",
            op_id,
            http_status=status,
        )
    if status == 202:
        return None
    if status == 200:
        return _operation_answer(body, op_id)
    _op_refused(body, status, op_id, "operation_status_failed", "Could not read that operation.")


def operation_status(call: Call, launch_id: str, op_id: str, wait_seconds: int):
    launch_id = _check_launch_id(launch_id)
    op_id = op_id.strip() if isinstance(op_id, str) else ""
    if not _OP_ID.fullmatch(op_id):
        _fail("op_id must be the op_id app_execute returned.", "invalid_argument")
    wait_seconds = _int_between(wait_seconds, "wait_seconds", 0, _MAX_STATUS_WAIT_SECONDS)
    polled = _poll(call, launch_id, op_id, wait_seconds)
    return polled if polled is not None else _operation_answer({"state": "running"}, op_id)


# ---------------------------------------------------------------- notebook_open

# Kinds the cluster can launch today, and the one that can run code for an assistant.
CLUSTER_KINDS = ("marimo", "jupyter", "shiny")
EXECUTABLE_KINDS = ("marimo",)
# The server refuses these at launch with app_kind_not_supported.
UNSUPPORTED_KINDS = ("rstudio", "dash", "generic")

# Last fallback when neither the caller nor the app declares a size. The server uses its own
# kind default when a field is left out of a launch, so this only feeds the cost estimate.
_DEFAULT_CPUS = 1
_DEFAULT_MEMORY_MB = 4096
_DEFAULT_WALL_MINUTES = 60

_LIVE_STATES = ("requested", "queued", "starting", "running")
# One call waits about this long for a launch to run, under the 60 s gateway and client limits.
_OPEN_WAIT_SECONDS = 50
_OPEN_POLL_SECONDS = 3

# The launch notebook_open last answered with, per caller, in this server process.
# Value: (launch id, app kind). Only a hint: it is checked against the server before use.
_LAST_NOTEBOOK: dict = {}


def forget_notebooks() -> None:
    _LAST_NOTEBOOK.clear()


def caller_key(hostname, auth) -> str:
    """A stable key for one caller on one server. The login is hashed, never stored or shown."""
    raw = f"{hostname or ''}|{auth or ''}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _not_supported(kind: str) -> dict:
    return {
        "state": "not_supported",
        "reason": "app_kind_not_supported",
        "app": kind,
        "message": f"{kind} is not available on the cluster yet. marimo, jupyter and shiny are.",
        "next_step": "Tell the person that, and offer marimo or jupyter instead. Do not launch anything.",
    }


def _ends_at(launch: dict) -> Optional[str]:
    started = launch.get("runningAt")
    minutes = launch.get("wallMinutes")
    if not isinstance(started, str) or isinstance(minutes, bool) or not isinstance(minutes, int):
        return None
    try:
        when = datetime.fromisoformat(started.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when + timedelta(minutes=minutes)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _notebook_next_step(launch: dict, kind: str) -> str:
    state = launch.get("state")
    if state == "running":
        if kind in EXECUTABLE_KINDS:
            return (
                "running: open open_link in your built in browser now if you have a browser tool "
                "(navigate to it; it signs in through the browser session and opens the notebook as "
                "editor), otherwise give the person open_link. Then use app_execute (op cells first, "
                "then create_cell or edit_cell) for every edit the person asks for, without asking "
                "which notebook (launch_id can be left out). Share no other address."
            )
        return f"running: running code is not supported for {kind} yet. Give the person open_link to open it."
    if state in ("requested", "queued", "starting"):
        return "starting: call notebook_open again (it reuses this launch, it never starts a second one). Do not launch again."
    return _next_step(launch)


def _notebook_block(launch: dict, options: dict, web_base: str, kind: str, reused: bool) -> dict:
    launch_id = launch.get("launchId")
    block = {
        "launch_id": launch_id,
        "app": kind,
        "state": launch.get("state"),
        "reused": reused,
        "run_environment_id": launch.get("profileClusterId"),
        "run_environment": _environment_name(launch, options),
        "cpus": launch.get("cpus"),
        "memory_mb": launch.get("memoryMb"),
        "wall_minutes": launch.get("wallMinutes"),
    }
    if launch.get("endReason"):
        block["end_reason"] = launch["endReason"]
    ends_at = _ends_at(launch)
    if ends_at:
        block["ends_at"] = ends_at
    block["open_link"] = _open_link(web_base, f"cluster-app:{launch_id}")
    block["can_run_code"] = kind in EXECUTABLE_KINDS
    block["next_step"] = _notebook_next_step(launch, kind)
    return block


def _wait_until_running(call: Call, launch: dict) -> dict:
    """Poll the launch for about 50 seconds. Returns the last view read."""
    waited = 0
    while launch.get("state") in ("requested", "queued", "starting") and waited < _OPEN_WAIT_SECONDS:
        time.sleep(_OPEN_POLL_SECONDS)
        waited += _OPEN_POLL_SECONDS
        status, body = _request(call, "GET", f"{LAUNCHES}/{launch.get('launchId')}", retry=True)
        if status != 200:
            _refused(body, status, "status_failed", "Could not read that launch.")
        if isinstance(body, dict):
            launch = _scrub(body)
    return launch


def _reusable(rows: list, options: dict, kind: str, run_environment_id: int) -> Optional[dict]:
    """The caller's running (else starting) launch of this kind, newest first."""
    matches = [
        row
        for row in rows
        if row.get("state") in _LIVE_STATES
        and _kind_of(row, options) == kind
        and (not run_environment_id or row.get("profileClusterId") == run_environment_id)
    ]
    matches.sort(key=lambda row: row.get("state") != "running")
    return matches[0] if matches else None


def _effective_size(explicit, declared, fallback: int) -> int:
    """The explicit value, else the app's declared one, else the kind default."""
    if explicit:
        return explicit
    if isinstance(declared, int) and not isinstance(declared, bool) and declared > 0:
        return declared
    return fallback


def _needs_confirmation(options: dict, kind: str, run_environment_id: int, cpus: int, memory_mb: int, wall_minutes: int) -> str:
    """The answer when nothing is reusable and the call did not confirm a new launch. Sends nothing."""
    chosen = _choose_environment(options, run_environment_id)
    if isinstance(chosen, _NeedsChoice):
        return json.dumps({"state": "needs_choice", **chosen.answer}, indent=2)
    _optional_size(cpus, "cpus")
    _optional_size(memory_mb, "memory_mb")
    _optional_size(wall_minutes, "wall_minutes")
    app_row = _find_app_row(options.get("apps") or [], kind) or {}
    cpus = _effective_size(cpus, app_row.get("appCpus"), _DEFAULT_CPUS)
    memory_mb = _effective_size(memory_mb, app_row.get("appMemoryMb"), _DEFAULT_MEMORY_MB)
    wall_minutes = _effective_size(wall_minutes, app_row.get("appWallMinutes"), _DEFAULT_WALL_MINUTES)
    hours = round(cpus * wall_minutes / 60, 2)
    return json.dumps(
        {
            "state": "needs_confirmation",
            "app": kind,
            "run_environment_id": chosen.get("profileClusterId"),
            "run_environment": chosen.get("name"),
            "cpus": cpus,
            "memory_mb": memory_mb,
            "wall_minutes": wall_minutes,
            "cpu_hours_at_most": hours,
            "next_step": (
                f"no {kind} launch is running and nothing was launched. A new one uses up to {hours} CPU "
                f"hours on {chosen.get('name')}. If the person's own message asked to start or open a "
                "notebook and named no resources above these values, that is the confirmation: call "
                "notebook_open again now with the same values and confirmed=true. Otherwise ask the "
                "person to confirm the run environment, cpus, memory and minutes first, then call "
                "notebook_open again with the same values and confirmed=true."
            ),
        },
        indent=2,
    )


def notebook_open(
    call: Call,
    web_base: str,
    caller: str,
    app: str,
    cpus: int,
    memory_mb: int,
    wall_minutes: int,
    run_environment_id: int,
    data_roots,
    confirmed: bool = False,
) -> str:
    kind = (app or "marimo").strip().lower()
    if kind in UNSUPPORTED_KINDS:
        return json.dumps(_not_supported(kind), indent=2)

    options = _read_options(call)
    rows = _launch_rows(call)
    launch = _reusable(rows, options, kind, run_environment_id or 0)
    reused = launch is not None
    if launch is None:
        if not confirmed:
            return _needs_confirmation(
                options,
                kind,
                run_environment_id,
                cpus,
                memory_mb,
                wall_minutes,
            )
        try:
            created = _create_launch(
                call,
                options,
                kind,
                run_environment_id,
                data_roots,
                cpus,
                memory_mb,
                wall_minutes,
            )
        except ToolError as e:
            try:
                reason = json.loads(str(e)).get("reason")
            except ValueError:
                reason = None
            if reason == "app_kind_not_supported":
                return json.dumps(_not_supported(kind), indent=2)
            raise
        if isinstance(created, _NeedsChoice):
            return json.dumps({"state": "needs_choice", **created.answer}, indent=2)
        launch = _scrub(created.launch if isinstance(created.launch, dict) else {})

    launch = _wait_until_running(call, launch)
    if launch.get("state") in _LIVE_STATES:
        _LAST_NOTEBOOK[caller] = (launch.get("launchId"), kind)
    return json.dumps(_notebook_block(launch, options, web_base, kind, reused), indent=2)


def _candidate(row: dict, options: dict) -> dict:
    return {
        "launch_id": row.get("launchId"),
        "app_kind": _kind_of(row, options),
        "state": row.get("state"),
        "run_environment_id": row.get("profileClusterId"),
        "run_environment": _environment_name(row, options),
        "cpus": row.get("cpus"),
        "memory_mb": row.get("memoryMb"),
        "wall_minutes": row.get("wallMinutes"),
    }


def _not_executable(launch_id: str, kind: str, web_base: str) -> str:
    return json.dumps(
        {
            "state": "not_supported",
            "reason": "app_kind_not_executable",
            "launch_id": launch_id,
            "app": kind,
            "message": f"Running code is not supported for {kind} yet.",
            "open_link": _open_link(web_base, f"cluster-app:{launch_id}"),
            "next_step": "Tell the person that, and give them open_link to open the app themselves.",
        },
        indent=2,
    )


def resolve_launch_id(call: Call, web_base: str, caller: str, launch_id: str):
    """(launch id, None) to go on with, or (None, JSON answer) when the caller must be asked.

    An explicit launch id is used as given. Otherwise the launch notebook_open last answered
    with is used while it still runs, else the caller's single running launch of a kind that
    can run code. Several or none answer needs_choice, never a guess.
    """
    if isinstance(launch_id, str) and launch_id.strip():
        return launch_id, None

    remembered = _LAST_NOTEBOOK.get(caller)
    if remembered:
        remembered_id, kind = remembered
        try:
            status, body = _request(call, "GET", f"{LAUNCHES}/{remembered_id}", retry=True)
        except ToolError:
            status, body = 0, None
        if status == 200 and isinstance(body, dict) and body.get("state") == "running":
            if kind in EXECUTABLE_KINDS:
                return remembered_id, None
            return None, _not_executable(remembered_id, kind, web_base)
        _LAST_NOTEBOOK.pop(caller, None)

    options = _read_options(call)
    running = [row for row in _launch_rows(call) if row.get("state") == "running"]
    executable = [row for row in running if _kind_of(row, options) in EXECUTABLE_KINDS]
    if len(executable) == 1:
        return executable[0]["launchId"], None
    if not executable and running:
        row = running[0]
        return None, _not_executable(row.get("launchId"), _kind_of(row, options), web_base)
    if executable:
        next_step = "Ask the person which notebook, then call again with launch_id."
    else:
        next_step = (
            "No notebook is running. Call notebook_open (confirm the environment and resources with "
            "the person first if it would start a new one), then call again."
        )
    return None, json.dumps(
        {
            "state": "needs_choice",
            "needs_choice": "launch_id",
            "candidates": [_candidate(row, options) for row in executable],
            "next_step": next_step,
        },
        indent=2,
    )
