"""create_process, update_process and get_process_details carry a process's resource fields.

The SDK models (ProcessConfig, ProcessResponse) have no gpus, gpu_memory_gb,
cpus, memory_gb or time_min field, so validating through them silently dropped
the values. These tests pin the request bodies the tools send and the fields
get_process_details returns.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from foundry_mcp import server
from foundry_mcp.server import ToolError

RESOURCES = {"gpus": 1, "gpu_memory_gb": 24, "cpus": 8, "memory_gb": 64, "time_min": 720}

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

STORED = {"id": 5, "owner_id": 1, "name": "fold", "inputs": [], "outputs": [], **RESOURCES}


def _update_client():
    client = MagicMock()

    def call(method, endpoint, **kwargs):
        if endpoint == "/api/v1/auth/user":
            return {"id": 1}
        if method == "GET" and endpoint == "/api/v1/process/5":
            return dict(STORED)
        if method == "PUT" and endpoint == "/api/v1/process/5":
            client.put_body = kwargs.get("data")
            return {"id": 5, "process_group_id": 4, "name": "fold", **{k: v for k, v in kwargs["data"].items() if k in RESOURCES}}
        raise AssertionError(f"unexpected call {method} {endpoint}")

    client.call.side_effect = call
    client.put_body = None
    return client


def _create(extra):
    with patch.object(server, "_keyed_save", return_value={"id": 71, "process_group_id": 4, "name": "fold"}) as save, \
            patch.object(server, "get_client", return_value=MagicMock()):
        server.create_process({**PROCESS_DATA, **extra})
    return save.call_args.args[2]


def test_create_process_sends_every_resource_field():
    body = _create(RESOURCES)
    for key, value in RESOURCES.items():
        assert body[key] == value


def test_create_process_without_resources_sends_none():
    body = _create({})
    assert not set(RESOURCES) & set(body)


def test_create_process_keeps_an_explicit_null_gpu_memory():
    body = _create({"gpus": 0, "gpu_memory_gb": None})
    assert body["gpus"] == 0
    assert "gpu_memory_gb" in body and body["gpu_memory_gb"] is None


def test_create_process_refuses_a_non_integer_gpu_count():
    with patch.object(server, "_keyed_save") as save, patch.object(server, "get_client", return_value=MagicMock()):
        out = json.loads(server.create_process({**PROCESS_DATA, "gpus": "one"}))
    assert "gpus" in out["error"]
    save.assert_not_called()


def test_update_process_sends_gpu_fields():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.update_process("5", {**PROCESS_DATA, "gpus": 2, "gpu_memory_gb": 40}))
    assert client.put_body["gpus"] == 2
    assert client.put_body["gpu_memory_gb"] == 40
    assert "cpus" not in client.put_body
    assert out["gpus"] == 2


def test_update_process_without_resources_leaves_them_omitted():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        server.update_process("5", dict(PROCESS_DATA))
    assert not set(RESOURCES) & set(client.put_body)


def test_update_process_sends_null_gpu_memory_to_clear_it():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        server.update_process("5", {**PROCESS_DATA, "gpu_memory_gb": None})
    assert "gpu_memory_gb" in client.put_body and client.put_body["gpu_memory_gb"] is None


def test_get_process_details_returns_resource_fields():
    client = MagicMock()
    client.call.return_value = {"id": 5, "process_group_id": 4, "name": "fold", **RESOURCES}
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.get_process_details("5"))
    for key, value in RESOURCES.items():
        assert out[key] == value


# --- review follow-ups ---


@pytest.mark.parametrize("bad", ["../x", "5/revisions", "5?a=1", "", "abc", None, "5 6"])
def test_a_process_id_that_is_not_digits_sends_nothing(bad):
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        assert "error" in json.loads(server.get_process_details(bad))
        assert "error" in json.loads(server.update_process(bad, dict(PROCESS_DATA)))
    client.call.assert_not_called()


def test_a_padded_numeric_process_id_is_stripped():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        server.update_process(" 5 ", dict(PROCESS_DATA))
    assert [c.args[1] for c in client.call.call_args_list if c.args[:1] == ("PUT",)] == ["/api/v1/process/5"]


@pytest.mark.parametrize("stored", [
    {"id": 5, "name": "fold"},                      # no owner_id
    {"id": 6, "owner_id": 1, "name": "fold"},       # a different process answered
])
def test_update_fails_closed_when_the_fetched_process_is_not_verifiable(stored):
    client = _update_client()
    base = client.call.side_effect

    def call(method, endpoint, **kw):
        if method == "GET" and endpoint == "/api/v1/process/5":
            return dict(stored)
        return base(method, endpoint, **kw)

    client.call.side_effect = call
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.update_process("5", dict(PROCESS_DATA)))
    assert "error" in out
    assert not [c for c in client.call.call_args_list if c.args[:1] == ("PUT",)]


@pytest.mark.parametrize("bad", [
    {"gpus": None}, {"gpus": True}, {"gpus": -1}, {"gpus": 17}, {"cpus": 0}, {"gpu_memory_gb": 0},
    {"gpu_memory_gb": 1025}, {"memory_gb": "8"}, {"time_min": 1.5},
])
def test_update_refuses_invalid_resources_and_sends_no_put(bad):
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.update_process("5", {**PROCESS_DATA, **bad}))
    assert "Invalid process configuration" in out["error"]
    assert not [c for c in client.call.call_args_list if c.args[:1] == ("PUT",)]


def test_update_sends_zero_gpus():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        server.update_process("5", {**PROCESS_DATA, "gpus": 0})
    assert client.put_body["gpus"] == 0


def test_update_keeps_remove_all_flags():
    client = _update_client()
    with patch.object(server, "get_client", return_value=client):
        server.update_process("5", {**PROCESS_DATA, "inputParameters": [], "removeAllInputParameters": True})
    assert client.put_body["removeAllInputParameters"] is True
    assert client.put_body["inputParameters"] == []


def test_put_body_equals_the_sdk_dump_plus_resources():
    from viafoundry.models.domain.process import ProcessConfig
    from foundry_mcp.process_ports import build_update_body

    client = _update_client()
    data = {**PROCESS_DATA, "gpus": 1, "gpu_memory_gb": 24}
    with patch.object(server, "get_client", return_value=client):
        server.update_process("5", dict(data))
    merged, _ = build_update_body(server.remove_none(dict(data)), dict(STORED))
    expected = ProcessConfig.model_validate(merged).model_dump(mode="json", exclude_none=True, by_alias=True)
    assert client.put_body == {**expected, "gpus": 1, "gpu_memory_gb": 24}


def test_an_unreadable_save_answer_on_update_keeps_the_saved_id():
    client = _update_client()
    base = client.call.side_effect

    def call(method, endpoint, **kw):
        if method == "PUT":
            return {"id": 5, "weird": True}   # not a ProcessResponse
        return base(method, endpoint, **kw)

    client.call.side_effect = call
    with patch.object(server, "get_client", return_value=client):
        with pytest.raises(ToolError) as e:
            server.update_process("5", dict(PROCESS_DATA))
    assert json.loads(str(e.value))["saved_id"] == 5


def test_get_process_details_without_resource_fields_adds_none():
    client = MagicMock()
    client.call.return_value = {"id": 5, "process_group_id": 4, "name": "fold"}
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.get_process_details("5"))
    assert not set(RESOURCES) & set(out)


def test_get_process_details_returns_the_raw_process_when_the_sdk_model_cannot_read_it():
    client = MagicMock()
    client.call.return_value = {"id": 5, "name": "fold", "gpus": 1, "process_group_id": "not a number"}
    with patch.object(server, "get_client", return_value=client):
        out = json.loads(server.get_process_details("5"))
    assert out["id"] == 5 and out["gpus"] == 1 and "saved" not in out
