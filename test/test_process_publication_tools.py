"""Tests for the process publication tools.

Each tool is a thin call to one Foundry Connect route. These check the method,
the endpoint and the body each one sends, that a refusal from the server is
raised with its message and status, and that the two permanent verbs send
nothing until the user's consent is passed.
"""

import asyncio
import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from mcp.server.fastmcp.exceptions import ToolError

from src.foundry_mcp import server


PUBLICATION_TOOLS = {
    "get_process_publication_status": ["process_id"],
    "validate_process_revision": ["process_id"],
    "reserve_process_publication": ["process_id"],
    "capture_process_example": ["process_id", "run_id"],
    "get_process_example": ["process_id"],
    "publish_process_revision": ["process_id", "confirm_publish"],
    "deprecate_process_revision": ["process_id", "reason", "confirm_deprecate"],
}


def _tools():
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


@pytest.mark.parametrize("name", sorted(PUBLICATION_TOOLS))
def test_tool_is_registered_with_a_description(name):
    tool = _tools().get(name)
    assert tool is not None
    assert tool.description and tool.description.strip()


@pytest.mark.parametrize("name,required", sorted(PUBLICATION_TOOLS.items()))
def test_tool_requires_its_arguments(name, required):
    assert set(required) <= set(_tools()[name].inputSchema.get("required", []))


@pytest.mark.parametrize("name", ["publish_process_revision", "deprecate_process_revision"])
def test_permanent_verbs_say_they_cannot_be_undone(name):
    description = _tools()[name].description
    assert "WARNING" in description
    assert "cannot be undone" in description


def test_publish_says_the_revision_can_never_be_edited_or_republished():
    description = _tools()["publish_process_revision"].description
    assert "never be edited or republished" in description


@pytest.mark.parametrize("name", sorted(PUBLICATION_TOOLS))
def test_tool_states_the_minimum_version(name):
    assert "2.29.1" in _tools()[name].description


def _client(result=None, error=None):
    client = MagicMock()
    if error is not None:
        client.call.side_effect = error
    else:
        client.call.return_value = result
    return client


def _run(tool, client, **kwargs):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(tool(**kwargs))


class TestCalls:
    def test_status_reads_the_publication_status(self):
        client = _client({"state": "validated", "rungs": {}})
        out = _run(server.get_process_publication_status, client, process_id=7)
        client.call.assert_called_once_with(
            method="GET", endpoint="/api/v1/process/7/publication/status")
        assert out["state"] == "validated"

    def test_validate_posts_with_no_body(self):
        client = _client({"ok": True})
        _run(server.validate_process_revision, client, process_id=7)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/validate", data={})

    def test_reserve_without_an_image_sends_an_empty_body(self):
        client = _client({"attemptId": 3})
        _run(server.reserve_process_publication, client, process_id=7)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/publication/reserve", data={})

    def test_reserve_sends_the_image_when_given(self):
        client = _client({"attemptId": 3})
        _run(server.reserve_process_publication, client, process_id=7, image="quay.io/x/y:1")
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/publication/reserve",
            data={"image": "quay.io/x/y:1"})

    def test_capture_sends_the_run(self):
        client = _client({"exampleId": 9})
        out = _run(server.capture_process_example, client, process_id=7, run_id=345)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/example", data={"runId": 345})
        assert out["exampleId"] == 9

    def test_publish_with_consent_posts(self):
        client = _client({"publicationId": 1, "commitId": "a" * 40})
        _run(server.publish_process_revision, client, process_id=7, confirm_publish=True)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/publication/publish", data={})

    def test_deprecate_sends_the_reason(self):
        client = _client({"state": "deprecated", "deprecationId": 2, "alreadyDeprecated": False})
        _run(server.deprecate_process_revision, client, process_id=7, reason="superseded",
             confirm_deprecate=True)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/publication/deprecate",
            data={"reason": "superseded"})

    def test_deprecate_sends_the_successor_when_given(self):
        client = _client({"state": "deprecated", "deprecationId": 2, "alreadyDeprecated": False})
        _run(server.deprecate_process_revision, client, process_id=7, reason="superseded",
             successor_process_id=8, confirm_deprecate=True)
        client.call.assert_called_once_with(
            method="POST", endpoint="/api/v1/process/7/publication/deprecate",
            data={"reason": "superseded", "successorProcessId": 8})


class TestExample:
    EXAMPLE = {
        "capturedAt": "2026-12-01T00:00:00Z",
        "manifest": "files: []\n",
        "reportHtml": "<html>big</html>",
        "generatorVersion": "1",
    }

    def test_omits_the_report_by_default(self):
        client = _client(dict(self.EXAMPLE))
        out = _run(server.get_process_example, client, process_id=7)
        client.call.assert_called_once_with(method="GET", endpoint="/api/v1/process/7/example")
        assert "reportHtml" not in out
        assert out["reportOmitted"] is True
        assert out["manifest"] == self.EXAMPLE["manifest"]

    def test_includes_the_report_when_asked(self):
        client = _client(dict(self.EXAMPLE))
        out = _run(server.get_process_example, client, process_id=7, include_report=True)
        assert out["reportHtml"] == "<html>big</html>"
        assert "reportOmitted" not in out


@pytest.mark.parametrize("confirm", [False, None, "yes", 1])
def test_publish_without_consent_sends_nothing(confirm):
    client = _client({})
    with pytest.raises(ToolError, match="confirm_publish must be true"):
        _run(server.publish_process_revision, client, process_id=7, confirm_publish=confirm)
    client.call.assert_not_called()


@pytest.mark.parametrize("confirm", [False, None, "yes", 1])
def test_deprecate_without_consent_sends_nothing(confirm):
    client = _client({})
    with pytest.raises(ToolError, match="confirm_deprecate must be true"):
        _run(server.deprecate_process_revision, client, process_id=7, reason="x",
             confirm_deprecate=confirm)
    client.call.assert_not_called()


def _sdk_client_answering(status, body):
    # The real SDK client, so the test exercises the error it actually raises,
    # with only the HTTP request replaced.
    from viafoundry.client import ViaFoundryClient

    client = ViaFoundryClient.__new__(ViaFoundryClient)
    client.auth = MagicMock(hostname="https://foundry.example.org")
    client.auth.get_headers.return_value = {}
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "application/json"
    response._content = json.dumps(body).encode()
    return client, response


@pytest.mark.parametrize(
    "tool,kwargs",
    [
        (server.get_process_publication_status, {"process_id": 7}),
        (server.validate_process_revision, {"process_id": 7}),
        (server.reserve_process_publication, {"process_id": 7}),
        (server.capture_process_example, {"process_id": 7, "run_id": 345}),
        (server.get_process_example, {"process_id": 7}),
        (server.publish_process_revision, {"process_id": 7, "confirm_publish": True}),
        (server.deprecate_process_revision,
         {"process_id": 7, "reason": "x", "confirm_deprecate": True}),
    ],
)
def test_a_refusal_carries_the_server_message_and_status(tool, kwargs):
    message = "This revision is prepared and is not ready to publish"
    client, response = _sdk_client_answering(409, {"message": message})
    with patch("viafoundry.client.requests.request", return_value=response):
        with pytest.raises(ToolError) as raised:
            _run(tool, client, **kwargs)
    detail = json.loads(str(raised.value))
    assert detail == {"error": message, "status": 409}


@pytest.mark.parametrize(
    "tool,kwargs",
    [
        (server.list_process_script_assets, {"process_id": "7"}),
        (server.put_process_script_asset,
         {"process_id": "7", "path": "run.sh", "contents": "echo hi"}),
        (server.delete_process_script_asset, {"process_id": "7", "path": "run.sh"}),
    ],
)
def test_a_script_asset_refusal_carries_the_server_message_and_status(tool, kwargs):
    # These tools used to report the SDK's generic error text for a refusal, so
    # the server's reason for a frozen revision never reached the caller.
    message = "This revision is already published and cannot be changed"
    client, response = _sdk_client_answering(409, {"message": message})
    with patch("viafoundry.client.requests.request", return_value=response):
        with pytest.raises(ToolError) as raised:
            _run(tool, client, **kwargs)
    detail = json.loads(str(raised.value))
    assert detail == {"error": message, "status": 409}
