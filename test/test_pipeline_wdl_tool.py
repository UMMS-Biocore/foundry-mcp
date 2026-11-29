"""Tests for the export_pipeline_wdl tool.

The tool is a thin read of the portability route, so each test holds it to the
exact request it sends, the shape it returns, and the way a refusal reaches the
caller. Refusals go through the real SDK client so the error handling the SDK
does is part of what is tested.
"""
import asyncio
import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from mcp.server.fastmcp.exceptions import ToolError

from src.foundry_mcp import server


def _tools():
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


def _client(result=None, error=None):
    client = MagicMock()
    if error is not None:
        client.call.side_effect = error
    else:
        client.call.return_value = result
    return client


def _run(client, **kwargs):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(server.export_pipeline_wdl(**kwargs))


def _package():
    return {
        "folder": "rnaseq-wdl",
        "files": [
            {"path": "main.wdl", "text": "version 1.0\nworkflow rnaseq {}\n"},
            {"path": "bin/run.sh", "base64": "IyEvYmluL3NoCg==", "mode": 493},
        ],
        "requiredInputs": [{"name": "reads", "type": "File", "reason": "INPUT-FILE", "task": "align"}],
        "stubs": [
            {
                "task": "report",
                "codes": ["LOGIC-PIPE-CONFIG"],
                "findings": [
                    {
                        "code": "LOGIC-PIPE-CONFIG",
                        "level": "grey",
                        "location": {"process": "report"},
                        "sentence": "This task reads a setting WDL cannot carry.",
                        "class": "logic",
                    }
                ],
            }
        ],
    }


class TestRegistration:
    def test_registered_with_a_description(self):
        tool = _tools().get("export_pipeline_wdl")
        assert tool is not None
        assert tool.description and tool.description.strip()

    def test_requires_the_pipeline_id(self):
        assert "pipeline_id" in _tools()["export_pipeline_wdl"].inputSchema.get("required", [])

    def test_takes_no_other_argument(self):
        assert set(_tools()["export_pipeline_wdl"].inputSchema["properties"]) == {"pipeline_id"}

    def test_does_not_warn_because_it_writes_nothing(self):
        assert "WARNING" not in _tools()["export_pipeline_wdl"].description

    def test_description_says_what_it_needs_and_that_it_writes_nothing(self):
        description = _tools()["export_pipeline_wdl"].description
        assert "miniwdl" in description
        assert "WDL engine" in description
        assert "writes nothing" in description.lower()
        assert "export_pipeline_revision" in description


class TestRequest:
    def test_sends_one_read_with_engine_and_format(self):
        client = _client(_package())
        _run(client, pipeline_id=7)
        client.call.assert_called_once_with(
            method="GET",
            endpoint="/api/v1/portability/pipeline/7/export",
            params={"engine": "wdl", "format": "json"},
        )


class TestResult:
    def test_returns_the_package(self):
        answer = _package()
        out = _run(_client(answer), pipeline_id=7)
        assert out == {**answer, "truncated": False}

    def test_a_finding_without_a_sentence_is_passed_through(self):
        answer = _package()
        del answer["stubs"][0]["findings"][0]["sentence"]
        del answer["stubs"][0]["findings"][0]["class"]
        out = _run(_client(answer), pipeline_id=7)
        assert "sentence" not in out["stubs"][0]["findings"][0]
        assert out["stubs"][0]["findings"] == answer["stubs"][0]["findings"]

    def test_over_the_cap_returns_the_manifest(self):
        answer = _package()
        with patch.object(server, "WDL_INLINE_MAX_CHARS", 200):
            out = _run(_client(answer), pipeline_id=7)
        assert out["truncated"] is True
        assert out["files"] == [
            {"path": "main.wdl", "size": len(answer["files"][0]["text"].encode("utf-8"))},
            {"path": "bin/run.sh", "size": len(b"#!/bin/sh\n")},
        ]
        assert out["requiredInputs"] == answer["requiredInputs"]
        assert out["stubs"] == answer["stubs"]
        assert out["folder"] == "rnaseq-wdl"
        assert "Portability" in out["note"]
        assert "text" not in json.dumps(out["files"]) and "base64" not in json.dumps(out["files"])

    def test_at_the_cap_is_still_inline(self):
        answer = _package()
        exact = len(json.dumps({**answer, "truncated": False}))
        with patch.object(server, "WDL_INLINE_MAX_CHARS", exact):
            out = _run(_client(answer), pipeline_id=7)
        assert out["truncated"] is False
        assert out["files"] == answer["files"]
        with patch.object(server, "WDL_INLINE_MAX_CHARS", exact - 1):
            assert _run(_client(answer), pipeline_id=7)["truncated"] is True


def _sdk_client_answering(status, body):
    # The real SDK client, with only the HTTP request replaced.
    from viafoundry.client import ViaFoundryClient

    client = ViaFoundryClient.__new__(ViaFoundryClient)
    client.auth = MagicMock(hostname="https://foundry.example.org")
    client.auth.get_headers.return_value = {}
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = "application/json"
    response._content = json.dumps(body).encode()
    return client, response


def _refusal(status, body):
    client, response = _sdk_client_answering(status, body)
    with patch("viafoundry.client.requests.request", return_value=response):
        with pytest.raises(ToolError) as raised:
            _run(client, pipeline_id=7)
    return json.loads(str(raised.value))


class TestRefusals:
    def test_a_grey_refusal_carries_the_sentence_and_findings(self):
        findings = [{"code": "X", "level": "grey", "sentence": "why"}]
        detail = _refusal(
            409,
            {
                "reason": "grey",
                "sentence": "This pipeline cannot run on WDL yet. The findings below say why.",
                "findings": findings,
            },
        )
        assert detail["error"] == "This pipeline cannot run on WDL yet. The findings below say why."
        assert detail["status"] == 409
        assert detail["reason"] == "grey"
        assert detail["findings"] == findings
        assert "detail" not in detail

    def test_an_unmodelled_refusal_carries_the_detail(self):
        detail = _refusal(
            409,
            {
                "reason": "unmodelled",
                "sentence": "Part of this pipeline is not modelled for WDL.",
                "detail": "The pipeline uses a feature the exporter does not model.",
                "findings": [],
            },
        )
        assert detail["error"] == "Part of this pipeline is not modelled for WDL."
        assert detail["reason"] == "unmodelled"
        assert detail["detail"] == "The pipeline uses a feature the exporter does not model."
        assert detail["findings"] == []

    def test_a_409_that_is_not_a_portability_refusal_keeps_the_sdk_error(self):
        client, response = _sdk_client_answering(409, {"unexpected": True})
        with patch("viafoundry.client.requests.request", return_value=response):
            with pytest.raises(ToolError, match="Status code: 409"):
                _run(client, pipeline_id=7)

    def test_a_409_with_another_reason_keeps_the_sdk_error(self):
        client, response = _sdk_client_answering(409, {"reason": "other", "sentence": "x"})
        with patch("viafoundry.client.requests.request", return_value=response):
            with pytest.raises(ToolError, match="Status code: 409"):
                _run(client, pipeline_id=7)

    @pytest.mark.parametrize(
        "status,message",
        [
            (403, "WDL export is not turned on for your account or for this installation."),
            (403, "Portability: no permission to read module pipeline 42"),
            (404, "Portability: pipeline not found"),
            (400, "Portability: bad pipeline id"),
        ],
    )
    def test_403_404_and_400_keep_the_server_message_and_status(self, status, message):
        detail = _refusal(status, {"message": message})
        assert detail == {"error": message, "status": status}

    def test_a_plain_failure_is_raised_not_returned(self):
        client = _client(error=RuntimeError("connection reset"))
        with pytest.raises(ToolError, match="connection reset"):
            _run(client, pipeline_id=7)
