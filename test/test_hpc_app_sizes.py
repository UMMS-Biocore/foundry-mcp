"""
Tests for launch sizes and the saved approval budget on hpc_app_launch and notebook_open.

A run environment may list named sizes (`presets`, each with per app numbers, CPU hours
and `withinBudget`) and the caller's saved `budget`. A launch the budget covers goes ahead
without asking and claims it with `approvedBy: "budget"`; any other launch asks once and
sends nothing until the person confirms. A server without sizes gets numbers and asking.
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
LAUNCH = "a2b3c4d5e6f7g2h3i4j5k6l7m2"
APPS = [{"appId": 11, "name": "Marimo notebook", "kind": "marimo"}, {"appId": 12, "name": "Shiny", "kind": "shiny"}]
VIEW = {"launchId": LAUNCH, "state": "requested", "mounts": []}
RUNNING = {**VIEW, "state": "running", "appId": 11, "profileClusterId": 7, "cpus": 1, "wallMinutes": 240}


def _row(cpus, memory_mb, wall, within=False, launchable=True, app_id=11):
    return {
        "appId": app_id,
        "cpus": cpus,
        "memoryMb": memory_mb,
        "wallMinutes": wall,
        "cpuHours": round(cpus * wall / 60, 2),
        "launchable": launchable,
        "withinBudget": within,
    }


def _options(small_within=False, medium_within=False, budget=None, shiny_only_size=False):
    presets = [
        {"name": "small", "appKind": None, "source": "default", "perApp": [_row(1, 4096, 240, small_within)]},
        {"name": "medium", "appKind": None, "source": "default", "perApp": [_row(2, 8192, 240, medium_within)]},
    ]
    if shiny_only_size:
        presets.append({"name": "big-shiny", "appKind": "shiny", "source": "owner", "perApp": [_row(4, 8192, 60, app_id=12)]})
    return {
        "environments": [
            {
                "profileClusterId": 7,
                "name": "Cluster",
                "dataRoots": [],
                "presets": presets,
                "budget": budget,
            }
        ],
        "apps": APPS,
    }


OLD_SERVER = {"environments": [{"profileClusterId": 7, "name": "Cluster", "dataRoots": []}], "apps": APPS}
BUDGET_2H = {"perLaunchCpuHours": 2, "perDayCpuHours": None, "usedTodayCpuHours": 0}
BUDGET_10H = {"perLaunchCpuHours": 10, "perDayCpuHours": 12, "usedTodayCpuHours": 0}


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
    set_credentials(HOST, "placeholder")
    hpc_apps.forget_notebooks()
    with patch.object(server, "get_client", return_value=fake), patch.object(client_module.time, "sleep"):
        yield fake
    hpc_apps.forget_notebooks()
    set_credentials(None, None)


@pytest.fixture
def http():
    with patch.object(client_module.requests, "request") as req:
        yield req


def _posts(http):
    return [c for c in http.call_args_list if c.args[0] == "POST"]


def _body(http):
    posts = _posts(http)
    assert len(posts) == 1
    return posts[0].kwargs.get("json")


# ---------------------------------------------------------------- arguments


def test_numbers_left_as_none_are_omitted_from_the_body(via_client, http):
    http.side_effect = [_response(200, OLD_SERVER), _response(201, VIEW)]
    server.hpc_app_launch(cpus=None, memory_mb=None, wall_minutes=None, confirmed=True)
    assert _body(http) == {"dataRoots": [], "appId": 11, "profileClusterId": 7}


def test_only_the_numbers_given_are_sent(via_client, http):
    http.side_effect = [_response(200, OLD_SERVER), _response(201, VIEW)]
    server.hpc_app_launch(cpus=2, confirmed=True)
    assert _body(http) == {"dataRoots": [], "cpus": 2, "appId": 11, "profileClusterId": 7}


@pytest.mark.parametrize("numbers", [{"cpus": 2}, {"memory_mb": 2048}, {"cpus": 2, "memory_mb": 2048}])
def test_a_size_with_cpus_or_memory_is_refused_before_any_request(via_client, http, numbers):
    with pytest.raises(ToolError) as e:
        server.hpc_app_launch(size="small", **numbers)
    assert json.loads(str(e.value))["reason"] == "invalid_argument"
    http.assert_not_called()


def test_a_size_with_wall_minutes_is_sent_as_both(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(size="medium", wall_minutes=60, confirmed=True)
    assert _body(http) == {"dataRoots": [], "preset": "medium", "wallMinutes": 60, "appId": 11, "profileClusterId": 7}


def test_an_unknown_size_names_the_sizes_there_and_sends_nothing(via_client, http):
    http.side_effect = [_response(200, _options())]
    with pytest.raises(ToolError) as e:
        server.hpc_app_launch(size="huge", confirmed=True)
    answer = json.loads(str(e.value))
    assert answer["reason"] == "invalid_argument"
    assert answer["sizes"] == ["small", "medium"]
    assert _posts(http) == []


def test_a_size_for_another_app_kind_is_not_offered(via_client, http):
    http.side_effect = [_response(200, _options(shiny_only_size=True))]
    with pytest.raises(ToolError) as e:
        server.hpc_app_launch(app="marimo", size="big-shiny", confirmed=True)
    assert json.loads(str(e.value))["sizes"] == ["small", "medium"]


def test_size_names_match_without_case(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(size="Medium", confirmed=True)
    assert _body(http)["preset"] == "medium"


# ---------------------------------------------------------------- default size


def test_no_size_and_no_numbers_picks_small_and_asks_first(via_client, http):
    http.side_effect = [_response(200, _options())]
    answer = json.loads(server.hpc_app_launch())
    assert answer["state"] == "needs_confirmation"
    assert answer["size"] == "small"
    assert answer["cpu_hours_at_most"] == 4
    assert (answer["cpus"], answer["memory_mb"], answer["wall_minutes"]) == (1, 4096, 240)
    assert _posts(http) == []


def test_confirmed_default_launch_sends_small_and_no_approval_claim(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(confirmed=True)
    body = _body(http)
    assert body["preset"] == "small"
    assert "approvedBy" not in body
    assert not {"cpus", "memoryMb", "wallMinutes"} & set(body)


def test_wall_minutes_alone_keeps_the_default_size(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(wall_minutes=30, confirmed=True)
    assert _body(http)["preset"] == "small"
    assert _body(http)["wallMinutes"] == 30


def test_the_last_stated_size_is_used_when_none_is_given(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW), _response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(size="medium", confirmed=True)
    server.hpc_app_launch(confirmed=True)
    posts = _posts(http)
    assert [p.kwargs["json"]["preset"] for p in posts] == ["medium", "medium"]


def test_a_defaulted_size_is_not_remembered_as_stated(via_client, http):
    http.side_effect = [_response(200, _options()), _response(201, VIEW)]
    server.hpc_app_launch(confirmed=True)
    assert hpc_apps._LAST_SIZE == {}


# ---------------------------------------------------------------- budget


def test_within_budget_launches_without_asking_and_claims_the_budget(via_client, http):
    http.side_effect = [_response(200, _options(small_within=True, budget=BUDGET_10H)), _response(201, VIEW)]
    answer = json.loads(server.hpc_app_launch())
    body = _body(http)
    assert body["approvedBy"] == "budget"
    assert body["preset"] == "small"
    assert answer["approved_by"] == "budget"
    assert answer["cpu_hours_at_most"] == 4
    assert "CPU hours" in answer["next_step"]


def test_over_budget_asks_with_the_cost_and_names_the_budget(via_client, http):
    http.side_effect = [_response(200, _options(budget=BUDGET_2H))]
    answer = json.loads(server.hpc_app_launch())
    assert answer["state"] == "needs_confirmation"
    assert _posts(http) == []
    assert "4 CPU hours" in answer["next_step"]
    assert "above your 2 CPU hour approval per launch" in answer["next_step"]


def test_over_budget_once_confirmed_launches_without_an_approval_claim(via_client, http):
    http.side_effect = [_response(200, _options(budget=BUDGET_2H)), _response(201, VIEW)]
    server.hpc_app_launch(confirmed=True)
    assert "approvedBy" not in _body(http)


def test_over_the_day_budget_names_what_was_used(via_client, http):
    budget = {"perLaunchCpuHours": None, "perDayCpuHours": 6, "usedTodayCpuHours": 3}
    http.side_effect = [_response(200, _options(budget=budget))]
    answer = json.loads(server.hpc_app_launch())
    assert "6 CPU hours a day" in answer["next_step"]
    assert "3 used in the last 24 hours" in answer["next_step"]


def test_no_saved_budget_points_to_the_launch_preferences_page(via_client, http):
    http.side_effect = [_response(200, _options())]
    answer = json.loads(server.hpc_app_launch())
    assert answer["launch_preferences"] == f"{HOST}/settings/launch-preferences"
    assert "only the person" in answer["next_step"]


def test_a_changed_walltime_is_checked_against_the_budget_here(via_client, http):
    # medium at 60 minutes is 2 CPU hours: inside a 2 hour per launch budget though the row says no.
    http.side_effect = [_response(200, _options(budget=BUDGET_2H)), _response(201, VIEW)]
    server.hpc_app_launch(size="medium", wall_minutes=60)
    assert _body(http)["approvedBy"] == "budget"


def test_a_budget_with_both_limits_empty_always_asks(via_client, http):
    empty = {"perLaunchCpuHours": None, "perDayCpuHours": None, "usedTodayCpuHours": 0}
    http.side_effect = [_response(200, _options(budget=empty))]
    answer = json.loads(server.hpc_app_launch(size="small", wall_minutes=1))
    assert answer["state"] == "needs_confirmation"
    assert _posts(http) == []


def test_explicit_numbers_inside_the_budget_claim_it(via_client, http):
    http.side_effect = [_response(200, _options(budget=BUDGET_2H)), _response(201, VIEW)]
    server.hpc_app_launch(cpus=1, memory_mb=1024, wall_minutes=60)
    assert _body(http)["approvedBy"] == "budget"


def test_numbers_the_server_would_fill_in_never_claim_the_budget(via_client, http):
    http.side_effect = [_response(200, _options(budget=BUDGET_10H))]
    answer = json.loads(server.hpc_app_launch(cpus=1))
    assert answer["state"] == "needs_confirmation"


def test_a_budget_refusal_at_launch_asks_instead_of_failing(via_client, http):
    refused = {"reason": "over_approval_budget", "message": "Above the saved approval budget."}
    http.side_effect = [_response(200, _options(small_within=True, budget=BUDGET_10H)), _response(409, refused)]
    answer = json.loads(server.hpc_app_launch())
    assert answer["state"] == "needs_confirmation"
    assert "nothing was launched" in answer["next_step"]
    assert len(_posts(http)) == 1


def test_a_budget_refusal_after_confirmation_launches_without_asking_again(via_client, http):
    refused = {"reason": "over_approval_budget", "message": "Above the saved approval budget."}
    http.side_effect = [
        _response(200, _options(small_within=True, budget=BUDGET_10H)),
        _response(409, refused),
        _response(201, VIEW),
    ]
    answer = json.loads(server.hpc_app_launch(confirmed=True))
    posts = _posts(http)
    assert len(posts) == 2
    assert posts[0].kwargs["json"]["approvedBy"] == "budget"
    assert "approvedBy" not in posts[1].kwargs["json"]
    assert answer.get("state") != "needs_confirmation"
    assert "approved_by" not in answer


# ---------------------------------------------------------------- a server without sizes


def test_old_server_without_sizes_asks_with_the_default_numbers(via_client, http):
    http.side_effect = [_response(200, OLD_SERVER)]
    answer = json.loads(server.hpc_app_launch())
    assert answer["state"] == "needs_confirmation"
    assert "size" not in answer
    assert answer["cpu_hours_at_most"] == 1
    assert _posts(http) == []


def test_old_server_confirmed_launch_sends_neither_size_nor_claim(via_client, http):
    http.side_effect = [_response(200, OLD_SERVER), _response(201, VIEW)]
    server.hpc_app_launch(confirmed=True)
    assert _body(http) == {"dataRoots": [], "appId": 11, "profileClusterId": 7}


def test_old_server_refuses_a_named_size(via_client, http):
    http.side_effect = [_response(200, OLD_SERVER)]
    with pytest.raises(ToolError) as e:
        server.hpc_app_launch(size="small", confirmed=True)
    assert json.loads(str(e.value))["reason"] == "sizes_not_offered"
    assert _posts(http) == []


# ---------------------------------------------------------------- notebook_open


def test_notebook_open_within_budget_launches_without_confirmation(via_client, http):
    http.side_effect = [
        _response(200, _options(small_within=True, budget=BUDGET_10H)),
        _response(200, []),
        _response(201, RUNNING),
    ]
    answer = json.loads(server.notebook_open())
    assert answer["state"] == "running"
    assert _body(http)["approvedBy"] == "budget"


def test_notebook_open_takes_a_size(via_client, http):
    http.side_effect = [_response(200, _options()), _response(200, [])]
    answer = json.loads(server.notebook_open(size="medium"))
    assert answer["state"] == "needs_confirmation"
    assert answer["size"] == "medium"
    assert answer["cpu_hours_at_most"] == 8


# ---------------------------------------------------------------- tool text


def test_tool_text_states_the_budget_rule_and_no_write_tool():
    for tool in (server.hpc_app_launch, server.notebook_open):
        doc = " ".join(tool.__doc__.split())
        assert "budget" in doc
        assert "Launch Preferences" in doc
        assert "cannot set" in doc
