"""
Saves that create a row send an `Idempotency-Key` header and retry an unconfirmed
outcome with the same key, so a dropped connection cannot make a second row.

The HTTP layer (`requests.request`) is mocked, so these hold the tools to the
exact request that leaves the client.
"""
import json
import re
from unittest.mock import MagicMock, patch

import pytest
import requests
from mcp.server.fastmcp.exceptions import ToolError

from src.foundry_mcp import server
from test.test_pipeline_tools import GRAPH_1777, _client as _pipeline_client

KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

PROCESS_DATA = {
    "name": "align",
    "summary": "Align reads",
    "menuGroupId": 4,
    "inputParameters": [],
    "outputParameters": [],
    "revisionComment": "first",
    "script": {"body": "echo hi", "language": "bash"},
    "permissionSettings": {"viewPermissions": 3},
}
PROCESS_ANSWER = {"id": 71, "process_group_id": 4, "name": "align"}


def _response(status, body):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = body
    return response


def _call_create_process():
    return server.create_process(PROCESS_DATA)


def _call_duplicate_process():
    return server.duplicate_process("12")


def _call_create_pipeline():
    return server.create_pipeline(
        name="GPU smoke check", pipeline_group_id=667, confirm_create=True, **GRAPH_1777
    )


# tool name, callable, the endpoint it saves to, the body the server answers on success
TOOLS = [
    ("create_process", _call_create_process, "/api/v1/process", PROCESS_ANSWER),
    ("duplicate_process", _call_duplicate_process, "/api/v1/process/12/duplicate", PROCESS_ANSWER),
    ("create_pipeline", _call_create_pipeline, "/api/pipeline/v1", {"id": 1779}),
]
TOOL_IDS = [t[0] for t in TOOLS]


def _run(call, answers, request_seconds=0, all_used=True):
    """
    Run a tool against a mocked transport that gives `answers` in turn (an
    exception is raised, a (status, body) pair is answered). Returns the output
    and the list of requests sent to the save endpoint.
    """
    client = _pipeline_client(created=None)
    client.auth.hostname = "https://foundry.example"
    client.auth.get_headers.return_value = {"Authorization": "Bearer test"}
    queue = list(answers)
    clock = [1000.0]

    def send(method, url, **kwargs):
        clock[0] += request_seconds
        step = queue.pop(0)
        if isinstance(step, Exception):
            raise step
        return _response(*step)

    with patch.object(server, "get_client", return_value=client), \
            patch("src.foundry_mcp.client.requests.request", side_effect=send) as sent, \
            patch("src.foundry_mcp.client.time.sleep", side_effect=lambda n: clock.__setitem__(0, clock[0] + n)), \
            patch("src.foundry_mcp.client.time.monotonic", side_effect=lambda: clock[0]):
        try:
            out = call()
        except ToolError as e:
            out = e
    assert not (queue and all_used), "the tool stopped before every mocked answer was used"
    return out, sent.call_args_list


def _key(request):
    return request.kwargs["headers"]["Idempotency-Key"]


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_the_save_sends_an_idempotency_key(name, call, endpoint, answer):
    out, requests_sent = _run(call, [(200, answer)])
    (request,) = requests_sent
    assert request.args[0] == "POST"
    assert request.args[1] == f"https://foundry.example{endpoint}"
    assert KEY_PATTERN.match(_key(request))
    assert request.kwargs["headers"]["Authorization"] == "Bearer test"
    assert not isinstance(out, ToolError)
    saved = json.loads(out)
    assert saved.get("id") == 71 or saved.get("pipeline_id") == 1779


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
@pytest.mark.parametrize(
    "lost",
    [requests.ConnectionError("reset"), requests.Timeout("slow"), (502, None), (504, None)],
    ids=["dropped", "timeout", "502", "504"],
)
def test_a_lost_answer_is_retried_with_the_same_key(name, call, endpoint, answer, lost):
    out, requests_sent = _run(call, [lost, (200, answer)])
    assert len(requests_sent) == 2
    assert _key(requests_sent[0]) == _key(requests_sent[1])
    assert not isinstance(out, ToolError)


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_two_calls_use_different_keys(name, call, endpoint, answer):
    _, first = _run(call, [(200, answer)])
    _, second = _run(call, [(200, answer)])
    assert _key(first[0]) != _key(second[0])


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_a_key_already_used_for_another_save_names_the_saved_id(name, call, endpoint, answer):
    conflict = {"message": "An earlier attempt with this save key was already saved, with different content.",
                "code": 1042, "savedId": 88}
    out, requests_sent = _run(call, [(409, conflict)])
    assert len(requests_sent) == 1
    assert isinstance(out, ToolError)
    detail = json.loads(str(out))
    assert detail["saved_id"] == 88
    assert "88" in detail["error"]
    assert "different save" in detail["error"]


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_a_save_still_running_is_retried_with_the_same_key(name, call, endpoint, answer):
    busy = {"message": "This save is still being saved. Try again in a moment."}
    out, requests_sent = _run(call, [(409, busy), (409, busy), (200, answer)])
    assert len(requests_sent) == 3
    assert len({_key(r) for r in requests_sent}) == 1
    assert not isinstance(out, ToolError)


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_a_save_that_stays_busy_gives_up_with_an_error(name, call, endpoint, answer):
    busy = {"message": "This save is still being saved. Try again in a moment."}
    out, requests_sent = _run(call, [(409, busy)] * 5)
    assert len(requests_sent) == 5
    assert isinstance(out, ToolError)
    assert "still being saved" in str(out)


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_another_refusal_is_not_retried(name, call, endpoint, answer):
    out, requests_sent = _run(call, [(409, {"message": "Name already taken"})])
    assert len(requests_sent) == 1
    assert isinstance(out, ToolError)
    assert "Name already taken" in json.loads(str(out))["error"]
    assert "may have been made" not in str(out)


def test_a_pipeline_save_that_carries_an_id_is_unchanged():
    # An update posts the whole pipeline with its id; the server ignores the key.
    # The tool still goes through the same call and gets the saved id back.
    client = _pipeline_client(created=None)
    client.auth.hostname = "https://foundry.example"
    client.auth.get_headers.return_value = {}
    with patch.object(server, "get_client", return_value=client), \
            patch("src.foundry_mcp.client.requests.request", return_value=_response(200, {"id": 1777})) as sent:
        body = server._keyed_save("POST", "/api/pipeline/v1", {"id": 1777, "name": "x"})
    assert body == {"id": 1777}
    assert sent.call_args.kwargs["json"] == {"id": 1777, "name": "x"}
    assert KEY_PATTERN.match(sent.call_args.kwargs["headers"]["Idempotency-Key"])


def test_a_busy_409_is_retried_only_for_a_call_that_sent_a_key():
    from src.foundry_mcp.client import request_json

    busy = {"message": "This save is still being saved. Try again in a moment."}
    client = MagicMock()
    client.auth.hostname = "https://foundry.example"
    client.auth.get_headers.return_value = {}
    with patch("src.foundry_mcp.client.requests.request", return_value=_response(409, busy)) as sent, \
            patch("src.foundry_mcp.client.time.sleep"):
        status, _ = request_json(client, "POST", "/api/v1/process", data={}, retry=True, attempts=3)
    assert status == 409
    assert sent.call_count == 1


CAUTION = "may have been made"
BUSY = {"message": "This save is still being saved. Try again in a moment."}


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
@pytest.mark.parametrize(
    "last",
    [(502, None), (504, None), (409, BUSY), requests.ConnectionError("reset")],
    ids=["502", "504", "busy", "dropped"],
)
def test_giving_up_says_the_save_may_have_been_made(name, call, endpoint, answer, last):
    out, requests_sent = _run(call, [last] * 5)
    assert len(requests_sent) == 5
    assert isinstance(out, ToolError)
    message = json.loads(str(out))["error"]
    assert CAUTION in message
    assert "list_" in message


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_a_lost_answer_then_a_used_key_still_names_the_saved_id(name, call, endpoint, answer):
    conflict = {"message": "used", "code": 1042, "savedId": 91}
    out, requests_sent = _run(call, [requests.ConnectionError("reset"), (409, conflict)])
    assert _key(requests_sent[0]) == _key(requests_sent[1])
    assert json.loads(str(out))["saved_id"] == 91


@pytest.mark.parametrize("call", [_call_create_process, _call_duplicate_process], ids=["create_process", "duplicate_process"])
def test_an_unreadable_answer_after_a_save_says_the_save_succeeded(call):
    out, requests_sent = _run(call, [(200, {"id": 55, "unexpected": True})])
    assert len(requests_sent) == 1
    detail = json.loads(str(out))
    assert detail["saved"] is True
    assert detail["saved_id"] == 55
    assert "55" in detail["response"]
    assert "succeeded" in detail["error"]


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_an_answer_that_is_not_an_object_after_a_save_says_the_save_succeeded(name, call, endpoint, answer):
    out, _ = _run(call, [(200, ["not", "an", "object"])])
    detail = json.loads(str(out))
    assert detail["saved"] is True
    assert "not a JSON object" in detail["error"]
    assert "not" in detail["response"]


@pytest.mark.parametrize("name,call,endpoint,answer", TOOLS, ids=TOOL_IDS)
def test_retrying_stops_at_the_deadline(name, call, endpoint, answer):
    # Each request takes 50 seconds: a third attempt could not start inside the 90 second budget.
    out, requests_sent = _run(call, [(502, None)] * 5, request_seconds=50, all_used=False)
    assert len(requests_sent) == 2
    assert isinstance(out, ToolError)
    assert CAUTION in json.loads(str(out))["error"]


def test_the_keyed_client_refuses_query_parameters_and_files():
    client = server._KeyedSaveClient()
    with pytest.raises(ValueError):
        client.call("POST", "/api/pipeline/v1", params={"a": 1})
    with pytest.raises(ValueError):
        client.call("POST", "/api/pipeline/v1", files={"f": b""})
