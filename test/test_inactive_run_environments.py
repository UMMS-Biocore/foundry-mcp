"""An inactive run environment is kept by the server, but nothing new launches on it.

The tools must not offer one. The one a run already has selected stays, marked `active: false`,
so the caller sees why that run cannot launch. A server without the flag gives the same answers
as before.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from foundry_mcp import server


def _environment(env_id, **extra):
    return {"id": env_id, "name": f"cluster {env_id}", "username": "someone", "executor": "local", **extra}


def _details(environments, selected=None):
    return {
        "name": "a run",
        "inputs": [],
        "processOptions": {},
        "launchDirectory": "/work/run",
        "runEnvironment": {"selectedId": selected, "availableList": environments},
    }


def _call(tool, details):
    client = MagicMock()

    def call(method, endpoint, **kwargs):
        return {
            "/api/v1/run/1/details": json.loads(json.dumps(details)),
            "/api/v1/run/1/parameter-list": {"inputs": {}},
            "/api/v1/run/list": {"data": []},
        }.get(endpoint, {})

    client.call.side_effect = call
    with patch.object(server, "get_client", return_value=client):
        return json.loads(tool())


LISTS = {
    "list_run_environments": (
        lambda: server.list_run_environments("1"),
        lambda out: out["data"]["run_environments"],
    ),
    "details_verbose": (
        lambda: server.get_run_details("1", verbose=True),
        lambda out: out["runEnvironment"]["availableList"],
    ),
    "details_fields": (
        lambda: server.get_run_details("1", fields=["runEnvironment"]),
        lambda out: out["runEnvironment"]["availableList"],
    ),
}


def _listed(tool, details):
    run, pick = LISTS[tool]
    return pick(_call(run, details))


@pytest.mark.parametrize("tool", sorted(LISTS))
def test_an_inactive_environment_is_not_offered(tool):
    details = _details([_environment(7, active=True), _environment(8, active=False), _environment(9)], selected=7)
    assert [e["id"] for e in _listed(tool, details)] == [7, 9]


@pytest.mark.parametrize("tool", sorted(LISTS))
@pytest.mark.parametrize("selected", [8, "8"])
def test_the_selected_environment_stays_and_is_marked_inactive(tool, selected):
    listed = _listed(tool, _details([_environment(7, active=True), _environment(8, active=False)], selected))
    assert [e["id"] for e in listed] == [7, 8]
    assert listed[1]["active"] is False


def test_no_directory_is_proposed_for_an_environment_that_is_not_offered():
    data = _call(LISTS["list_run_environments"][0], _details([_environment(7), _environment(8, active=False)]))["data"]
    assert list(data["proposed_execution_directory"]) == ["7"]
    assert list(data["proposed_publish_directory"]) == ["7"]


def test_only_an_inactive_selected_environment_means_none_to_launch_on():
    out = _call(LISTS["list_run_environments"][0], _details([_environment(8, active=False)], selected=8))
    assert "no run environment you can launch on" in out["summary"]


def test_a_server_without_the_flag_adds_no_field():
    listed = _listed("list_run_environments", _details([_environment(7)], selected=7))
    assert "active" not in listed[0]


def _preflight(details):
    out = _call(lambda: server.preflight_run("1"), details)
    return next(c for c in out["data"]["checks"] if c["id"] == "run_environment")


def test_preflight_fails_on_an_inactive_selected_environment():
    check = _preflight(_details([_environment(7), _environment(8, active=False)], selected=8))
    assert check["status"] == "fail"
    assert "inactive" in check["detail"]
    assert "list_run_environments" in check["fix"]


def test_preflight_with_only_an_unselected_inactive_environment_says_there_is_none():
    check = _preflight(_details([_environment(8, active=False)]))
    assert check["status"] == "fail"
    assert "no run environment you can launch on" in check["detail"]


def test_preflight_passes_on_an_active_environment():
    assert _preflight(_details([_environment(7, active=True)], selected=7))["status"] == "pass"
