"""Tool output names the model databases a process needs and each run environment declares.

The server sends the directory of a declared database to people who may configure the run
environment. Tool output is kept in chat transcripts, so no tool returns that directory: each
entry is rebuilt from `id` and `declared` only. A server with the feature off sends no
`modelDatabases` field, and the tools then add none.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from viafoundry.process import Process

from foundry_mcp import server

PATH = "/placeholder/model-db-directory"

DECLARATIONS = [
    {"id": "db_alpha", "declared": True, "path": PATH, "directory": PATH},
    {"id": "db_beta", "declared": False},
]
PUBLIC = [{"id": "db_alpha", "declared": True}, {"id": "db_beta", "declared": False}]

MALFORMED = [
    None,
    "",
    PATH,
    [PATH],
    {"declared": True, "path": PATH},
    {"id": PATH, "declared": True},
    {"id": {"path": PATH}, "declared": True},
    {"id": "db_alpha", "declared": PATH},
    {"id": "db_beta", "declared": True, "nested": {"path": PATH}},
]


def _run_environment(databases):
    environment = {"id": 7, "name": "cluster", "username": "someone", "executor": "local"}
    if databases is not ...:
        environment["modelDatabases"] = databases
    return environment


def _details(databases=DECLARATIONS):
    return {
        "name": "a run",
        "permission": 3,
        "groupId": None,
        "inputs": [],
        "processOptions": {},
        "advancedSettings": {"docker": {"enabled": False}},
        "runEnvironment": {"selectedId": 7, "availableList": [_run_environment(databases)]},
    }


def _run_client(details):
    client = MagicMock()

    def call(method, endpoint, **kwargs):
        if endpoint == "/api/v1/run/new-run-attempt":
            return {"id": 1}
        if endpoint == "/api/v1/run/1/details":
            return json.loads(json.dumps(details))
        if endpoint == "/api/v1/run/1/parameter-list":
            return {"inputs": {}}
        if endpoint == "/api/v1/run/list":
            return {"data": []}
        return {}

    client.call.side_effect = call
    return client


RUN_TOOLS = {
    "details": lambda: server.get_run_details("1"),
    "details_verbose": lambda: server.get_run_details("1", verbose=True),
    "details_fields": lambda: server.get_run_details("1", fields=["runEnvironment"]),
    "list_run_environments": lambda: server.list_run_environments("1"),
    "create_run": lambda: server.create_run(1, 2, "a run"),
    "preflight_run": lambda: server.preflight_run("1"),
    "advanced_settings": lambda: server.get_run_advanced_settings("1"),
    "diff_run_defaults": lambda: server.diff_run_defaults("1"),
}

# Where each tool that shows run environments puts the first one.
SHOWN_AT = {
    "details_verbose": lambda out: out["runEnvironment"]["availableList"][0],
    "details_fields": lambda out: out["runEnvironment"]["availableList"][0],
    "list_run_environments": lambda out: out["data"]["run_environments"][0],
    "create_run": lambda out: out["data"]["run_environments"][0],
}


def _call_run_tool(tool, details):
    with patch.object(server, "get_client", return_value=_run_client(details)):
        return RUN_TOOLS[tool]()


@pytest.mark.parametrize("tool", sorted(RUN_TOOLS))
def test_no_run_tool_returns_a_database_directory(tool):
    assert PATH not in _call_run_tool(tool, _details())


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
def test_declared_and_undeclared_databases_are_shown(tool):
    shown = SHOWN_AT[tool](json.loads(_call_run_tool(tool, _details())))
    assert shown["modelDatabases"] == PUBLIC


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
def test_a_field_the_server_leaves_out_stays_out(tool):
    out = _call_run_tool(tool, _details(databases=...))
    assert "modelDatabases" not in SHOWN_AT[tool](json.loads(out))
    assert "modelDatabases" not in out


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
@pytest.mark.parametrize("databases", [None, PATH, {"path": PATH}, 3, [PATH], MALFORMED[:-1]])
def test_a_malformed_list_is_left_out(tool, databases):
    out = _call_run_tool(tool, _details(databases))
    assert PATH not in out
    assert "modelDatabases" not in SHOWN_AT[tool](json.loads(out))


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
def test_malformed_entries_are_dropped_and_good_ones_kept(tool):
    out = _call_run_tool(tool, _details(MALFORMED))
    assert PATH not in out
    assert SHOWN_AT[tool](json.loads(out))["modelDatabases"] == [{"id": "db_beta", "declared": True}]


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
def test_an_empty_list_stays_an_empty_list(tool):
    shown = SHOWN_AT[tool](json.loads(_call_run_tool(tool, _details([]))))
    assert shown["modelDatabases"] == []


@pytest.mark.parametrize("block", [
    [_run_environment(DECLARATIONS)],
    {"selected": _run_environment(DECLARATIONS)},
])
def test_an_unexpected_run_environment_shape_gives_no_directory(block):
    details = {**_details(), "runEnvironment": block}
    assert PATH not in _call_run_tool("details_verbose", details)


# ---------------------------------------------------------------------------
# The databases a process needs
# ---------------------------------------------------------------------------

NEEDS = ["db_alpha", "db_beta"]


def _process(databases):
    process = {"id": 5, "owner_id": 1, "process_group_id": 4, "name": "fold", "inputs": [], "outputs": []}
    if databases is not ...:
        process["modelDatabases"] = databases
    return process


def _process_client(databases):
    client = MagicMock()

    def call(method, endpoint, **kwargs):
        if endpoint == "/api/v1/auth/user":
            return {"id": 1}
        if endpoint == "/api/v1/process/5/revisions":
            return {"revisions": [_process(databases)]}
        if endpoint == "/api/v1/process/5":
            if method == "PUT":
                client.put_body = kwargs["data"]
            return _process(databases)
        raise AssertionError(f"unexpected call {method} {endpoint}")

    client.call.side_effect = call
    return client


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

PROCESS_TOOLS = {
    "get_process_details": (lambda: server.get_process_details("5"), lambda out: out),
    "get_process_revisions": (lambda: server.get_process_revisions("5"), lambda out: out[0]),
    "create_process": (lambda: server.create_process(dict(PROCESS_DATA)), lambda out: out),
    "update_process": (lambda: server.update_process("5", dict(PROCESS_DATA)), lambda out: out),
    "duplicate_process": (lambda: server.duplicate_process("5"), lambda out: out),
}


def _call_process_tool(tool, databases):
    client = _process_client(databases)
    with patch.object(server, "get_client", return_value=client), \
            patch.object(server, "_keyed_save", return_value=_process(databases)):
        call, pick = PROCESS_TOOLS[tool]
        return pick(json.loads(call()))


@pytest.mark.parametrize("tool", sorted(PROCESS_TOOLS))
def test_the_databases_a_process_needs_are_shown(tool):
    assert _call_process_tool(tool, NEEDS)["modelDatabases"] == NEEDS


@pytest.mark.parametrize("tool", sorted(PROCESS_TOOLS))
def test_a_process_that_needs_none_shows_an_empty_list(tool):
    assert _call_process_tool(tool, [])["modelDatabases"] == []


@pytest.mark.parametrize("tool", sorted(PROCESS_TOOLS))
def test_a_process_answer_without_the_field_gets_none(tool):
    assert "modelDatabases" not in _call_process_tool(tool, ...)


@pytest.mark.parametrize("tool", sorted(PROCESS_TOOLS))
@pytest.mark.parametrize("databases", [None, PATH, 3, [{"path": PATH}]])
def test_a_malformed_process_list_is_left_out(tool, databases):
    out = _call_process_tool(tool, databases)
    assert "modelDatabases" not in out
    assert PATH not in json.dumps(out)


@pytest.mark.parametrize("tool", sorted(PROCESS_TOOLS))
def test_only_ids_are_kept_from_a_process_list(tool):
    out = _call_process_tool(tool, ["db_alpha", PATH, {"path": PATH}, None])
    assert out["modelDatabases"] == ["db_alpha"]
    assert PATH not in json.dumps(out)


@pytest.mark.parametrize("tool", [server.initiate_run, server.list_run_environments, server.get_process_details])
def test_the_tool_help_mentions_model_databases(tool):
    assert "model database" in " ".join(tool.__doc__.split())


def test_the_launch_help_covers_an_unapproved_declaration():
    assert "not approved" in " ".join(server.initiate_run.__doc__.split())


def test_the_run_details_help_says_when_declarations_show():
    text = " ".join(server.get_run_details.__doc__.split())
    assert "modelDatabases" in text and "modelDatabaseShortfall" in text


# ---------------------------------------------------------------------------
# Declared, but the launch would be refused (modelDatabaseShortfall)
# ---------------------------------------------------------------------------


def _short_details(shortfall):
    details = _details()
    if shortfall is not ...:
        details["runEnvironment"]["availableList"][0]["modelDatabaseShortfall"] = shortfall
    return details


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
@pytest.mark.parametrize("shortfall,expected", [
    (["db_alpha"], ["db_alpha"]),
    ([], []),
    (["db_alpha", PATH, {"path": PATH}, None], ["db_alpha"]),
])
def test_the_shortfall_of_an_environment_is_shown_as_ids(tool, shortfall, expected):
    out = _call_run_tool(tool, _short_details(shortfall))
    assert PATH not in out
    assert SHOWN_AT[tool](json.loads(out))["modelDatabaseShortfall"] == expected


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
@pytest.mark.parametrize("shortfall", [..., None, PATH, 3, [PATH], {"path": PATH}])
def test_an_absent_or_malformed_shortfall_is_left_out(tool, shortfall):
    out = _call_run_tool(tool, _short_details(shortfall))
    assert PATH not in out
    assert "modelDatabaseShortfall" not in out


def _preflight_checks(details):
    out = _call_run_tool("preflight_run", details)
    assert PATH not in out
    return {check["id"]: check for check in json.loads(out)["data"]["checks"]}


def test_preflight_fails_on_a_shortfall_of_the_chosen_environment():
    check = _preflight_checks(_short_details(["db_alpha", PATH, "db_beta"]))["model_databases"]
    assert set(check) == {"id", "status", "detail", "fix"}
    assert check["status"] == "fail"
    assert "db_alpha, db_beta" in check["detail"]
    assert "not declared" in check["detail"] and "not approved" in check["detail"]
    assert check["fix"]


@pytest.mark.parametrize("shortfall", [..., [], None, PATH, [PATH]])
def test_preflight_says_nothing_without_a_shortfall(shortfall):
    assert "model_databases" not in _preflight_checks(_short_details(shortfall))


def test_preflight_ignores_the_shortfall_of_another_environment():
    details = _short_details([])
    other = {**_run_environment(DECLARATIONS), "id": 8, "modelDatabaseShortfall": ["db_alpha"]}
    details["runEnvironment"]["availableList"].append(other)
    assert "model_databases" not in _preflight_checks(details)


# ---------------------------------------------------------------------------
# An executor that cannot use any model database (modelDatabaseUnsupportedBy)
# ---------------------------------------------------------------------------


def _unsupported_details(reason, shortfall=("db_alpha",)):
    details = _short_details(list(shortfall))
    if reason is not ...:
        details["runEnvironment"]["availableList"][0]["modelDatabaseUnsupportedBy"] = reason
    return details


NO_REASON = [
    ..., None, "", "   ", 3, True, ["AWS Batch"], {"path": PATH}, PATH,
    "a\\b", "~", "C:", "AWS Batch\n", "AWS\nBatch", "a" * 10000,
]


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
def test_the_reason_an_environment_is_unsupported_is_shown(tool):
    out = _call_run_tool(tool, _unsupported_details("AWS Batch"))
    assert SHOWN_AT[tool](json.loads(out))["modelDatabaseUnsupportedBy"] == "AWS Batch"


@pytest.mark.parametrize("tool", sorted(SHOWN_AT))
@pytest.mark.parametrize("reason", NO_REASON)
def test_an_absent_or_malformed_reason_is_left_out(tool, reason):
    out = _call_run_tool(tool, _unsupported_details(reason))
    assert PATH not in out
    assert "modelDatabaseUnsupportedBy" not in out


def test_preflight_says_the_executor_cannot_use_model_databases():
    details = _unsupported_details("AWS Batch", ["db_alpha", "db_beta"])
    check = _preflight_checks(details)["model_databases"]
    assert check["status"] == "fail"
    assert "db_alpha, db_beta" in check["detail"]
    assert "AWS Batch" in check["detail"] and "cannot use model databases" in check["detail"]
    text = check["detail"] + " " + check["fix"]
    assert "declare" not in text and "approved" not in text
    assert "another run environment" in check["fix"]
    assert "list_run_environments" in check["fix"]


@pytest.mark.parametrize("reason", NO_REASON)
def test_preflight_without_a_reason_still_advises_declaring(reason):
    check = _preflight_checks(_unsupported_details(reason))["model_databases"]
    assert "not declared" in check["detail"] and "not approved" in check["detail"]
    assert "declare them in an approved directory" in check["fix"]


def test_preflight_ignores_the_reason_of_another_environment():
    details = _unsupported_details(...)
    other = {**_run_environment(DECLARATIONS), "id": 8, "modelDatabaseShortfall": ["db_alpha"],
             "modelDatabaseUnsupportedBy": "AWS Batch"}
    details["runEnvironment"]["availableList"].append(other)
    check = _preflight_checks(details)["model_databases"]
    assert "not declared" in check["detail"] and "AWS Batch" not in check["detail"]
    assert "declare them in an approved directory" in check["fix"]


def test_preflight_says_nothing_about_a_reason_without_a_shortfall():
    assert "model_databases" not in _preflight_checks(_unsupported_details("AWS Batch", []))


@pytest.mark.parametrize("tool", [server.get_run_details, server.list_run_environments, server.initiate_run])
def test_the_help_covers_an_executor_that_cannot_use_model_databases(tool):
    text = " ".join(tool.__doc__.split())
    assert "executor" in text and "cannot use model databases" in text


# ---------------------------------------------------------------------------
# Revisions
# ---------------------------------------------------------------------------

MARKER = "stored-row-value"

FULL_ROW = {
    "id": 5,
    "process_group_id": 4,
    "name": "fold",
    "summary": "Fold",
    "script": "echo hi",
    "script_mode": "bash",
    "owner_id": 1,
    "perms": 3,
    "inputs": [],
    "outputs": [],
    "a_field_the_sdk_does_not_know": MARKER,
    "modelDatabases": NEEDS,
}


def _revisions(answer):
    """get_process_revisions over one server answer (an exception is raised by the call)."""
    client = MagicMock()
    if isinstance(answer, Exception):
        client.call.side_effect = answer
    else:
        client.call.return_value = answer
    with patch.object(server, "get_client", return_value=client):
        return server.get_process_revisions("5")


def test_the_other_revision_fields_are_as_the_sdk_gave_them():
    sdk_client = MagicMock()
    sdk_client.call.return_value = {"revisions": [dict(FULL_ROW)]}
    before = server.serialize_response(Process(sdk_client).get_process_revisions("5"))

    after = json.loads(_revisions({"revisions": [dict(FULL_ROW)]}))

    assert after[0].pop("modelDatabases") == NEEDS
    assert after == json.loads(json.dumps(before))


def test_a_revision_the_sdk_cannot_read_is_returned_as_stored():
    unreadable = {"id": 6, "name": None, "summary": MARKER, "modelDatabases": ["db_alpha", PATH]}

    out = _revisions({"revisions": [dict(FULL_ROW), unreadable]})

    rows = json.loads(out)
    assert [row["id"] for row in rows] == [5, 6]
    assert rows[1] == {"id": 6, "name": None, "summary": MARKER, "modelDatabases": ["db_alpha"]}
    assert "validation error" not in out


@pytest.mark.parametrize("answer", [
    RuntimeError(MARKER),
    [MARKER],
    {"revisions": MARKER},
    None,
])
def test_a_failed_revision_read_names_the_process_and_no_row_value(answer):
    assert json.loads(_revisions(answer)) == {"error": "Error 1003: Failed to get revisions for process ID 5"}
