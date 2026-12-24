"""Tests for upload_file: a refused upload comes back as an error, never as a success."""
import base64
import json
from unittest.mock import MagicMock, patch

from src.foundry_mcp import server

CONTENT = base64.b64encode(b"hello").decode()


def _client(upload_result=None, upload_error=None):
    c = MagicMock()
    if upload_error is not None:
        c.reports.upload_report_file.side_effect = upload_error
    else:
        c.reports.upload_report_file.return_value = upload_result or {"success": True, "message": "ok"}
    return c


def _upload(client, remote_dir="fastqc"):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(server.upload_file("12589", "notes.txt", CONTENT, remote_dir))


def test_success_answer_is_returned_as_is():
    out = _upload(_client())
    assert out == {"success": True, "message": "ok"}


def test_success_false_becomes_an_error_with_the_server_message():
    msg = '"preview-check" is not an upload folder of this report. Valid folders: fastqc, multiqc.'
    out = _upload(_client(upload_result={"success": False, "message": msg, "file_id": None}), "preview-check")
    assert out["error"] == msg
    assert out["success"] is False
    assert "get_report_dirs" in out["hint"]


def _refusal(message):
    return _upload(_client(upload_result={"success": False, "message": message, "file_id": None}))


def test_refusal_reads_as_the_server_message_without_the_sdk_prefix():
    out = _refusal(
        'Failed to upload file to report: Error 302: Bad Request: "preview-check" is not an upload '
        "folder of this report. Valid folders: fastqc, multiqc."
    )
    wanted = (
        'Upload refused: "preview-check" is not an upload folder of this report. '
        "Valid folders: fastqc, multiqc."
    )
    assert out["error"] == wanted
    assert out["message"] == wanted
    assert "get_report_dirs" in out["hint"]


def test_other_sdk_failure_reads_as_upload_failed():
    out = _refusal("Failed to upload file to report: Error 1001: boom")
    assert out["error"] == out["message"] == "Upload failed: boom"


def test_prefixed_message_without_a_code_reads_as_upload_failed():
    out = _refusal("Failed to upload file to report: boom")
    assert out["error"] == out["message"] == "Upload failed: boom"


def test_plain_message_is_unchanged():
    out = _refusal("Report is locked. Error 5: see Bad Request: log")
    assert out["error"] == out["message"] == "Report is locked. Error 5: see Bad Request: log"


def test_error_key_is_kept_as_an_error():
    out = _upload(_client(upload_result={"error": "refused"}))
    assert out["error"] == "refused"
    assert "hint" in out


def test_exception_becomes_an_error():
    out = _upload(_client(upload_error=RuntimeError("boom")))
    assert out == {"error": "boom"}


def test_upload_sends_the_folder_unchanged():
    client = _client()
    _upload(client, "multiqc")
    assert client.reports.upload_report_file.call_args.kwargs["dir"] == "multiqc"
