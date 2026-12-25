"""create_process and update_process carry the model databases a process needs.

The SDK's ProcessConfig has no modelDatabases field, so validating through it
silently dropped the list. These tests pin the request bodies, the server's
refusals reaching the caller, and a save that did not store the list saying so.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from foundry_mcp import server
from foundry_mcp.server import ToolError

PROCESS_DATA = {
    "name": "fold",
    "summary": "Fold",
    "menuGroupId": 4,
    "inputParameters": [],
    "outputParameters": [],
    "revisionComment": "first",
    "script": {"body": "echo hi", "header": "", "footer": "", "language": "bash"},
    "permissionSettings": {"viewPermissions": 3},
}

ABSENT = object()
ASKED = ["db_alpha", "db_beta"]


def _saved(stored):
    row = {"id": 5, "process_group_id": 4, "owner_id": 1, "name": "fold", "inputs": [], "outputs": []}
    if stored is not ABSENT:
        row["modelDatabases"] = stored
    return row


def _update_client(stored=ABSENT, refusal=None):
    client = MagicMock()
    client.puts = []

    def call(method, endpoint, **kwargs):
        if endpoint == "/api/v1/auth/user":
            return {"id": 1}
        if method == "GET" and endpoint == "/api/v1/process/5":
            return _saved(["db_old"])
        if method == "PUT" and endpoint == "/api/v1/process/5":
            client.puts.append(kwargs["data"])
            if refusal:
                _raise_as_the_sdk_does(*refusal)
            return _saved(stored)
        raise AssertionError(f"unexpected call {method} {endpoint}")

    client.call.side_effect = call
    return client


def _raise_as_the_sdk_does(status, message):
    """The SDK names only the status for a 403; the server's words stay on the chained HTTPError."""
    response = MagicMock()
    response.status_code = status
    response.json.return_value = {"message": message}
    try:
        raise requests.HTTPError(response=response)
    except requests.HTTPError:
        raise RuntimeError("Forbidden: You do not have permission to access this resource.")


def _create(extra, stored=ABSENT):
    with patch.object(server, "_keyed_save", return_value=_saved(stored)) as save, \
            patch.object(server, "get_client", return_value=MagicMock()):
        out = json.loads(server.create_process({**PROCESS_DATA, **extra}))
    return out, save


def _update(extra, client):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(server.update_process("5", {**PROCESS_DATA, **extra}))


def _save(tool, extra, stored=ABSENT):
    """(the answer, the request body sent)."""
    if tool == "create_process":
        out, save = _create(extra, stored)
        return out, save.call_args.args[2]
    client = _update_client(stored)
    out = _update(extra, client)
    (body,) = client.puts
    return out, body


SAVES = ["create_process", "update_process"]


@pytest.mark.parametrize("tool", SAVES)
@pytest.mark.parametrize("asked", [ASKED, []])
def test_the_list_is_sent_as_given(tool, asked):
    out, body = _save(tool, {"modelDatabases": asked}, stored=asked)
    assert body["modelDatabases"] == asked
    assert out["modelDatabases"] == asked
    assert "modelDatabasesWarning" not in out


@pytest.mark.parametrize("tool", SAVES)
def test_a_list_left_out_sends_no_key_and_warns_about_nothing(tool):
    out, body = _save(tool, {}, stored=["db_old"])
    assert "modelDatabases" not in body
    assert "modelDatabasesWarning" not in out


@pytest.mark.parametrize("tool", SAVES)
def test_the_order_of_the_stored_list_does_not_matter(tool):
    out, _ = _save(tool, {"modelDatabases": ASKED}, stored=list(reversed(ASKED)))
    assert "modelDatabasesWarning" not in out


@pytest.mark.parametrize("tool", SAVES)
@pytest.mark.parametrize("asked,stored", [
    (ASKED, ABSENT),
    (ASKED, []),
    (ASKED, ["db_alpha"]),
    ([], ["db_old"]),
    ([], ABSENT),
])
def test_a_save_that_did_not_store_the_list_says_so(tool, asked, stored):
    out, _ = _save(tool, {"modelDatabases": asked}, stored=stored)
    assert "error" not in out
    assert out["id"] == 5
    warning = out["modelDatabasesWarning"]
    assert "was saved" in warning and "model databases were not" in warning
    assert "update_process" in warning


@pytest.mark.parametrize("tool", SAVES)
@pytest.mark.parametrize("bad", [None, "db_alpha", 3, {"id": "db_alpha"}, [1], ["db_alpha", None]])
def test_a_malformed_list_sends_nothing(tool, bad):
    if tool == "create_process":
        out, save = _create({"modelDatabases": bad})
        save.assert_not_called()
    else:
        client = _update_client()
        out = _update({"modelDatabases": bad}, client)
        assert client.puts == []
    assert "modelDatabases must be a list of strings" in out["error"]


REFUSALS = [
    (403, "modelDatabases is not available for this account."),
    (400, '"modelDatabases[0]" is not a known model database'),
]


@pytest.mark.parametrize("status,message", REFUSALS)
def test_a_refused_create_gives_the_server_words_and_is_not_retried(status, message):
    client = MagicMock()
    client.auth.hostname = "https://foundry.example"
    client.auth.get_headers.return_value = {}
    response = MagicMock()
    response.status_code = status
    response.json.return_value = {"message": message}
    with patch.object(server, "get_client", return_value=client), \
            patch("foundry_mcp.client.requests.request", return_value=response) as sent, \
            pytest.raises(ToolError) as refused:
        server.create_process({**PROCESS_DATA, "modelDatabases": ASKED})
    assert json.loads(str(refused.value))["error"] == message
    assert sent.call_count == 1
    assert sent.call_args.kwargs["json"]["modelDatabases"] == ASKED


@pytest.mark.parametrize("status,message", REFUSALS)
def test_a_refused_update_gives_the_server_words_and_is_not_retried(status, message):
    client = _update_client(refusal=(status, message))
    out = _update({"modelDatabases": ASKED}, client)
    assert out == {"error": message, "status": status}
    assert len(client.puts) == 1


@pytest.mark.parametrize("tool", [server.create_process, server.update_process])
def test_the_save_tool_help_describes_the_field(tool):
    assert "modelDatabases" in tool.__doc__
