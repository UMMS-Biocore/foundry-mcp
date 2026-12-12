"""
Tests for notebook_open, the attached notebook of app_execute, next_step on the
hpc_app_* answers and the rule that no answer carries a login secret.

The HTTP layer is patched at `requests.request`, as in test_hpc_app_tools.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from src.foundry_mcp import client as client_module
from src.foundry_mcp import hpc_apps
from src.foundry_mcp import server
from src.foundry_mcp.config import set_credentials

HOST = "https://foundry.example.org"
L1 = "a2b3c4d5e6f7g2h3i4j5k6l7m2"
L2 = "b2b3c4d5e6f7g2h3i4j5k6l7m2"
L3 = "c2b3c4d5e6f7g2h3i4j5k6l7m2"
OP_ID = "op_12345678"

OPTIONS = {
    "environments": [
        {"profileClusterId": 7, "name": "Research cluster", "dataRoots": [{"name": "scratch", "mode": "rw"}]},
    ],
    "apps": [
        {"appId": 11, "name": "Marimo notebook", "kind": "marimo"},
        {"appId": 12, "name": "Shiny", "kind": "shiny"},
        {"appId": 13, "name": "JupyterLab", "kind": "jupyter"},
    ],
}
TWO_ENVS = {
    "environments": OPTIONS["environments"] + [{"profileClusterId": 8, "name": "Other cluster", "dataRoots": []}],
    "apps": OPTIONS["apps"],
}


def _view(launch_id=L1, state="running", app_id=11, app_name="Marimo notebook", **extra):
    view = {
        "launchId": launch_id,
        "appId": app_id,
        "appName": app_name,
        "profileClusterId": 7,
        "state": state,
        "endReason": None,
        "cpus": 2,
        "memoryMb": 8192,
        "wallMinutes": 120,
        "createdAt": "2026-01-01T10:00:00.000Z",
        "runningAt": "2026-01-01T10:05:00.000Z" if state == "running" else None,
        "endedAt": None,
        "mounts": [],
    }
    view.update(extra)
    return view


def _response(status, body=None):
    resp = MagicMock()
    resp.status_code = status
    if body is None:
        resp.json.side_effect = ValueError("no body")
        resp.text = ""
    else:
        resp.json.return_value = body
        resp.text = json.dumps(body)
    return resp


@pytest.fixture
def via_client():
    fake = MagicMock()
    fake.auth.hostname = HOST
    fake.auth.get_headers.return_value = {}
    set_credentials(HOST, "via_mcp_placeholder")
    hpc_apps.forget_notebooks()
    with patch.object(server, "get_client", return_value=fake), patch.object(client_module.time, "sleep"):
        yield fake
    set_credentials(None, None)


@pytest.fixture
def http():
    with patch.object(client_module.requests, "request") as req:
        yield req


def _calls(http):
    return [(c.args[0], c.args[1].replace(HOST, "")) for c in http.call_args_list]


def _posts(http):
    return [c for c in _calls(http) if c[0] == "POST"]


def _text(answer):
    return answer if isinstance(answer, str) else answer[0]


# ------------------------------------------------------------------ notebook_open


def test_reuses_a_running_launch_without_launching(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    out = json.loads(server.notebook_open())
    assert _calls(http) == [
        ("GET", "/api/v1/hpc-app-launches/options"),
        ("GET", "/api/v1/hpc-app-launches"),
    ]
    assert out["launch_id"] == L1
    assert out["app"] == "marimo"
    assert out["state"] == "running"
    assert out["reused"] is True
    assert out["run_environment_id"] == 7
    assert out["run_environment"] == "Research cluster"
    assert (out["cpus"], out["memory_mb"], out["wall_minutes"]) == (2, 8192, 120)
    assert out["ends_at"] == "2026-01-01T12:05:00Z"
    assert out["open_link"] == f"{HOST}/compute/open/cluster-app:{L1}"
    assert out["can_run_code"] is True
    assert "app_execute" in out["next_step"]


def test_open_link_matches_compute_open(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    out = json.loads(server.notebook_open())
    link = json.loads(server.compute_open(f"cluster-app:{L1}"))["open_in_foundry_connect"]
    assert out["open_link"] == link


def test_reuse_picks_the_right_app_kind_and_skips_ended(via_client, http):
    rows = [
        _view(L3, "ended", endReason="wall_time"),
        _view(L2, "running", app_id=13, app_name="JupyterLab"),
        _view(L1, "running"),
    ]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows)]
    out = json.loads(server.notebook_open(app="jupyter"))
    assert out["launch_id"] == L2
    assert out["app"] == "jupyter"
    assert out["can_run_code"] is False
    assert "open_link" in out["next_step"]


def test_reuse_prefers_running_over_starting(via_client, http):
    rows = [_view(L2, "starting"), _view(L1, "running")]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows)]
    assert json.loads(server.notebook_open())["launch_id"] == L1


def test_unconfirmed_never_launches_when_nothing_is_running(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [])]
    out = json.loads(server.notebook_open())
    assert _calls(http) == [
        ("GET", "/api/v1/hpc-app-launches/options"),
        ("GET", "/api/v1/hpc-app-launches"),
    ]
    assert out["state"] == "needs_confirmation"
    assert out["run_environment_id"] == 7
    assert out["run_environment"] == "Research cluster"
    # The app declares no size here, so the kind default is the last fallback.
    assert (out["cpus"], out["memory_mb"], out["wall_minutes"]) == (1, 4096, 60)
    assert out["cpu_hours_at_most"] == 1.0
    assert "confirmed=true" in out["next_step"]


def test_the_cost_uses_the_requested_resources(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [])]
    out = json.loads(server.notebook_open(cpus=4, wall_minutes=90))
    assert out["cpu_hours_at_most"] == 6.0
    assert _posts(http) == []


def test_unconfirmed_with_several_environments_asks_for_a_choice(via_client, http):
    http.side_effect = [_response(200, TWO_ENVS), _response(200, [])]
    out = json.loads(server.notebook_open())
    assert out["state"] == "needs_choice"
    assert _posts(http) == []


def test_unconfirmed_with_a_named_environment_names_it(via_client, http):
    http.side_effect = [_response(200, TWO_ENVS), _response(200, [])]
    out = json.loads(server.notebook_open(run_environment_id=8))
    assert out["state"] == "needs_confirmation"
    assert out["run_environment"] == "Other cluster"
    assert _posts(http) == []


@pytest.mark.parametrize("confirmed", [False, True])
def test_reuse_works_with_either_value(via_client, http, confirmed):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    out = json.loads(server.notebook_open(confirmed=confirmed))
    assert out["launch_id"] == L1
    assert out["reused"] is True
    assert _posts(http) == []


def test_launches_with_the_launch_defaults_when_none_is_running(via_client, http):
    http.side_effect = [
        _response(200, OPTIONS),
        _response(200, []),
        _response(201, _view(L1, "requested")),
        _response(200, _view(L1, "running")),
    ]
    out = json.loads(server.notebook_open(confirmed=True))
    assert _calls(http) == [
        ("GET", "/api/v1/hpc-app-launches/options"),
        ("GET", "/api/v1/hpc-app-launches"),
        ("POST", "/api/v1/hpc-app-launches"),
        ("GET", f"/api/v1/hpc-app-launches/{L1}"),
    ]
    body = http.call_args_list[2].kwargs["json"]
    assert body == {"appId": 11, "profileClusterId": 7, "dataRoots": []}
    assert out["state"] == "running"
    assert out["reused"] is False


SIZED_OPTIONS = {
    "environments": OPTIONS["environments"],
    "apps": [{"appId": 11, "name": "Marimo notebook", "kind": "marimo", "appCpus": 2, "appMemoryMb": 8192, "appWallMinutes": None}],
}


def test_omitted_sizes_are_left_out_so_the_app_minimum_applies(via_client, http):
    http.side_effect = [_response(200, SIZED_OPTIONS), _response(200, []), _response(201, _view(L1, "running"))]
    server.notebook_open(confirmed=True)
    body = http.call_args_list[2].kwargs["json"]
    assert not {"cpus", "memoryMb", "wallMinutes"} & set(body)
    assert body["appId"] == 11


def test_needs_confirmation_shows_the_apps_declared_size(via_client, http):
    http.side_effect = [_response(200, SIZED_OPTIONS), _response(200, [])]
    out = json.loads(server.notebook_open())
    assert (out["cpus"], out["memory_mb"], out["wall_minutes"]) == (2, 8192, 60)
    assert out["cpu_hours_at_most"] == 2.0
    assert _posts(http) == []


def test_an_explicit_size_is_sent_unchanged_and_wins_in_the_estimate(via_client, http):
    http.side_effect = [_response(200, SIZED_OPTIONS), _response(200, []), _response(200, SIZED_OPTIONS), _response(200, []), _response(201, _view(L1, "running"))]
    out = json.loads(server.notebook_open(cpus=4))
    assert (out["cpus"], out["memory_mb"]) == (4, 8192)
    server.notebook_open(cpus=4, confirmed=True)
    body = http.call_args_list[4].kwargs["json"]
    assert body["cpus"] == 4
    assert "memoryMb" not in body and "wallMinutes" not in body


def test_launch_passes_the_requested_resources_and_roots(via_client, http):
    http.side_effect = [
        _response(200, OPTIONS),
        _response(200, []),
        _response(201, _view(L1, "running")),
    ]
    server.notebook_open(confirmed=True, cpus=4, memory_mb=16384, wall_minutes=30, run_environment_id=7, data_roots=["scratch"])
    body = http.call_args_list[2].kwargs["json"]
    assert (body["cpus"], body["memoryMb"], body["wallMinutes"]) == (4, 16384, 30)
    assert body["dataRoots"] == [{"name": "scratch"}]


def test_a_launch_still_starting_after_the_wait_says_to_call_again(via_client, http):
    http.side_effect = (
        [_response(200, OPTIONS), _response(200, []), _response(201, _view(L1, "requested"))]
        + [_response(200, _view(L1, "queued"))] * 40
    )
    out = json.loads(server.notebook_open(confirmed=True))
    assert out["state"] == "queued"
    assert "notebook_open again" in out["next_step"]
    assert "do not launch" in out["next_step"].lower()
    polls = [c for c in _calls(http) if c == ("GET", f"/api/v1/hpc-app-launches/{L1}")]
    assert 1 <= len(polls) <= 25


def test_the_wait_is_bounded_to_about_fifty_seconds(via_client, http):
    http.side_effect = (
        [_response(200, OPTIONS), _response(200, [_view(L1, "starting")])]
        + [_response(200, _view(L1, "starting"))] * 100
    )
    with patch.object(client_module.time, "sleep") as sleep:
        server.notebook_open(confirmed=True)
    assert 40 <= sum(c.args[0] for c in sleep.call_args_list) <= 55


def test_more_than_one_environment_asks_for_a_choice(via_client, http):
    http.side_effect = [_response(200, TWO_ENVS), _response(200, [])]
    out = json.loads(server.notebook_open())
    assert out["state"] == "needs_choice"
    assert out["needs_choice"] == "run_environment_id"
    assert [e["name"] for e in out["environments"]] == ["Research cluster", "Other cluster"]
    assert _posts(http) == []


@pytest.mark.parametrize("app", ["rstudio", "dash", "generic", "RStudio"])
def test_unsupported_kinds_are_refused_without_a_request(via_client, http, app):
    out = json.loads(server.notebook_open(app=app))
    assert out["state"] == "not_supported"
    assert out["reason"] == "app_kind_not_supported"
    assert "not available on the cluster yet" in out["message"]
    http.assert_not_called()


def test_a_server_refusal_of_the_kind_is_answered_clearly(via_client, http):
    http.side_effect = [
        _response(200, OPTIONS),
        _response(200, []),
        _response(400, {"reason": "app_kind_not_supported"}),
    ]
    out = json.loads(server.notebook_open(confirmed=True))
    assert out["state"] == "not_supported"
    assert "not available on the cluster yet" in out["message"]


def test_a_launch_refusal_keeps_its_reason(via_client, http):
    http.side_effect = [
        _response(200, OPTIONS),
        _response(200, []),
        _response(403, {"reason": "resources_exceed_caps"}),
    ]
    with pytest.raises(ToolError) as e:
        server.notebook_open(confirmed=True)
    assert json.loads(str(e.value))["reason"] == "resources_exceed_caps"


def test_an_ended_launch_gets_an_ask_first_next_step(via_client, http):
    http.side_effect = [
        _response(200, OPTIONS),
        _response(200, []),
        _response(201, _view(L1, "requested")),
        _response(200, _view(L1, "ended", endReason="wall_time")),
    ]
    out = json.loads(server.notebook_open(confirmed=True))
    assert out["state"] == "ended"
    assert out["end_reason"] == "wall_time"
    assert "ask" in out["next_step"].lower()


# --------------------------------------------------- app_execute without a launch id


def test_app_execute_uses_the_launch_notebook_open_returned(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    server.notebook_open()
    http.side_effect = [_response(200, _view()), _response(200, {"state": "succeeded", "op": "cells"})]
    out = json.loads(_text(server.app_execute(op="cells", op_id=OP_ID)))
    assert out["state"] == "succeeded"
    assert _calls(http)[-1] == ("POST", f"/api/v1/hpc-app-launches/{L1}/operations")


def test_app_execute_without_a_remembered_launch_uses_the_single_running_marimo(via_client, http):
    rows = [_view(L2, "running", app_id=13, app_name="JupyterLab"), _view(L1, "running"), _view(L3, "ended")]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows), _response(200, {"state": "succeeded"})]
    out = json.loads(_text(server.app_execute(op="cells", op_id=OP_ID)))
    assert out["state"] == "succeeded"
    assert _calls(http)[-1] == ("POST", f"/api/v1/hpc-app-launches/{L1}/operations")


def test_app_execute_with_several_candidates_asks_instead_of_guessing(via_client, http):
    rows = [_view(L2, "running"), _view(L1, "running")]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows)]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "needs_choice"
    assert out["needs_choice"] == "launch_id"
    assert [c["launch_id"] for c in out["candidates"]] == [L2, L1]
    assert _posts(http) == []


def test_app_execute_with_no_running_notebook_asks_to_open_one(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [])]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "needs_choice"
    assert out["candidates"] == []
    assert "notebook_open" in out["next_step"]


def test_app_execute_on_a_jupyter_launch_says_code_is_not_supported(via_client, http):
    jupyter = _view(L2, "running", app_id=13, app_name="JupyterLab")
    http.side_effect = [_response(200, OPTIONS), _response(200, [jupyter])]
    server.notebook_open(app="jupyter")
    http.side_effect = [_response(200, jupyter)]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "not_supported"
    assert out["reason"] == "app_kind_not_executable"
    assert out["open_link"] == f"{HOST}/compute/open/cluster-app:{L2}"
    assert _posts(http) == []


def test_a_remembered_launch_that_ended_is_not_used(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    server.notebook_open()
    http.side_effect = [
        _response(200, _view(state="ended", endReason="idle")),
        _response(200, OPTIONS),
        _response(200, []),
    ]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "needs_choice"


def test_the_remembered_launch_is_per_caller(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    server.notebook_open()
    set_credentials(HOST, "via_mcp_someone_else")
    http.side_effect = [_response(200, OPTIONS), _response(200, [])]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "needs_choice"


def test_an_explicit_launch_id_still_wins(via_client, http):
    http.side_effect = [_response(200, {"state": "succeeded"})]
    server.app_execute(L2, op="cells", op_id=OP_ID)
    assert _calls(http) == [("POST", f"/api/v1/hpc-app-launches/{L2}/operations")]


def test_app_operation_status_resolves_the_launch_too(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    server.notebook_open()
    http.side_effect = [_response(200, _view()), _response(200, {"state": "succeeded"})]
    out = json.loads(_text(server.app_operation_status(op_id=OP_ID)))
    assert out["state"] == "succeeded"
    assert _calls(http)[-1] == ("GET", f"/api/v1/hpc-app-launches/{L1}/operations/{OP_ID}")


def test_app_execute_description_names_both_ways_to_allow_code():
    doc = server.app_execute.__doc__
    assert "one origin per launch" in doc
    assert "shared origin" in doc
    assert "app_origin_not_isolated" in doc


# ------------------------------------------------------------------ next_step


def test_launch_answer_has_a_next_step(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(201, _view(state="requested"))]
    out = json.loads(server.hpc_app_launch(confirmed=True))
    assert "hpc_app_status" in out["next_step"]


def test_status_next_step_per_state(via_client, http):
    http.side_effect = [_response(200, _view())]
    assert "app_execute" in json.loads(server.hpc_app_status(L1))["next_step"]
    http.side_effect = [_response(200, _view(state="ended", endReason="wall_time"))]
    assert "ask before launching again" in json.loads(server.hpc_app_status(L1))["next_step"]
    http.side_effect = [_response(200, _view(state="queued"))]
    assert "hpc_app_status" in json.loads(server.hpc_app_status(L1))["next_step"]


def test_stop_next_step(via_client, http):
    http.side_effect = [_response(202, _view(state="stopping"))]
    assert "next_step" in json.loads(server.hpc_app_stop(L1))


def test_list_has_a_next_step_kind_and_environment_name(via_client, http):
    http.side_effect = [_response(200, [_view()]), _response(200, OPTIONS)]
    out = json.loads(server.hpc_app_list())
    row = out["launches"][0]
    assert row["app_kind"] == "marimo"
    assert row["run_environment"] == "Research cluster"
    assert "notebook_open" in out["next_step"] or "app_execute" in out["next_step"]


def test_list_still_works_when_the_options_cannot_be_read(via_client, http):
    http.side_effect = [_response(200, [_view()]), _response(500, {"error": "x"})]
    out = json.loads(server.hpc_app_list())
    assert out["launches"][0]["launchId"] == L1
    assert "run_environment" not in out["launches"][0]


# ------------------------------------------------------------------ the biomni kind


def test_biomni_is_a_cluster_kind():
    assert "biomni" in hpc_apps.CLUSTER_KINDS
    assert "biomni" not in hpc_apps.EXECUTABLE_KINDS
    assert "biomni" not in hpc_apps.UNSUPPORTED_KINDS


def test_list_names_a_biomni_launch_when_the_options_cannot_be_read(via_client, http):
    rows = [_view(app_id=14, app_name="Biomni")]
    http.side_effect = [_response(200, rows), _response(500, {"error": "x"})]
    out = json.loads(server.hpc_app_list())
    assert out["launches"][0]["app_kind"] == "biomni"


def test_a_running_biomni_launch_is_reused_by_its_name(via_client, http):
    # App 14 is not in the options, so the kind comes from the launch name.
    rows = [_view(L2, "running", app_id=14, app_name="Biomni agent"), _view(L1, "running")]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows)]
    out = json.loads(server.notebook_open(app="biomni"))
    assert out["launch_id"] == L2
    assert out["app"] == "biomni"
    assert out["reused"] is True
    assert out["can_run_code"] is False
    assert "open_link" in out["next_step"]
    assert _posts(http) == []


def test_app_execute_on_a_biomni_launch_says_code_is_not_supported(via_client, http):
    biomni = _view(L2, "running", app_id=14, app_name="Biomni agent")
    http.side_effect = [_response(200, OPTIONS), _response(200, [biomni])]
    server.notebook_open(app="biomni")
    http.side_effect = [_response(200, biomni), _response(200, OPTIONS)]
    out = json.loads(_text(server.app_execute(op="cells")))
    assert out["state"] == "not_supported"
    assert out["reason"] == "app_kind_not_executable"
    assert out["open_link"] == f"{HOST}/compute/open/cluster-app:{L2}"
    assert _posts(http) == []


def test_get_started_routes_a_biomni_request_to_the_notebook_recipe():
    out = json.loads(server.get_started(topic="open biomni on the cluster"))
    recipes = out["data"]["recipes"]
    assert [r["id"] for r in recipes] == ["open_a_notebook"]
    assert "biomni" in " ".join(recipes[0]["steps"])


def test_the_not_supported_answer_names_every_cluster_kind(via_client, http):
    out = json.loads(server.notebook_open(app="rstudio"))
    assert out["message"].endswith("marimo, jupyter, shiny and biomni are.")


# ------------------------------------------------------------- no secret in answers

LEAKY = {
    "url": f"https://{L1}.apps.example.org/l/{L1}/_auth?t=SECRETVALUE",
    "accessUrl": "https://x.example.org/open?token=SECRETVALUE",
    "ticket": "SECRETVALUE",
    "authToken": "SECRETVALUE",
    "cookie": "sid=SECRETVALUE",
    "note": "see https://x.example.org/p?t=SECRETVALUE now",
    "nested": {"Set-Cookie": "sid=SECRETVALUE", "links": ["https://x.example.org/a?token=SECRETVALUE"]},
}


def _assert_clean(text):
    lowered = text.lower()
    assert "secretvalue" not in lowered
    assert "?t=" not in lowered
    assert "token" not in lowered
    assert "cookie" not in lowered


def test_launch_status_list_and_stop_never_carry_a_login_secret(via_client, http):
    leaky = _view(**LEAKY)
    http.side_effect = [_response(200, OPTIONS), _response(201, leaky)]
    _assert_clean(server.hpc_app_launch(confirmed=True))
    http.side_effect = [_response(200, leaky)]
    _assert_clean(server.hpc_app_status(L1))
    http.side_effect = [_response(200, [leaky]), _response(200, OPTIONS)]
    _assert_clean(server.hpc_app_list())
    http.side_effect = [_response(202, leaky)]
    _assert_clean(server.hpc_app_stop(L1))


def test_notebook_open_never_carries_a_login_secret(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view(**LEAKY)])]
    out = server.notebook_open()
    _assert_clean(out)
    assert json.loads(out)["open_link"] == f"{HOST}/compute/open/cluster-app:{L1}"


def test_needs_choice_answers_never_carry_a_login_secret(via_client, http):
    rows = [_view(L2, **LEAKY), _view(L1, **LEAKY)]
    http.side_effect = [_response(200, OPTIONS), _response(200, rows)]
    _assert_clean(_text(server.app_execute(op="cells")))


# ------------------------------------------------------------------ get_started


def test_get_started_has_a_notebooks_topic():
    out = json.loads(server.get_started(topic="open my notebook"))
    recipes = out["data"]["recipes"]
    assert [r["id"] for r in recipes] == ["open_a_notebook"]
    text = " ".join(recipes[0]["steps"])
    for needle in ("notebook_open", "open_link", "hpc_app_stop", "app_execute"):
        assert needle in text


# ------------------------------------------------------------------ auto open flow


def test_running_next_step_opens_in_the_browser_then_edits(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [_view()])]
    step = json.loads(server.notebook_open())["next_step"]
    assert "open open_link in your built in browser now if you have a browser tool" in step
    assert "otherwise give the person open_link" in step
    assert "app_execute (op cells first, then create_cell or edit_cell)" in step
    assert "without asking which notebook" in step


def test_starting_next_step_reuses_the_launch(via_client, http):
    http.side_effect = (
        [_response(200, OPTIONS), _response(200, []), _response(201, _view(L1, "requested"))]
        + [_response(200, _view(L1, "queued"))] * 40
    )
    step = json.loads(server.notebook_open(confirmed=True))["next_step"]
    assert "call notebook_open again (it reuses this launch, it never starts a second one)" in step


def test_needs_confirmation_next_step_treats_an_explicit_request_as_confirmation(via_client, http):
    http.side_effect = [_response(200, OPTIONS), _response(200, [])]
    step = json.loads(server.notebook_open())["next_step"]
    assert "asked to start or open a notebook" in step
    assert "that is the confirmation" in step
    assert "confirmed=true" in step


def test_descriptions_make_the_explicit_request_the_confirmation():
    doc = " ".join(server.notebook_open.__doc__.split())
    assert "confirmed=true directly" in doc
    assert "built in browser" in doc
    assert "never launches" in doc
    first = server.app_execute.__doc__.strip().splitlines()[0]
    assert first.startswith("Edit the person's notebook: op cells to read, create_cell to add")
    assert "launch_id can be left empty after notebook_open" in first


def test_get_started_recipe_has_the_four_step_flow_and_examples():
    recipe = json.loads(server.get_started(topic="open my notebook"))["data"]["recipes"][0]
    text = " ".join(recipe["steps"])
    assert "confirmed=true" in text and "built in browser" in text and "create_cell" in text
    assert "Start my marimo notebook and open it" in text + recipe["when"]
    assert "Add a cell that" in text + recipe["when"]
