"""create_process, update_process and get_process_details carry a process's resource fields.

The SDK models (ProcessConfig, ProcessResponse) have no gpus, gpu_memory_gb,
cpus, memory_gb or time_min field, so validating through them silently dropped
the values. These tests pin the request bodies the tools send and the fields
get_process_details returns.
"""

import json
from unittest.mock import MagicMock, patch

from foundry_mcp import server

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
