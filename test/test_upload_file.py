"""Tests for upload_file: an unknown report folder is refused before any upload."""
import base64
import json
from unittest.mock import MagicMock, patch

from src.foundry_mcp import server

CONTENT = base64.b64encode(b"hello").decode()


def _client(dirs=None, dirs_error=None, upload_result=None, upload_error=None):
    c = MagicMock()
    if dirs_error is not None:
        c.reports.get_report_dirs.side_effect = dirs_error
    else:
        c.reports.get_report_dirs.return_value = dirs
    if upload_error is not None:
        c.reports.upload_report_file.side_effect = upload_error
    else:
        c.reports.upload_report_file.return_value = upload_result or {"success": True, "message": "ok"}
    return c


def _upload(client, remote_dir="fastqc"):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(server.upload_file("12589", "notes.txt", CONTENT, remote_dir))


def test_unknown_dir_is_refused_without_uploading():
    client = _client(dirs=["fastqc", "multiqc"])
    out = _upload(client, "preview-check")
    assert "preview-check" in out["error"]
    assert out["valid_dirs"] == ["fastqc", "multiqc"]
    assert out["hint"]
    client.reports.upload_report_file.assert_not_called()


def test_case_differs_is_refused():
    client = _client(dirs=["fastqc"])
    assert "error" in _upload(client, "FastQC")
    client.reports.upload_report_file.assert_not_called()


def test_known_dir_uploads():
    client = _client(dirs=["fastqc", "multiqc"])
    out = _upload(client, "fastqc")
    assert out["success"] is True
    client.reports.upload_report_file.assert_called_once()


def test_dirs_lookup_failure_falls_through_to_upload():
    client = _client(dirs_error=RuntimeError("boom"))
    out = _upload(client, "fastqc")
    assert out["success"] is True
    client.reports.upload_report_file.assert_called_once()


def test_backend_error_answer_is_an_error():
    client = _client(dirs=["fastqc"], upload_result={"success": False, "message": "refused"})
    out = _upload(client)
    assert out["error"] == "refused"


def test_upload_exception_is_an_error():
    client = _client(dirs=["fastqc"], upload_error=RuntimeError("400 bad"))
    assert "400 bad" in _upload(client)["error"]
