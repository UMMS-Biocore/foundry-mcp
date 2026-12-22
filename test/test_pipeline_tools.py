"""Tests for get_pipeline, list_pipeline_revisions, create_pipeline_config,
create_pipeline and update_pipeline.

The SDK's real Pipelines and PipelineBuilder run against a mocked `call`, so
these hold the tools to the exact edge strings the editor saves. The process
and pipeline fixtures are pipelines 1777 and 1545 as the server returned them
on 2026-10-19.
"""
import asyncio
import copy
import json
import sys
from unittest.mock import MagicMock, patch

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from viafoundry.pipelines import DEFAULT_PIPE_CONFIG, NODE_KEY, PipelineBuilder, Pipelines, parse_edge, parse_nodes

from src.foundry_mcp import server


def _param(pid, name, file_type, qualifier, sname=None):
    return {"parameter_id": pid, "name": name, "file_type": file_type, "qualifier": qualifier, "sname": sname or name}


PROCESSES = {
    3017: {"name": "gpu_smoke_check",
           "inputs": [_param(252, "text", "text", "val", "label")],
           "outputs": [_param(201, "outputFileTxt", "txt", "file", '"gpu_check.txt"')]},
    2357: {"name": "Xenium_Download_Dataset",
           "inputs": [_param(639, "samplesheet", "samplesheet", "set")],
           "outputs": [_param(131, "outputDir", "directory", "set")]},
    2356: {"name": "Xenium_Data_Analysis",
           "inputs": [_param(637, "inputDir", "directory", "set"),
                      _param(547, "inputFileTsv", "tsv", "file", "metadatasheet"),
                      _param(638, "inputFileTsv", "tsv", "set", "cellstats")],
           "outputs": [_param(385, "rdsFile", "RDS", "file"), _param(164, "outputHTML", "html", "file")]},
}

DETAILS_1777 = {
    "updateAllowed": True,
    "pipeline": {"main_pipeline_1777": {
        "id": 1777, "name": "GPU smoke check (bootcamp)", "summary": "s", "description": "",
        "pipeline_group_id": 667, "pipeline_type": "ViaFoundry", "version": "1.0.0",
        "rev_comment": "Initial Version", "perms": 3, "pin": "false", "publicly_searchable": "false",
        "script_pipe_config": DEFAULT_PIPE_CONFIG,
        "nodes": json.dumps({"g-1": [354.6, 389, "3017", "gpu_smoke_check", {}],
                             "g-2": [82.3, 453.7, "inPro", "inputParam", {}],
                             "g-3": [768.0, 453.7, "outPro", "outputParam", {}]}),
        "edges": json.dumps({"edges": ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]}),
        "mainG": json.dumps({"mainG": [61.9, 72.4, 0.7]}),
    }},
}

EDGES_1545 = [
    "o-2357-0-131-5_i-2356-0-637-0", "o-inPro-1-639-7_i-2357-0-639-5", "o-inPro-1-638-9_i-2356-1-547-0",
    "o-inPro-1-638-9_i-2356-2-638-0", "i-outPro-1-164-4_o-2356-1-164-0", "i-outPro-1-385-3_o-2356-0-385-0",
]
NAMES_1545 = {"g-0": "Xenium_Data_Analysis", "g-3": "Analysis_Results_RDS", "g-4": "HTML_Report",
              "g-5": "Xenium_Download_Dataset", "g-7": "samplesheet", "g-9": "metadatasheet"}

# Saved node settings, on a pipeline shaped like one the editor saves.
INPUT_SETTINGS = {"defVal": "abc", "dropDown": "a,b", "showSett": "", "inDescOpt": "<b>d</b>", "inLabelOpt": "Label"}
OUTPUT_SETTINGS = {"pubWeb": "html", "pubWebApp": {"app": ["2"], "extension": "html", "launchRunCheck": "false",
                   "launchRunId": "", "launchRunParam": None, "mountAppFile": "false"},
                   "pubDmeta": {"filename": "f.tsv", "feature": "x"}}
PROBE = {"pubWebApp": {"app": ["5"]}}   # the editor writes no settings on process or module nodes; the backend reads pubWebApp there
MODULE_DETAILS = {"updateAllowed": True, "pipeline": {"main_pipeline_1777": {"id": 1777, "name": "Inner", "perms": 3, "pin": "false",
    "nodes": json.dumps({"g-1": [1, 1, "3017", "check", {}], "g-2": [0, 0, "inPro", "label", {}], "g-3": [2, 2, "outPro", "rep", {}]}),
    "edges": json.dumps({"edges": ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]}),
    "mainG": json.dumps({"mainG": [0, 0, 1]})}}}
STORED_NODES_RAW = {"g-5": [10, 10, "inPro", "label", INPUT_SETTINGS], "g-2": [20, 20, "3017", "check", PROBE],
                    "g-7": [30, 30, "p1777", "Inner module", PROBE], "g-9": [40, 40, "outPro", "report", OUTPUT_SETTINGS]}
STORED_EDGES = ["o-inPro-1-252-5_i-3017-0-252-2", "i-outPro-1-201-9_o-3017-0-201-2"]


def _stored(nodes=STORED_NODES_RAW, edges=STORED_EDGES):
    """The details envelope for pipeline 1900 (perms 3, pin "false", the default pipe config)."""
    return _pipeline_details(1900, "Stored settings", nodes, edges, script_pipe_config=DEFAULT_PIPE_CONFIG)


def _settings_client(**kw):
    """A fake client holding pipeline 1900 with saved settings; any default can be replaced."""
    args = dict(details=_stored(), modules={1777: MODULE_DETAILS},
                revisions={"total": 1, "data": [{"id": 1900}]}, created={"id": 1900})
    args.update(kw)
    return _client(**args)

GRAPH_1777 = dict(
    processes=[{"key": "check", "process_id": 3017}],
    inputs=[{"key": "label", "name": "inputParam"}],
    outputs=[{"key": "report", "name": "outputParam"}],
    connections=[{"from": "label", "to": "check"}, {"from": "check", "to": "report"}],
)

GRAPH_1545 = dict(
    processes=[{"key": "download", "process_id": 2357}, {"key": "analysis", "process_id": 2356}],
    inputs=[{"key": "samplesheet"}, {"key": "metadatasheet"}],
    outputs=[{"key": "rds", "name": "Analysis_Results_RDS", "publish": "rdata"},
             {"key": "html", "name": "HTML_Report", "publish": "html"}],
    connections=[
        {"from": "download", "to": "analysis", "input": "inputDir"},
        {"from": "samplesheet", "to": "download"},
        {"from": "metadatasheet", "to": "analysis", "input": 2},
        {"from": "metadatasheet", "to": "analysis", "input": "metadatasheet"},
        {"from": "analysis", "to": "html", "output": "outputHTML"},
        {"from": "analysis", "to": "rds", "output": 385},
    ],
)


def _client(processes=PROCESSES, details=None, created=None, revisions=None, modules=None):
    """A client whose `call` answers the process, details, revisions and save endpoints.

    `modules` maps a pipeline id to its details, for pipelines used as modules.
    """
    client = MagicMock()

    def call(*args, **kwargs):
        method = kwargs.get("method", args[0] if args else None)
        endpoint = kwargs.get("endpoint", args[1] if len(args) > 1 else None)
        if method == "GET" and endpoint.startswith("/api/v1/process/"):
            pid = int(endpoint.rsplit("/", 1)[1])
            if pid not in processes:
                raise RuntimeError("404 Not Found")
            return processes[pid]
        if method == "GET" and endpoint.endswith("/details"):
            pipeline_id = int(endpoint.split("/")[-2])
            return (modules or {}).get(pipeline_id, details)
        if method == "GET" and endpoint.endswith("/revisions"):
            if isinstance(revisions, Exception):
                raise revisions
            return revisions
        if method == "POST" and endpoint == "/api/pipeline/v1":
            return created
        raise AssertionError(f"unexpected request {method} {endpoint}")

    client.call.side_effect = call
    client.pipelines = Pipelines(client)
    return client


@pytest.fixture(autouse=True)
def _saves_go_through_the_mocked_call():
    """
    create_pipeline sends its save as a keyed request (see test_idempotent_saves),
    not through the SDK's `call`. Here the save is forwarded to the mocked
    `call`, so these tests keep checking what is saved, not how it is sent.
    """
    def forward(via_client, method, endpoint, data=None, **_):
        return 200, via_client.call(method=method, endpoint=endpoint, data=data)

    with patch.object(server, "request_json", side_effect=forward):
        yield


def _run(tool, client, **kwargs):
    with patch.object(server, "get_client", return_value=client):
        return json.loads(tool(**kwargs))


def _posts(client):
    return [c for c in client.call.call_args_list if "POST" in c.args or c.kwargs.get("method") == "POST"]


def _shape(names, edges):
    """Edges with node keys replaced by node names, so graphs numbered differently compare equal."""
    shaped = set()
    for edge in edges:
        src, dst = parse_edge(edge)
        shaped.add((names[src["node"]], src["param"], src["slot"], src["parameterId"],
                    names[dst["node"]], dst["param"], dst["slot"], dst["parameterId"]))
    return shaped


def _tools():
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


@pytest.mark.parametrize("name,required", [
    ("get_pipeline", ["pipeline_id"]),
    ("create_pipeline_config", ["name", "pipeline_group_id", "processes", "connections"]),
    ("create_pipeline", ["name", "pipeline_group_id", "processes", "connections", "confirm_create"]),
    ("list_pipeline_revisions", ["pipeline_id"]),
    ("update_pipeline", ["pipeline_id", "processes", "connections", "confirm_update"]),
    ("get_pipeline_ports", ["pipeline_id"]),
])
def test_tool_is_registered_with_its_arguments(name, required):
    tool = _tools()[name]
    assert "connections" in tool.description or name in ("get_pipeline", "list_pipeline_revisions", "get_pipeline_ports")
    assert tool.description.strip()
    assert set(required) <= set(tool.inputSchema.get("required", []))


@pytest.mark.parametrize("name", ["create_pipeline", "update_pipeline"])
def test_writing_tools_warn(name):
    assert "WARNING" in _tools()[name].description


class TestConfig:
    def test_rebuilds_1777_exactly_and_writes_nothing(self):
        client = _client()
        out = _run(server.create_pipeline_config, client, name="GPU smoke check", pipeline_group_id=667, **GRAPH_1777)
        assert out["edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]
        assert {k: (n["param"], n["nodeName"]) for k, n in out["nodes"].items()} == {
            "g-1": ("3017", "gpu_smoke_check"), "g-2": ("inPro", "inputParam"), "g-3": ("outPro", "outputParam")}
        assert out["connections"] == [
            {"from": "label", "output": None, "output_slot": 1, "to": "check", "input": "text", "input_slot": 0},
            {"from": "check", "output": "outputFileTxt", "output_slot": 0, "to": "report", "input": None, "input_slot": 1},
        ]
        assert out["unconnected_inputs"] == []
        assert _posts(client) == []

    def test_the_first_next_step_asks_to_show_the_settings_too(self):
        out = _run(server.create_pipeline_config, _client(), name="n", pipeline_group_id=1, **GRAPH_1777)
        assert out["next_steps"][0] == ("Show the user the connections, the unconnected inputs and any node settings.")

    def test_rebuilds_the_1545_graph(self):
        out = _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **GRAPH_1545)
        names = {k: n["nodeName"] for k, n in out["nodes"].items()}
        assert _shape(names, out["edges"]) == _shape(NAMES_1545, EDGES_1545)
        rds = next(n for n in out["nodes"].values() if n["nodeName"] == "Analysis_Results_RDS")
        assert rds["nodeSettings"] == {"pubWeb": "rdata"}

    def test_reports_inputs_nothing_feeds(self):
        graph = dict(GRAPH_1545, connections=GRAPH_1545["connections"][:2])
        out = _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)
        assert out["unconnected_inputs"] == [
            {"process": "analysis", "input": "inputFileTsv", "slot": 1},
            {"process": "analysis", "input": "inputFileTsv", "slot": 2},
        ]

    def test_type_mismatch_is_refused_by_the_callers_key(self):
        graph = dict(GRAPH_1545, connections=[{"from": "analysis", "to": "download"}])
        with pytest.raises(ToolError) as refused:
            _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)
        detail = json.loads(str(refused.value))["detail"]
        assert "'analysis'" in detail and "g-" not in detail

    @pytest.mark.parametrize("graph,match", [
        (dict(GRAPH_1777, connections=[{"from": "label", "to": "nowhere"}]), "not the key"),
        (dict(GRAPH_1777, inputs=[{"key": "check"}]), "used twice"),
        (dict(GRAPH_1777, processes=[{"process_id": 3017}]), "needs a"),
        (dict(GRAPH_1777, processes=[], inputs=[], outputs=[], connections=[]), "at least one process"),
        (dict(GRAPH_1777, processes=[], connections=[]), "at least one process"),
        (dict(GRAPH_1777, processes=[{"key": "check", "process_id": 3017.0}]), "positive whole number"),
        (dict(GRAPH_1777, processes=[{"key": "check", "process_id": "abc"}]), "positive whole number"),
        (dict(GRAPH_1777, processes=[{"key": "check", "process_id": -5}]), "positive whole number"),
        (dict(GRAPH_1777, processes=[{"key": "check", "process_id": True}]), "positive whole number"),
    ])
    def test_malformed_graph_is_refused(self, graph, match):
        with pytest.raises(ToolError, match=match):
            _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)

    def test_a_process_id_as_digits_is_accepted(self):
        graph = dict(GRAPH_1777, processes=[{"key": "check", "process_id": "3017"}])
        out = _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)
        assert out["edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]

    def test_a_callers_key_that_looks_like_a_node_key_is_quoted_as_given(self):
        graph = dict(GRAPH_1777, processes=[{"key": "g-2", "process_id": 3017}],
                     connections=[{"from": "g-1", "to": "g-2"}])
        with pytest.raises(ToolError) as refused:
            _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)
        assert json.loads(str(refused.value))["detail"].startswith("A connection names 'g-1',")

    def test_a_pipeline_id_given_as_a_process_id_is_refused(self):
        graph = dict(GRAPH_1777, processes=[{"key": "check", "process_id": 1545}])
        with pytest.raises(ToolError, match="separate id spaces"):
            _run(server.create_pipeline_config, _client(), name="x", pipeline_group_id=1, **graph)

    def test_an_sdk_without_pipelines_is_refused(self):
        client = _client()
        client.pipelines = None
        with pytest.raises(ToolError, match="1.4.0"):
            _run(server.create_pipeline_config, client, name="x", pipeline_group_id=1, **GRAPH_1777)


class TestCreate:
    @pytest.mark.parametrize("confirm", [False, None, "true", 1])
    def test_without_consent_is_refused_before_any_request(self, confirm):
        client = _client()
        with pytest.raises(ToolError, match="confirm_create must be true"):
            _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=confirm, **GRAPH_1777)
        client.call.assert_not_called()

    @pytest.mark.parametrize("confirm", ["true", "yes", "1", 1])
    def test_a_client_cannot_consent_with_a_string_or_number(self, confirm):
        """Through the MCP layer, where lax validation would turn these into True."""
        client = _client(created={"id": 9})
        with patch.object(server, "get_client", return_value=client), pytest.raises(Exception):
            asyncio.run(server.mcp.call_tool("create_pipeline", dict(
                name="x", pipeline_group_id=1, confirm_create=confirm, **GRAPH_1777)))
        assert _posts(client) == []

    def test_a_client_consents_with_true(self):
        client = _client(created={"id": 9})
        with patch.object(server, "get_client", return_value=client):
            asyncio.run(server.mcp.call_tool("create_pipeline", dict(
                name="x", pipeline_group_id=1, confirm_create=True, **GRAPH_1777)))
        assert len(_posts(client)) == 1

    def test_creates_a_new_private_pipeline_from_the_rebuilt_graph(self):
        client = _client(created={"id": 1779, "name": "GPU smoke check"})
        out = _run(server.create_pipeline, client, name="GPU smoke check", pipeline_group_id=667,
                   confirm_create=True, summary="s", **GRAPH_1777)
        assert out["pipeline_id"] == 1779
        (post,) = _posts(client)
        body = post.kwargs["data"]
        assert "id" not in body
        assert body["permission"] == 3 and body["pipelineGroupId"] == 667 and body["summary"] == "s"
        assert body["edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]

    def test_the_pipeline_header_is_sent(self):
        client = _client(created={"id": 1779})
        _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=True,
             script_pipe_header="params.genome = 'hg38'", **GRAPH_1777)
        (post,) = _posts(client)
        assert post.kwargs["data"]["scriptPipeHeader"] == "params.genome = 'hg38'"

    def test_without_a_header_the_header_is_empty(self):
        client = _client(created={"id": 1779})
        _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=True, **GRAPH_1777)
        (post,) = _posts(client)
        assert post.kwargs["data"]["scriptPipeHeader"] == ""

    def test_a_refused_graph_writes_nothing(self):
        client = _client()
        graph = dict(GRAPH_1545, connections=[{"from": "analysis", "to": "download"}])
        with pytest.raises(ToolError, match="refused"):
            _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=True, **graph)
        assert _posts(client) == []


class TestGet:
    def test_reads_1777_and_names_its_connections(self):
        out = _run(server.get_pipeline, _client(details=DETAILS_1777), pipeline_id=1777)
        assert out["name"] == "GPU smoke check (bootcamp)" and out["updateAllowed"] is True
        assert out["edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]
        assert out["connections"] == [
            {"from": "g-2 inputParam", "output": None, "output_slot": 1,
             "to": "g-1 gpu_smoke_check", "input": "text", "input_slot": 0},
            {"from": "g-1 gpu_smoke_check", "output": "outputFileTxt", "output_slot": 0,
             "to": "g-3 outputParam", "input": None, "input_slot": 1},
        ]

    @pytest.mark.parametrize("details", [{}, None, {"pipeline": {}}])
    def test_an_id_with_no_pipeline_is_refused(self, details):
        with pytest.raises(ToolError, match="separate id spaces"):
            _run(server.get_pipeline, _client(details=details), pipeline_id=3017)

    def test_a_node_without_a_name_is_still_described(self):
        details = json.loads(json.dumps(DETAILS_1777))
        saved = details["pipeline"]["main_pipeline_1777"]
        saved["nodes"] = json.dumps({"g-1": {"xCoordinate": 0, "yCoordinate": 0, "param": "3017", "nodeSettings": {}},
                                     "g-2": [0, 0, "inPro", "inputParam", {}], "g-3": [0, 0, "outPro", "outputParam", {}]})
        out = _run(server.get_pipeline, _client(details=details), pipeline_id=1777)
        assert out["connections"][0]["to"] == "g-1 None"

    def test_an_unreadable_process_still_returns_the_graph(self):
        out = _run(server.get_pipeline, _client(processes={}, details=DETAILS_1777), pipeline_id=1777)
        assert out["edges"] and "connections_error" in out and "connections" not in out


# Pipeline 1800 uses pipeline 1777 as a module on g-1, written the way the
# editor and backend module-ports.ts number module ports: pi/po, the inner
# process id, the port's order in the module, the inner parameter id, g-N.
DETAILS_1800 = {
    "updateAllowed": True,
    "pipeline": {"main_pipeline_1800": dict(
        DETAILS_1777["pipeline"]["main_pipeline_1777"], id=1800, name="Uses a module",
        nodes=json.dumps({"g-1": [300, 400, "p1777", "GPU smoke module", {}],
                          "g-2": [80, 450, "inPro", "label", {}],
                          "g-3": [700, 450, "outPro", "report", {}],
                          "g-4": [700, 600, "outPro", "unused", {}]}),
        edges=json.dumps({"edges": ["o-inPro-1-252-2_pi-3017-0-252-1", "i-outPro-1-201-3_po-3017-0-201-1"]}),
    )},
}

# A module whose input is fed by nothing: 1777's graph saved without its inPro edge.
DETAILS_1800_UNFED = {
    "updateAllowed": True,
    "pipeline": {"main_pipeline_1800": dict(
        DETAILS_1800["pipeline"]["main_pipeline_1800"],
        edges=json.dumps({"edges": ["po-3017-0-201-1_i-outPro-1-201-3"]}),
    )},
}


class TestGetModules:
    def test_names_a_module_s_ports_by_the_module_s_input_and_output_nodes(self):
        client = _client(details=DETAILS_1800, modules={1777: DETAILS_1777})
        out = _run(server.get_pipeline, client, pipeline_id=1800)
        assert "connections_error" not in out
        assert out["connections"] == [
            {"from": "g-2 label", "output": None, "output_slot": 1,
             "to": "g-1 GPU smoke module", "input": "inputParam", "input_slot": 0},
            {"from": "g-1 GPU smoke module", "output": "outputParam", "output_slot": 0,
             "to": "g-3 report", "input": None, "input_slot": 1},
        ]
        assert out["unconnected_inputs"] == []
        assert out["modules"] == [{"node": "g-1", "pipeline_id": 1777}]

    def test_an_end_written_module_side_first_still_reads_in_dataflow_order(self):
        client = _client(details=DETAILS_1800_UNFED, modules={1777: DETAILS_1777})
        out = _run(server.get_pipeline, client, pipeline_id=1800)
        assert out["connections"] == [
            {"from": "g-1 GPU smoke module", "output": "outputParam", "output_slot": 0,
             "to": "g-3 report", "input": None, "input_slot": 1},
        ]
        assert out["unconnected_inputs"] == [{"process": "g-1 GPU smoke module", "input": "inputParam", "slot": 0}]

    def test_an_unreadable_module_still_returns_the_graph(self):
        client = _client(details=DETAILS_1800, modules={1777: {}})
        out = _run(server.get_pipeline, client, pipeline_id=1800)
        assert out["edges"] and "connections_error" in out and "connections" not in out


    def test_returns_its_graph_as_the_arguments_a_save_takes(self):
        client = _client(details=DETAILS_1800, modules={1777: DETAILS_1777})
        out = _run(server.get_pipeline, client, pipeline_id=1800)
        assert out["graph"] == {
            "processes": [],
            "modules": [{"key": "g-1", "pipeline_id": 1777, "name": "GPU smoke module", "x": 300, "y": 400}],
            "inputs": [{"key": "g-2", "name": "label", "x": 80, "y": 450}],
            "outputs": [{"key": "g-3", "name": "report", "x": 700, "y": 450},
                        {"key": "g-4", "name": "unused", "x": 700, "y": 600}],
            "connections": [{"from": "g-2", "to": "g-1", "input": 0}, {"from": "g-1", "output": 0, "to": "g-3"}],
        }


class TestGetSettings:
    def test_each_graph_entry_carries_its_saved_settings(self):
        graph = _run(server.get_pipeline, _settings_client(), pipeline_id=1900)["graph"]
        assert graph["inputs"] == [{"key": "g-5", "name": "label", "x": 10, "y": 10, "settings": INPUT_SETTINGS}]
        assert graph["processes"] == [{"key": "g-2", "name": "check", "x": 20, "y": 20, "process_id": 3017,
                                       "settings": PROBE}]
        assert graph["modules"] == [{"key": "g-7", "name": "Inner module", "x": 30, "y": 30, "pipeline_id": 1777,
                                     "settings": PROBE}]
        assert graph["outputs"] == [{"key": "g-9", "name": "report", "x": 40, "y": 40, "publish": "html",
                                     "settings": OUTPUT_SETTINGS}]

    def test_empty_settings_leave_the_graph_as_it_was(self):
        out = _run(server.get_pipeline, _client(details=DETAILS_1777), pipeline_id=1777)
        assert out["graph"] == {
            "processes": [{"key": "g-1", "name": "gpu_smoke_check", "x": 354.6, "y": 389, "process_id": 3017}],
            "modules": [],
            "inputs": [{"key": "g-2", "name": "inputParam", "x": 82.3, "y": 453.7}],
            "outputs": [{"key": "g-3", "name": "outputParam", "x": 768.0, "y": 453.7}],
            "connections": [{"from": "g-2", "to": "g-1", "input": 0}, {"from": "g-1", "output": 0, "to": "g-3"}],
        }

    def test_null_settings_leave_no_settings_key(self):
        def node(x, param, name):
            return {"xCoordinate": x, "yCoordinate": x, "param": param, "nodeName": name, "nodeSettings": None}

        nodes = {"g-5": node(10, "inPro", "label"), "g-2": node(20, "3017", "check"),
                 "g-7": node(30, "p1777", "Inner module"), "g-9": node(40, "outPro", "report")}
        client = _settings_client(details=_stored(nodes=nodes))
        out = _run(server.get_pipeline, client, pipeline_id=1900)
        assert sorted(out["nodes"]) == ["g-2", "g-5", "g-7", "g-9"]
        assert all(saved["nodeSettings"] is None for saved in out["nodes"].values())
        graph = out["graph"]
        entries = graph["inputs"] + graph["processes"] + graph["modules"] + graph["outputs"]
        assert len(entries) == 4
        assert all("settings" not in entry for entry in entries)
        assert "publish" not in graph["outputs"][0]

    def test_the_nodes_field_keeps_the_stored_settings(self):
        out = _run(server.get_pipeline, _settings_client(), pipeline_id=1900)
        assert {key: node["nodeSettings"] for key, node in out["nodes"].items()} == {
            "g-5": INPUT_SETTINGS, "g-2": PROBE, "g-7": PROBE, "g-9": OUTPUT_SETTINGS}
        assert out["nodes"]["g-5"]["nodeSettings"] == INPUT_SETTINGS
        assert out["nodes"]["g-9"]["nodeSettings"] == OUTPUT_SETTINGS

    def test_the_returned_settings_are_a_deep_copy(self):
        nodes = parse_nodes(json.dumps(STORED_NODES_RAW))
        graph = server._graph_arguments(nodes, STORED_EDGES)
        output = graph["outputs"][0]
        assert output["settings"]["pubWebApp"]["app"] == ["2"]
        output["settings"]["pubWebApp"]["app"].append("9")
        output["settings"]["pubDmeta"]["feature"] = "changed"
        graph["inputs"][0]["settings"]["dropDown"] = "changed"
        assert nodes["g-9"]["nodeSettings"]["pubWebApp"]["app"] == ["2"]
        assert nodes["g-9"]["nodeSettings"]["pubDmeta"]["feature"] == "x"
        assert nodes["g-5"]["nodeSettings"]["dropDown"] == "a,b"
        assert nodes["g-9"]["nodeSettings"] == OUTPUT_SETTINGS


def _pipeline_details(pipeline_id, name, nodes, edges, **fields):
    """Details as GET /api/pipeline/v1/{id}/details returns them, on 1777's saved fields."""
    saved = dict(DETAILS_1777["pipeline"]["main_pipeline_1777"], id=pipeline_id, name=name,
                 nodes=json.dumps(nodes), edges=json.dumps({"edges": edges}), **fields)
    return {"updateAllowed": True, "pipeline": {f"main_pipeline_{pipeline_id}": saved}}


PARAMS_1545 = {"g-0": "2356", "g-3": "outPro", "g-4": "outPro", "g-5": "2357", "g-7": "inPro", "g-9": "inPro"}
DETAILS_1545 = _pipeline_details(
    1545, "Xenium", {n: [0, 0, PARAMS_1545[n], name, {}] for n, name in NAMES_1545.items()}, EDGES_1545)

# 1800's graph as tool arguments: 1777 as a module between a pipeline input and output.
GRAPH_1800 = dict(
    processes=[],
    modules=[{"key": "smoke", "pipeline_id": 1777, "name": "GPU smoke module"}],
    inputs=[{"key": "label"}],
    outputs=[{"key": "report"}],
    connections=[{"from": "label", "to": "smoke", "input": "inputParam"},
                 {"from": "smoke", "to": "report", "output": 0}],
)


class TestPorts:
    def test_lists_a_pipeline_s_ports_as_a_module(self):
        client = _client(details=DETAILS_1545, processes=PROCESSES)
        out = _run(server.get_pipeline_ports, client, pipeline_id=1545)
        assert out["pipeline_id"] == 1545 and out["name"] == "Xenium"
        assert out["inputs"] == [
            {"slot": 0, "name": "samplesheet", "process_id": 2357, "parameter_id": 639,
             "file_type": "samplesheet", "qualifier": "set"},
            {"slot": 1, "name": "metadatasheet", "process_id": 2356, "parameter_id": 638,
             "file_type": "tsv", "qualifier": "set"},
        ]
        assert [(p["slot"], p["name"], p["file_type"]) for p in out["outputs"]] == \
            [(0, "HTML_Report", "html"), (1, "Analysis_Results_RDS", "RDS")]
        assert _posts(client) == []

    @pytest.mark.parametrize("details", [{}, None, {"pipeline": {}}])
    def test_an_id_with_no_pipeline_is_refused(self, details):
        with pytest.raises(ToolError, match="could not be read"):
            _run(server.get_pipeline_ports, _client(details=details), pipeline_id=3017)


class TestConfigModules:
    def test_rebuilds_1800_exactly(self):
        client = _client(modules={1777: DETAILS_1777})
        out = _run(server.create_pipeline_config, client, name="x", pipeline_group_id=1, **GRAPH_1800)
        assert out["edges"] == ["o-inPro-1-252-2_pi-3017-0-252-1", "i-outPro-1-201-3_po-3017-0-201-1"]
        assert out["nodes"]["g-1"]["param"] == "p1777" and out["nodes"]["g-1"]["nodeName"] == "GPU smoke module"
        assert out["connections"] == [
            {"from": "label", "output": None, "output_slot": 1, "to": "smoke", "input": "inputParam", "input_slot": 0},
            {"from": "smoke", "output": "outputParam", "output_slot": 0, "to": "report", "input": None, "input_slot": 1},
        ]
        assert _posts(client) == []

    def test_a_module_feeds_a_process_and_reports_its_unfed_inputs(self):
        graph = dict(
            processes=[{"key": "analysis", "process_id": 2356}],
            modules=[{"key": "xenium", "pipeline_id": 1545}],
            connections=[{"from": "xenium", "to": "analysis", "output": "HTML_Report", "input": "inputDir"}],
        )
        with pytest.raises(ToolError, match="'xenium' output HTML_Report"):
            _run(server.create_pipeline_config, _client(modules={1545: DETAILS_1545}), name="x", pipeline_group_id=1, **graph)
        graph["connections"] = []
        out = _run(server.create_pipeline_config, _client(modules={1545: DETAILS_1545}), name="x", pipeline_group_id=1, **graph)
        assert {"process": "xenium", "input": "metadatasheet", "slot": 1} in out["unconnected_inputs"]

    @pytest.mark.parametrize("modules,match", [
        ([{"key": "smoke", "pipeline_id": "abc"}], "positive whole number"),
        ([{"pipeline_id": 1777}], "needs a"),
        ([{"key": "smoke", "pipeline_id": 4242}], "could not be read"),
    ])
    def test_a_malformed_module_is_refused(self, modules, match):
        graph = dict(GRAPH_1800, modules=modules, connections=[])
        with pytest.raises(ToolError, match=match):
            _run(server.create_pipeline_config, _client(modules={1777: DETAILS_1777, 4242: {}}),
                 name="x", pipeline_group_id=1, **graph)

    def test_an_unknown_module_port_is_refused_by_the_callers_key(self):
        graph = dict(GRAPH_1800, connections=[{"from": "label", "to": "smoke", "input": "nope"}])
        with pytest.raises(ToolError) as refused:
            _run(server.create_pipeline_config, _client(modules={1777: DETAILS_1777}), name="x", pipeline_group_id=1, **graph)
        assert "'smoke' has no input matching 'nope'" in json.loads(str(refused.value))["detail"]

    def test_create_saves_the_module_edges(self):
        client = _client(modules={1777: DETAILS_1777}, created={"id": 1801})
        _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=True, **GRAPH_1800)
        (post,) = _posts(client)
        assert post.kwargs["data"]["edges"] == ["o-inPro-1-252-2_pi-3017-0-252-1", "i-outPro-1-201-3_po-3017-0-201-1"]


class TestUpdateModules:
    def test_a_pipeline_holding_a_module_round_trips_through_get_pipeline(self):
        client = _client(details=DETAILS_1800, modules={1777: DETAILS_1777}, created={"id": 1800})
        graph = _run(server.get_pipeline, client, pipeline_id=1800)["graph"]
        out = _run(server.update_pipeline, client, pipeline_id=1800, confirm_update=True, **graph)
        (post,) = _posts(client)
        saved = DETAILS_1800["pipeline"]["main_pipeline_1800"]
        assert post.kwargs["data"]["edges"] == json.loads(saved["edges"])["edges"] == out["edges"]
        assert {k: (n["param"], n["nodeName"], n["xCoordinate"]) for k, n in post.kwargs["data"]["nodes"].items()} == \
            {k: (n[2], n[3], n[0]) for k, n in json.loads(saved["nodes"]).items()}

    @pytest.mark.parametrize("module_id,modules,revisions", [
        (1777, {}, None),
        (1790, {}, {"total": 2, "data": [{"id": 1790}, {"id": 1777}]}),
        (1800, {1800: DETAILS_1800}, None),
    ])
    def test_a_module_that_is_or_holds_this_pipeline_or_a_revision_is_refused(self, module_id, modules, revisions):
        client = _client(details=DETAILS_1777, modules=modules, revisions=revisions, created={"id": 1777})
        graph = dict(GRAPH_1800, modules=[{"key": "smoke", "pipeline_id": module_id}], connections=[])
        with pytest.raises(ToolError, match="cannot hold itself"):
            _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True, **graph)
        assert _posts(client) == []

    def test_unreadable_revisions_refuse_a_save_with_a_module(self):
        client = _client(details=DETAILS_1777, modules={1800: DETAILS_1800}, revisions=RuntimeError("500"))
        with pytest.raises(ToolError, match="revisions"):
            _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True,
                 **dict(GRAPH_1800, modules=[{"key": "smoke", "pipeline_id": 1800}], connections=[]))
        assert _posts(client) == []


# Pipeline 1545's revision list as the server returned it on 2026-10-19.
REVISIONS_1545 = {"total": 2, "data": [
    {"id": 1776, "version": "1.0.4", "revId": 1, "revComment": "Takes the sheet once", "revUUID": "u2",
     "createdAt": "2026-10-10T00:00:00.000Z"},
    {"id": 1545, "version": "1.0.3", "revId": 0, "revComment": "Initial Version", "revUUID": "u1",
     "createdAt": "2026-09-01T00:00:00.000Z"},
]}


class TestRevisions:
    def test_lists_each_revision_with_its_own_pipeline_id(self):
        client = _client(revisions=REVISIONS_1545)
        out = _run(server.list_pipeline_revisions, client, pipeline_id=1545)
        assert out["pipeline_id"] == 1545 and out["total"] == 2
        assert out["revisions"] == [
            {"pipeline_id": 1776, "version": "1.0.4", "rev_id": 1, "rev_comment": "Takes the sheet once",
             "created_at": "2026-10-10T00:00:00.000Z", "is_this_id": False},
            {"pipeline_id": 1545, "version": "1.0.3", "rev_id": 0, "rev_comment": "Initial Version",
             "created_at": "2026-09-01T00:00:00.000Z", "is_this_id": True},
        ]
        assert _posts(client) == []

    @pytest.mark.parametrize("revisions", [{"total": 0, "data": []}, {}, None, RuntimeError("404 Not Found")])
    def test_an_id_with_no_revisions_is_refused(self, revisions):
        with pytest.raises(ToolError, match="separate id spaces"):
            _run(server.list_pipeline_revisions, _client(revisions=revisions), pipeline_id=3017)


def _details(**fields):
    """DETAILS_1777 with some saved fields changed."""
    details = json.loads(json.dumps(DETAILS_1777))
    details["pipeline"]["main_pipeline_1777"].update(fields)
    return details


# 1777's graph with a second pipeline output, so a save visibly changes the edges.
GRAPH_1777_TWO_OUTPUTS = dict(
    GRAPH_1777,
    outputs=[{"key": "report", "name": "outputParam"}, {"key": "copy", "name": "copyParam"}],
    connections=GRAPH_1777["connections"] + [{"from": "check", "to": "copy"}],
)


class TestUpdate:
    @pytest.mark.parametrize("confirm", [False, None, "true", 1])
    def test_without_consent_is_refused_before_any_request(self, confirm):
        client = _client(details=DETAILS_1777)
        with pytest.raises(ToolError, match="confirm_update must be true") as refused:
            _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=confirm, **GRAPH_1777)
        assert "show the user the current and new connections and any settings that change" in str(refused.value).lower()
        client.call.assert_not_called()

    @pytest.mark.parametrize("confirm", ["true", "yes", "1", 1])
    def test_a_client_cannot_consent_with_a_string_or_number(self, confirm):
        client = _client(details=DETAILS_1777, created={"id": 1777})
        with patch.object(server, "get_client", return_value=client), pytest.raises(Exception):
            asyncio.run(server.mcp.call_tool("update_pipeline", dict(
                pipeline_id=1777, confirm_update=confirm, **GRAPH_1777)))
        assert _posts(client) == []

    def test_saves_the_rebuilt_graph_over_the_same_id_keeping_other_fields(self):
        client = _client(details=DETAILS_1777, created={"id": 1777})
        out = _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True, **GRAPH_1777_TWO_OUTPUTS)
        (post,) = _posts(client)
        body = post.kwargs["data"]
        assert body["id"] == 1777
        assert body["name"] == "GPU smoke check (bootcamp)" and body["summary"] == "s"
        assert body["permission"] == 3 and body["pipelineGroupId"] == 667
        assert len(body["edges"]) == 3 and body["edges"] == out["edges"]
        assert out["pipeline_id"] == 1777
        assert [c["to"] for c in out["connections"]] == ["check", "report", "copy"]
        assert out["previous_edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]

    def test_name_summary_and_description_change_only_when_given(self):
        client = _client(details=DETAILS_1777, created={"id": 1777})
        _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True,
             name="Renamed", description="d", **GRAPH_1777)
        body = _posts(client)[0].kwargs["data"]
        assert (body["name"], body["summary"], body["description"]) == ("Renamed", "s", "d")

    def test_the_saved_header_is_kept_when_none_is_given(self):
        client = _client(details=_details(script_pipe_header="params.genome = 'hg38'"), created={"id": 1777})
        _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True, **GRAPH_1777)
        body = _posts(client)[0].kwargs["data"]
        assert body["scriptPipeHeader"] == "params.genome = 'hg38'"

    @pytest.mark.parametrize("header", ["params.genome = 'mm10'", ""])
    def test_a_given_header_replaces_the_saved_one(self, header):
        client = _client(details=_details(script_pipe_header="params.genome = 'hg38'"), created={"id": 1777})
        _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True,
             script_pipe_header=header, **GRAPH_1777)
        body = _posts(client)[0].kwargs["data"]
        assert body["scriptPipeHeader"] == header

    @pytest.mark.parametrize("fields,details_extra,match", [
        ({"perms": 63}, {}, "not private"),
        ({"perms": 15}, {}, "not private"),
        ({"pin": "true"}, {}, "pinned"),
        ({}, {"updateAllowed": False}, "cannot edit"),
    ])
    def test_a_shared_or_locked_pipeline_is_refused(self, fields, details_extra, match):
        details = _details(**fields)
        details.update(details_extra)
        client = _client(details=details, created={"id": 1777})
        with pytest.raises(ToolError, match=match):
            _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True, **GRAPH_1777)
        assert _posts(client) == []

    @pytest.mark.parametrize("details", [{}, None, {"pipeline": {}}])
    def test_an_id_with_no_pipeline_is_refused(self, details):
        client = _client(details=details)
        with pytest.raises(ToolError, match="separate id spaces"):
            _run(server.update_pipeline, client, pipeline_id=3017, confirm_update=True, **GRAPH_1777)
        assert _posts(client) == []

    def test_a_refused_graph_writes_nothing(self):
        client = _client(details=DETAILS_1777)
        graph = dict(GRAPH_1545, connections=[{"from": "analysis", "to": "download"}])
        with pytest.raises(ToolError, match="refused"):
            _run(server.update_pipeline, client, pipeline_id=1777, confirm_update=True, **graph)
        assert _posts(client) == []


class OldBuilder(PipelineBuilder):
    """1.4.1 signatures, as a subclass so get_pipeline can still build one."""
    reserve_keys = None

    def add_process(self, process_id, x=None, y=None, name=None): ...
    def add_module(self, pipeline_id, x=None, y=None, name=None): ...
    def add_input(self, name, x=None, y=None): ...
    def add_output(self, name, publish=None, x=None, y=None): ...


_WRITE_TOOLS = [
    (server.create_pipeline_config, dict(name="n", pipeline_group_id=1)),
    (server.create_pipeline, dict(name="n", pipeline_group_id=1, confirm_create=True)),
    (server.update_pipeline, dict(pipeline_id=1777, confirm_update=True)),
]


@pytest.mark.parametrize("tool,extra", _WRITE_TOOLS)
def test_an_sdk_without_node_settings_is_refused_before_any_request(monkeypatch, tool, extra):
    import viafoundry.pipelines as sdk
    monkeypatch.setattr(sdk, "PipelineBuilder", OldBuilder)
    client = _client(details=DETAILS_1777, created={"id": 1})
    with pytest.raises(ToolError) as refused:
        _run(tool, client, **extra, **GRAPH_1777)
    assert "would drop node settings" in str(refused.value) and "1.5.0" in str(refused.value)
    client.call.assert_not_called()


@pytest.mark.parametrize("tool,extra", [
    (server.create_pipeline, dict(name="n", pipeline_group_id=1, confirm_create=False)),
    (server.update_pipeline, dict(pipeline_id=1777, confirm_update=False)),
])
def test_an_sdk_without_node_settings_is_refused_before_a_missing_confirmation(monkeypatch, tool, extra):
    import viafoundry.pipelines as sdk
    monkeypatch.setattr(sdk, "PipelineBuilder", OldBuilder)
    client = _client(details=DETAILS_1777, created={"id": 1})
    with pytest.raises(ToolError) as refused:
        _run(tool, client, **extra, **GRAPH_1777)
    assert "would drop node settings" in str(refused.value) and "must be true" not in str(refused.value)
    client.call.assert_not_called()


class NoReserve(PipelineBuilder):
    reserve_keys = None


class OneOldMethod(PipelineBuilder):
    """key and settings on three of the four add methods."""
    def add_output(self, name, publish=None, x=None, y=None): ...


@pytest.mark.parametrize("builder", [NoReserve, OneOldMethod])
def test_an_sdk_missing_reserve_keys_or_only_one_parameter_is_refused(monkeypatch, builder):
    import viafoundry.pipelines as sdk
    monkeypatch.setattr(sdk, "PipelineBuilder", builder)
    with pytest.raises(ToolError, match="would drop node settings"):
        server._require_settings_sdk()


def test_an_sdk_without_a_reserve_keys_attribute_is_refused(monkeypatch):
    import viafoundry.pipelines as sdk

    class Bare:
        def add_process(self, process_id, key=None, settings=None): ...
        add_module = add_input = add_output = add_process

    monkeypatch.setattr(sdk, "PipelineBuilder", Bare)
    with pytest.raises(ToolError, match="would drop node settings"):
        server._require_settings_sdk()


@pytest.mark.parametrize("tool,extra", _WRITE_TOOLS)
def test_an_sdk_whose_pipelines_module_cannot_be_imported_is_refused(monkeypatch, tool, extra):
    client = _client(details=DETAILS_1777)
    monkeypatch.setitem(sys.modules, "viafoundry.pipelines", None)   # makes the import raise ImportError
    with pytest.raises(ToolError) as refused:
        _run(tool, client, **extra, **GRAPH_1777)
    assert "would drop node settings" in str(refused.value) and "1.5.0" in str(refused.value)
    client.call.assert_not_called()


def test_the_installed_sdk_passes_the_check_and_get_pipeline_still_reads_on_an_old_one(monkeypatch):
    server._require_settings_sdk()                   # no exception with the pinned SDK
    import viafoundry.pipelines as sdk
    monkeypatch.setattr(sdk, "PipelineBuilder", OldBuilder)
    out = _run(server.get_pipeline, _client(details=DETAILS_1777), pipeline_id=1777)
    assert out["name"] == "GPU smoke check (bootcamp)"
    assert out["edges"] == ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]
    assert [c["from"] for c in out["connections"]] == ["g-2 inputParam", "g-1 gpu_smoke_check"]


# ---------------------------------------------------------------------------
# update_pipeline keeps node settings, node keys and edge text
# ---------------------------------------------------------------------------

STORED_NODES = parse_nodes(json.dumps(STORED_NODES_RAW))
_KINDS = ("processes", "modules", "inputs", "outputs")
_MISSING = object()


def _calls(client):
    """(method, endpoint) of every request the client has seen since its last reset."""
    return [(c.kwargs.get("method", c.args[0] if c.args else None),
             c.kwargs.get("endpoint", c.args[1] if len(c.args) > 1 else None)) for c in client.call.call_args_list]


def _foreign_reads(client, own=1900):
    """Reads a write tool must not make before a refusal: any process, or another pipeline's details."""
    return [(m, e) for m, e in _calls(client) if m == "GET" and (
        e.startswith("/api/v1/process/") or (e.endswith("/details") and e.split("/")[-2] != str(own)))]


def _new_graph(client=None, pipeline_id=1900):
    """(client, the graph get_pipeline returns), with the client's calls cleared afterwards."""
    client = client or _settings_client()
    graph = _run(server.get_pipeline, client, pipeline_id=pipeline_id)["graph"]
    client.call.reset_mock()
    return client, graph


def _save(client, graph, pipeline_id=1900):
    return _run(server.update_pipeline, client, pipeline_id=pipeline_id, confirm_update=True, **graph)


def _edited(graph, edit):
    """The graph after `edit`, which changes it in place or returns a replacement dict."""
    replacement = edit(graph)
    return replacement if isinstance(replacement, dict) else graph


def _roundtrip(edit=None, client=None, pipeline_id=1900):
    """get_pipeline, an optional edit of its graph (in place or returning a new one), update_pipeline.

    Returns (the graph that was sent, the body that was posted).
    """
    client, graph = _new_graph(client, pipeline_id)
    if edit is not None:
        graph = _edited(graph, edit)
    _save(client, graph, pipeline_id)
    (post,) = _posts(client)
    return graph, post.kwargs["data"]


def _refused(edit, client=None, pipeline_id=1900):
    """Run an edited graph through update_pipeline, expect a refusal that read no process or
    module and wrote nothing, and return its detail."""
    client, graph = _new_graph(client, pipeline_id)
    graph = _edited(graph, edit)
    with pytest.raises(ToolError) as refused:
        _save(client, graph, pipeline_id)
    assert _posts(client) == []
    assert _foreign_reads(client, pipeline_id) == []
    return json.loads(str(refused.value))["detail"]


def _drop_settings(graph):
    for kind in _KINDS:
        for entry in graph[kind]:
            entry.pop("settings", None)


def _entry(graph, kind, key):
    return next(e for e in graph[kind] if e["key"] == key)


def _relabel(graph, old, new):
    for kind in _KINDS:
        for entry in graph[kind]:
            if entry["key"] == old:
                entry["key"] = new
    for connection in graph["connections"]:
        for side in ("from", "to"):
            if connection[side] == old:
                connection[side] = new


def _remove(graph, kind, key):
    graph[kind] = [e for e in graph[kind] if e["key"] != key]
    graph["connections"] = [c for c in graph["connections"] if key not in (c["from"], c["to"])]


def _key_of(nodes, name):
    return next(k for k, n in nodes.items() if n["nodeName"] == name)


def _swap(edge):
    return "_".join(reversed(edge.split("_")))


def _details_1545(edges=EDGES_1545, raw=None):
    raw = raw or {n: [0, 0, PARAMS_1545[n], name, {}] for n, name in NAMES_1545.items()}
    return _pipeline_details(1545, "Xenium", raw, edges)


# Pipeline 1545 with a different setting on every node and a position that is different for each.
SETTINGS_1545 = {
    "g-0": {"pubWebApp": {"app": ["1"]}}, "g-5": {"pubWebApp": {"app": ["2"]}},
    "g-7": {"defVal": "a"}, "g-9": {"defVal": "b"},
    "g-3": {"pubWeb": "rdata", "pubDmeta": {"n": "1"}}, "g-4": {"pubWeb": "html", "pubDmeta": {"n": "2"}},
}
RAW_1545 = {n: [i * 10, i * 10 + 1, PARAMS_1545[n], name, SETTINGS_1545[n]]
            for i, (n, name) in enumerate(NAMES_1545.items())}
RAW_TWO_MODULES = {"g-3": [10, 11, "p1777", "first", {"pubWebApp": {"app": ["1"]}}],
                   "g-4": [20, 21, "p1777", "second", {"pubWebApp": {"app": ["2"]}}]}


def _input_ports(edges):
    """The input ports of pipeline 1545 as a module when it is saved with these edges."""
    client = _client(details=_details_1545(edges))
    return server._builder(client).module_ports(1545)["inputs"]


def _save_1545(edges, edit=None):
    """Save pipeline 1545 stored with `edges`, after an optional edit of its graph."""
    client = _client(details=_details_1545(edges), created={"id": 1545})
    return _roundtrip(edit, client=client, pipeline_id=1545)


def _with_second_process(first):
    """An edit that adds a second 2356 process fed by g-9 on input slot 1, listed first or last."""
    def edit(graph):
        graph["processes"].append({"key": "second", "process_id": 2356})
        new = {"from": "g-9", "to": "second", "input": 1}
        graph["connections"] = [new] + graph["connections"] if first else graph["connections"] + [new]
    return edit


def _edge_nodes():
    """Node kinds for calling _reuse_stored_edges directly: two inputs, three processes, one module."""
    return {"g-8": {"param": "inPro"}, "g-9": {"param": "inPro"}, "g-0": {"param": "2356"},
            "g-1": {"param": "2356"}, "g-2": {"param": "2356"}, "g-3": {"param": "p1545"}}


# Two connections from g-9 that can be reused, and a third that is rebuilt (target g-2, slot 1).
_REBUILT_A, _REBUILT_B = "o-inPro-1-547-9_i-2356-1-547-0", "o-inPro-1-547-9_i-2356-1-547-1"
_REBUILT_X = "o-inPro-1-547-9_i-2356-1-547-2"
_STORED_A, _STORED_B = "o-inPro-1-111-9_i-2356-1-547-0", "o-inPro-1-222-9_i-2356-1-547-1"


class TestUpdateSettings:
    # ----- round trip and kept settings -----

    def test_unchanged_round_trip_keeps_every_setting_and_key(self):
        graph, sent = _roundtrip()
        assert sent["nodes"] == STORED_NODES
        assert sent["edges"] == STORED_EDGES
        assert sent["nodes"]["g-5"]["nodeSettings"] == INPUT_SETTINGS
        assert sent["nodes"]["g-2"]["nodeSettings"] == PROBE
        assert sent["nodes"]["g-7"]["nodeSettings"] == PROBE
        assert sent["nodes"]["g-9"]["nodeSettings"] == OUTPUT_SETTINGS

    def test_the_graph_without_settings_keeps_stored_settings_when_key_and_kind_match(self):
        _, sent = _roundtrip(_drop_settings)
        assert {k: n["nodeSettings"] for k, n in sent["nodes"].items()} == {
            "g-5": INPUT_SETTINGS, "g-2": PROBE, "g-7": PROBE, "g-9": OUTPUT_SETTINGS}
        # The same with the process stored as an object whose param is a number.
        raw = {**STORED_NODES_RAW, "g-2": {"nodeName": "check", "xCoordinate": 20, "yCoordinate": 20,
                                           "param": 3017, "nodeSettings": PROBE}}
        assert STORED_NODES_RAW["g-2"][2] == "3017"
        _, sent = _roundtrip(_drop_settings, client=_settings_client(details=_stored(nodes=raw)))
        assert sent["nodes"]["g-2"]["nodeSettings"] == PROBE
        assert sent["nodes"]["g-5"]["nodeSettings"] == INPUT_SETTINGS

    def test_no_match_different_kind_and_free_label_start_empty(self):
        # (a) an input key that is not stored
        def new_key(graph):
            _drop_settings(graph)
            _relabel(graph, "g-5", "g-6")
        _, sent = _roundtrip(new_key)
        assert sent["nodes"]["g-6"]["nodeSettings"] == {} and "g-5" not in sent["nodes"]

        # (b) a stored input's key used for a process, without the connection it can no longer make
        def other_kind(graph):
            _drop_settings(graph)
            _remove(graph, "inputs", "g-5")
            graph["processes"].append({"key": "g-5", "process_id": 3017})
        _, sent = _roundtrip(other_kind)
        assert sent["nodes"]["g-5"]["param"] == "3017" and sent["nodes"]["g-5"]["nodeSettings"] == {}

        # (c) a free label
        def label(graph):
            _drop_settings(graph)
            _relabel(graph, "g-5", "fresh")
        _, sent = _roundtrip(label)
        assert "g-5" not in sent["nodes"]
        assert sent["nodes"][_key_of(sent["nodes"], "label")]["nodeSettings"] == {}

        # (d) the same key, another process
        def other_process(graph):
            _drop_settings(graph)
            _entry(graph, "processes", "g-2")["process_id"] = 2357
        _, sent = _roundtrip(other_process)
        assert sent["nodes"]["g-2"]["param"] == "2357" and sent["nodes"]["g-2"]["nodeSettings"] == {}
        assert sent["nodes"]["g-5"]["nodeSettings"] == INPUT_SETTINGS   # the unchanged input still keeps its own

    @pytest.mark.parametrize("value,expected", [
        ({}, {}),
        (None, {}),
        ({k: v for k, v in INPUT_SETTINGS.items() if k != "defVal"}, {k: v for k, v in INPUT_SETTINGS.items() if k != "defVal"}),
        ({**INPUT_SETTINGS, "defVal": "new"}, {**INPUT_SETTINGS, "defVal": "new"}),
        ({"showSett": ""}, {"showSett": ""}),
    ])
    def test_explicit_settings_replace_the_whole_object(self, value, expected):
        _, sent = _roundtrip(lambda g: _entry(g, "inputs", "g-5").update(settings=value))
        assert sent["nodes"]["g-5"]["nodeSettings"] == expected

    def test_renaming_removing_reordering_and_adding(self):
        _, sent = _roundtrip(lambda g: _entry(g, "inputs", "g-5").update(name="renamed"))
        assert sent["nodes"]["g-5"]["nodeName"] == "renamed" and sent["nodes"]["g-5"]["nodeSettings"] == INPUT_SETTINGS

        _, sent = _roundtrip(lambda g: _remove(g, "inputs", "g-5"))
        assert "g-5" not in sent["nodes"] and sent["edges"] == STORED_EDGES[1:]

        def reverse_nodes(graph):
            for kind in _KINDS:
                graph[kind].reverse()
        _, sent = _roundtrip(reverse_nodes)
        assert sent["nodes"] == STORED_NODES and sent["edges"] == STORED_EDGES

        _, sent = _roundtrip(lambda g: g["connections"].reverse())
        assert sent["nodes"] == STORED_NODES and sent["edges"] == STORED_EDGES[::-1]

        _, sent = _roundtrip(lambda g: g["inputs"].append({"key": "added"}))
        assert sent["nodes"]["g-10"]["nodeName"] == "added" and sent["nodes"]["g-10"]["nodeSettings"] == {}

    @pytest.mark.parametrize("kinds", [("processes",), ("inputs",), ("outputs",), _KINDS])
    def test_lists_with_two_nodes_each_can_be_reversed(self, kinds):
        details = _details_1545(raw=RAW_1545)
        stored = parse_nodes(json.dumps(RAW_1545))

        def reverse(graph):
            for kind in kinds:
                assert len(graph[kind]) == 2 or kind == "modules"
                graph[kind].reverse()
        _, sent = _roundtrip(reverse, client=_client(details=details, created={"id": 1545}), pipeline_id=1545)
        assert sent["nodes"] == stored
        assert sent["edges"] == EDGES_1545

    def test_a_list_of_two_modules_can_be_reversed(self):
        client = _settings_client(details=_stored(nodes=RAW_TWO_MODULES, edges=[]))
        graph = _run(server.get_pipeline, client, pipeline_id=1900)["graph"]
        assert [m["key"] for m in graph["modules"]] == ["g-3", "g-4"]
        graph["modules"].reverse()
        _save(client, graph)
        (post,) = _posts(client)
        assert post.kwargs["data"]["nodes"] == parse_nodes(json.dumps(RAW_TWO_MODULES))
        assert post.kwargs["data"]["edges"] == []

    # ----- keys -----

    @pytest.mark.parametrize("explicit_first", [None, True, False])
    def test_a_label_never_takes_a_stored_or_removed_number(self, explicit_first):
        def edit(graph):
            _remove(graph, "inputs", "g-5")
            added, explicit = {"key": "added"}, {"key": "g-11"}
            if explicit_first is None:
                graph["inputs"].append(added)
            else:
                graph["inputs"] += [explicit, added] if explicit_first else [added, explicit]
        _, sent = _roundtrip(edit)
        added_key = _key_of(sent["nodes"], "added")
        if explicit_first is None:
            assert added_key == "g-10" and "g-5" not in sent["nodes"]
        else:
            assert added_key == "g-12" and sent["nodes"]["g-11"]["nodeSettings"] == {}

    @pytest.mark.parametrize("label", ["g-05", "G-1", "g-5x", "g-5\n", "g-1234567890"])
    def test_a_non_canonical_key_is_a_label(self, label):
        def edit(graph):
            _drop_settings(graph)
            _relabel(graph, "g-5", label)
        _, sent = _roundtrip(edit)
        key = _key_of(sent["nodes"], "label")
        assert NODE_KEY.fullmatch(key) and int(key.split("-")[1]) > 9
        assert sent["nodes"][key]["nodeSettings"] == {} and label not in sent["nodes"] and "g-5" not in sent["nodes"]

    @pytest.mark.parametrize("bad,number", [("legacy", "legacy"), ("g-05", "05"), ("g-1234567890", "1234567890")])
    @pytest.mark.parametrize("connected", [True, False])
    @pytest.mark.parametrize("with_settings", [True, False])
    def test_a_saved_key_that_cannot_be_reused_is_refused(self, bad, number, connected, with_settings):
        raw = {k: v for k, v in STORED_NODES_RAW.items() if k != "g-5"}
        raw[bad] = STORED_NODES_RAW["g-5"]
        edges = [STORED_EDGES[0].replace("-5_", f"-{number}_"), STORED_EDGES[1]]
        client = _settings_client(details=_stored(nodes=raw, edges=edges))

        def edit(graph):
            assert _entry(graph, "inputs", bad)
            if not with_settings:
                _drop_settings(graph)
            if not connected:
                graph["connections"] = [c for c in graph["connections"] if c["from"] != f"g-{number}"]
        detail = _refused(edit, client=client)
        assert detail == (
            f"The saved node key {bad!r} cannot be reused: it is not g-N, where N is a whole number of up to nine "
            "digits without leading zeros. To save this node as a new one, give it a new label here and in its "
            "connections, and include any settings it should have. get_pipeline can name this node differently "
            "in connections, for example 'g-legacy' for 'legacy'.")

        # A new label with its own settings saves under a fresh number.
        client, graph = _new_graph(_settings_client(details=_stored(nodes=raw, edges=edges)))
        _relabel(graph, bad, "fresh")
        graph["connections"] = []
        _save(client, graph)
        (post,) = _posts(client)
        assert post.kwargs["data"]["nodes"]["g-10"]["nodeSettings"] == INPUT_SETTINGS
        assert bad not in post.kwargs["data"]["nodes"]

    @pytest.mark.parametrize("kind,param,extra", [
        ("processes", "3017", {"process_id": 3017}),
        ("modules", "p1777", {"pipeline_id": 1777}),
        ("outputs", "outPro", {}),
    ])
    def test_a_saved_key_that_cannot_be_reused_is_refused_for_every_kind(self, kind, param, extra):
        client = _settings_client(details=_stored(nodes={"legacy": [50, 50, param, "old", {}]}, edges=[]))
        graph = {name: [] for name in _KINDS}
        graph["connections"] = []
        if kind != "processes":
            graph["processes"] = [{"key": "check", "process_id": 3017}]
        graph[kind] = [{"key": "legacy", **extra}]
        with pytest.raises(ToolError) as refused:
            _run(server.update_pipeline, client, pipeline_id=1900, confirm_update=True, **graph)
        assert json.loads(str(refused.value))["detail"].startswith("The saved node key 'legacy' cannot be reused")
        assert _posts(client) == []
        assert _foreign_reads(client) == []

    def test_labelled_nodes_get_numbers_above_every_saved_number_on_every_update(self):
        graph = dict(
            processes=[{"key": "check", "process_id": 3017}],
            modules=[{"key": "inner", "pipeline_id": 1777}],
            inputs=[{"key": "label"}],
            outputs=[{"key": "report"}],
            connections=[{"from": "label", "to": "check"}, {"from": "check", "to": "report"}],
        )
        client = _settings_client()
        highest = max(int(key.split("-")[1]) for key in STORED_NODES)
        for _ in range(2):
            _save(client, copy.deepcopy(graph))
            (post,) = _posts(client)
            sent = post.kwargs["data"]
            numbers = sorted(int(key.split("-")[1]) for key in sent["nodes"])
            assert len(numbers) == 4 and numbers[0] > highest
            highest = numbers[-1]
            client = _settings_client(details=_stored(nodes=sent["nodes"], edges=sent["edges"]))

    def test_a_module_with_another_pipeline_id_does_not_keep_the_saved_settings(self):
        other = copy.deepcopy(MODULE_DETAILS)
        other["pipeline"] = {"main_pipeline_1778": dict(other["pipeline"]["main_pipeline_1777"], id=1778)}
        client = _settings_client(modules={1777: MODULE_DETAILS, 1778: other})

        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "modules", "g-7")["pipeline_id"] = 1778
        out, nodes = _saved(edit, client=client)
        assert nodes["g-7"]["param"] == "p1778" and nodes["g-7"]["nodeSettings"] == {}
        assert "g-7" not in [entry["key"] for entry in out["kept_settings"]]

    def test_a_saved_key_that_cannot_be_reused_does_not_block_when_left_out(self):
        raw = {**STORED_NODES_RAW, "legacy": [50, 50, "inPro", "old", {}]}

        def edit(graph):
            _remove(graph, "inputs", "legacy")
            graph["inputs"].append({"key": "added"})
        _, sent = _roundtrip(edit, client=_settings_client(details=_stored(nodes=raw)))
        assert "legacy" not in sent["nodes"] and sent["nodes"]["g-10"]["nodeName"] == "added"

    def test_labels_skip_the_number_the_run_page_reads(self):
        raw = {**STORED_NODES_RAW, "g-012": [60, 60, "inPro", "stray", {}]}

        def edit(graph):
            _remove(graph, "inputs", "g-012")
            graph["inputs"].append({"key": "added"})
        _, sent = _roundtrip(edit, client=_settings_client(details=_stored(nodes=raw)))
        assert sent["nodes"][_key_of(sent["nodes"], "added")] is sent["nodes"]["g-13"]

    @pytest.mark.parametrize("key,expected", [
        ("g-5", "g-5"), ("g-05", "g-5"), ("g-5x", "g-5"), ("g-5\n", "g-5"), ("x-7", "g-7"), ("g-0", "g-0"), ("g-00", "g-0"),
        ("legacy", None), ("g-legacy", None), ("g--5", None), ("g-1234567890", None), ("", None),
        ("g-" + "9" * 5000, None),
    ])
    def test_page_key(self, key, expected):
        assert server._page_key(key) == expected

    def test_a_chosen_number_is_used_even_if_another_node_had_it(self):
        raw = {"g-05": [10, 10, "inPro", "label", INPUT_SETTINGS], "g-2": STORED_NODES_RAW["g-2"],
               "g-9": STORED_NODES_RAW["g-9"]}
        edges = ["o-inPro-1-252-05_i-3017-0-252-2", STORED_EDGES[1]]

        def edit(graph):
            _drop_settings(graph)
            _remove(graph, "modules", "g-7")
            _relabel(graph, "g-05", "g-5")
        client = _settings_client(details=_stored(nodes=raw, edges=edges))
        _, sent = _roundtrip(edit, client=client)
        assert "g-05" not in sent["nodes"] and sent["nodes"]["g-5"]["nodeSettings"] == {}
        assert sent["edges"][0] == "o-inPro-1-252-5_i-3017-0-252-2"

    @pytest.mark.parametrize("kind,extra", [
        ("processes", {"process_id": 3017}), ("modules", {"pipeline_id": 1777}), ("inputs", {}), ("outputs", {})])
    @pytest.mark.parametrize("entry", ["text", {}, {"key": 5}, {"key": ["g-1"]}])
    def test_malformed_entries_still_get_the_existing_refusals(self, kind, extra, entry):
        if isinstance(entry, dict):
            entry = {**extra, **entry}
        graph = dict(processes=[{"key": "check", "process_id": 3017}], modules=[], inputs=[], outputs=[], connections=[])
        graph[kind] = [entry]
        client = _settings_client()
        with pytest.raises(ToolError) as refused:
            _run(server.update_pipeline, client, pipeline_id=1900, confirm_update=True, **graph)
        detail = json.loads(str(refused.value))["detail"]
        if kind in ("processes", "modules") and entry == "text":
            assert "positive whole number" in detail
        else:
            assert 'needs a "key" string' in detail
        assert _posts(client) == []

    # ----- settings refusals -----

    @pytest.mark.parametrize("edit_kind,key,settings,expected", [
        ("inputs", "g-5", {"bogus": 1}, "'g-5': setting 'bogus' is not a node setting."),
        ("outputs", "report", {"pubWebApp": {}}, "'report': pubWebApp needs an \"app\" list of non-empty strings."),
        ("inputs", "my g-5 copy", {"defVal": 5}, "'my g-5 copy': setting 'defVal' must be a string."),
        ("inputs", "g-5", [], "'g-5': settings must be an object."),
        ("inputs", "g-5", "", "'g-5': settings must be an object."),
        ("inputs", "g-5", 0, "'g-5': settings must be an object."),
        ("inputs", "g-5", False, "'g-5': settings must be an object."),
    ])
    def test_invalid_settings_are_refused_by_the_callers_key_before_any_read(self, edit_kind, key, settings, expected):
        def edit(graph):
            entry = graph[edit_kind][0]
            entry["key"], entry["settings"] = key, settings
        assert _refused(edit) == expected

    @pytest.mark.parametrize("tool,extra", [
        (server.create_pipeline_config, dict(name="n", pipeline_group_id=1)),
        (server.create_pipeline, dict(name="n", pipeline_group_id=1, confirm_create=True)),
    ])
    def test_create_and_preview_refuse_invalid_settings_without_a_call(self, tool, extra):
        client = _client(created={"id": 9})
        graph = dict(GRAPH_1777, inputs=[{"key": "g-5", "name": "inputParam", "settings": []}], connections=[])
        with pytest.raises(ToolError) as refused:
            _run(tool, client, **extra, **graph)
        assert json.loads(str(refused.value))["detail"] == "'g-5': settings must be an object."
        client.call.assert_not_called()

    def test_stored_settings_the_schema_refuses_are_not_saved_silently(self):
        raw = {**STORED_NODES_RAW, "g-5": [10, 10, "inPro", "label", {"unknown": "x"}]}
        client = _settings_client(details=_stored(nodes=raw))
        detail = _refused(_drop_settings, client=client)
        assert detail == ("'g-5': setting 'unknown' is not a node setting. These are the node's saved settings. "
                          "Send corrected settings for it, or {} to clear them.")
        _, sent = _roundtrip(lambda g: _entry(g, "inputs", "g-5").update(settings={}),
                             client=_settings_client(details=_stored(nodes=raw)))
        assert sent["nodes"]["g-5"]["nodeSettings"] == {}

    # ----- publish -----

    def test_publish_and_settings_pub_web(self):
        _, sent = _roundtrip()   # both are "html" on g-9
        assert sent["nodes"]["g-9"]["nodeSettings"] == OUTPUT_SETTINGS
        assert _refused(lambda g: _entry(g, "outputs", "g-9").update(publish="rdata")) == \
            "'g-9': publish and settings pubWeb differ ('rdata' and 'html')."

        def new_outputs(graph):
            graph["outputs"] += [{"key": "n1", "name": "n1", "publish": "rdata"},
                                 {"key": "n2", "name": "n2", "settings": {"pubWeb": "html", "pubDmeta": {"a": "b"}}}]
        _, sent = _roundtrip(new_outputs)
        assert sent["nodes"][_key_of(sent["nodes"], "n1")]["nodeSettings"] == {"pubWeb": "rdata"}
        assert sent["nodes"][_key_of(sent["nodes"], "n2")]["nodeSettings"] == {"pubWeb": "html", "pubDmeta": {"a": "b"}}

    @pytest.mark.parametrize("publish", [_MISSING, None, "", 0, False])
    def test_a_missing_or_falsy_publish_keeps_the_stored_pub_web(self, publish):
        def edit(graph):
            output = graph["outputs"][0]
            output.pop("settings")
            if publish is _MISSING:
                output.pop("publish")
            else:
                output["publish"] = publish
        _, sent = _roundtrip(edit)
        assert sent["nodes"]["g-9"]["nodeSettings"] == OUTPUT_SETTINGS

    @pytest.mark.parametrize("publish", [_MISSING, "", None])
    def test_changing_only_publish_to_nothing_does_not_clear_the_report_type(self, publish):
        def edit(graph):
            output = _entry(graph, "outputs", "g-9")
            assert output["settings"] == {"pubWeb": "html"} and output["publish"] == "html"
            if publish is _MISSING:
                output.pop("publish")
            else:
                output["publish"] = publish
        out, nodes = _saved(edit, client=_stored_with("g-9", {"pubWeb": "html"}))
        assert nodes["g-9"]["nodeSettings"] == {"pubWeb": "html"}
        assert out["kept_settings"] == []

    @pytest.mark.parametrize("keep_key", [False, True])
    def test_publish_on_an_input_is_not_a_setting(self, keep_key):
        def edit(graph):
            _drop_settings(graph)
            if keep_key:
                _entry(graph, "inputs", "g-5")["publish"] = "html"
            else:
                graph["inputs"].append({"key": "added", "publish": "html"})
        _, nodes = _saved(edit)
        assert nodes["g-5" if keep_key else _key_of(nodes, "added")]["nodeSettings"] == (
            INPUT_SETTINGS if keep_key else {})

    def test_publish_that_differs_from_an_empty_pub_web_is_refused(self):
        def edit(graph):
            _entry(graph, "outputs", "g-9").update(publish="html", settings={"pubWeb": ""})
        assert _refused(edit) == "'g-9': publish and settings pubWeb differ ('html' and '')."

    def test_a_saved_node_with_null_settings_saves_empty_settings(self):
        raw = {key: {"nodeName": node[3], "xCoordinate": node[0], "yCoordinate": node[1], "param": node[2],
                     "nodeSettings": copy.deepcopy(node[4])} for key, node in STORED_NODES_RAW.items()}
        raw["g-5"]["nodeSettings"] = None
        out, nodes = _saved(_drop_settings, client=_settings_client(details=_stored(nodes=raw)))
        assert nodes["g-5"]["nodeSettings"] == {}
        assert "g-5" not in [entry["key"] for entry in out["kept_settings"]]

    def test_publish_with_the_settings_left_out_or_cleared(self):
        def change(graph):
            output = graph["outputs"][0]
            output.pop("settings")
            output["publish"] = "rdata"
        _, sent = _roundtrip(change)
        assert sent["nodes"]["g-9"]["nodeSettings"] == {**OUTPUT_SETTINGS, "pubWeb": "rdata"}

        _, sent = _roundtrip(lambda g: g["outputs"][0].update(settings={}, publish="html"))
        assert sent["nodes"]["g-9"]["nodeSettings"] == {"pubWeb": "html"}

        _, sent = _roundtrip(lambda g: g["outputs"][0]["settings"].pop("pubWeb"))
        assert sent["nodes"]["g-9"]["nodeSettings"] == OUTPUT_SETTINGS

        def both_removed(graph):
            graph["outputs"][0]["settings"].pop("pubWeb")
            graph["outputs"][0].pop("publish")
        _, sent = _roundtrip(both_removed)
        assert sent["nodes"]["g-9"]["nodeSettings"] == {k: v for k, v in OUTPUT_SETTINGS.items() if k != "pubWeb"}

    @pytest.mark.parametrize("bad", [True, 5, ["html"]])
    @pytest.mark.parametrize("where", ["new", "kept", "cleared"])
    def test_a_truthy_publish_that_is_not_a_string_is_refused_before_any_read(self, bad, where):
        def edit(graph):
            if where == "new":
                graph["outputs"].append({"key": "fresh", "publish": bad})
                return
            output = graph["outputs"][0]
            if where == "kept":
                output.pop("settings")
            else:
                output["settings"] = {}
            output["publish"] = bad
        label = "fresh" if where == "new" else "g-9"
        assert _refused(edit) == f"'{label}': setting 'pubWeb' must be a string."

    @pytest.mark.parametrize("stored", [{**OUTPUT_SETTINGS, "pubWeb": ""}, {k: v for k, v in OUTPUT_SETTINGS.items() if k != "pubWeb"}])
    def test_an_empty_or_missing_stored_pub_web_is_replaced_by_publish(self, stored):
        raw = {**STORED_NODES_RAW, "g-9": [40, 40, "outPro", "report", stored]}

        def edit(graph):
            graph["outputs"][0].pop("settings")
            graph["outputs"][0]["publish"] = "html"
        _, sent = _roundtrip(edit, client=_settings_client(details=_stored(nodes=raw)))
        assert sent["nodes"]["g-9"]["nodeSettings"] == {**stored, "pubWeb": "html"}

    def test_a_null_stored_pub_web_is_refused_as_saved_settings(self):
        raw = {**STORED_NODES_RAW, "g-9": [40, 40, "outPro", "report", {**OUTPUT_SETTINGS, "pubWeb": None}]}

        def edit(graph):
            graph["outputs"][0].pop("settings")
            graph["outputs"][0]["publish"] = "html"
        assert _refused(edit, client=_settings_client(details=_stored(nodes=raw))) == (
            "'g-9': setting 'pubWeb' must be a string. These are the node's saved settings. "
            "Send corrected settings for it, or {} to clear them.")

    # ----- edges -----

    def test_1545_round_trips_its_edges_exactly(self):
        client, graph = _new_graph(_client(details=DETAILS_1545, created={"id": 1545}), 1545)
        out = _save(client, graph, 1545)
        (post,) = _posts(client)
        assert post.kwargs["data"]["edges"] == EDGES_1545
        assert out["edges"] == EDGES_1545

    def test_swapped_ends_and_another_input_slot_are_saved_as_stored(self):
        edges = ["i-3017-0-252-2_o-inPro-0-252-5", "o-3017-0-201-2_i-outPro-1-201-9"]
        _, sent = _roundtrip(client=_settings_client(details=_stored(edges=edges)))
        assert sent["edges"] == edges
        assert sent["nodes"] == STORED_NODES

        swapped = [_swap(EDGES_1545[0])] + EDGES_1545[1:]
        _, sent = _roundtrip(client=_client(details=_details_1545(swapped), created={"id": 1545}), pipeline_id=1545)
        assert sent["edges"] == swapped

    def test_one_input_with_two_stored_ends_keeps_both_module_ports(self):
        edges = list(EDGES_1545)
        edges[3] = "o-inPro-1-547-9_i-2356-2-638-0"
        _, sent = _roundtrip(client=_client(details=_details_1545(edges), created={"id": 1545}), pipeline_id=1545)
        assert sent["edges"] == edges
        assert len(_input_ports(edges)) == 3
        assert len(_input_ports(sent["edges"])) == 3
        assert [p["name"] for p in _input_ports(sent["edges"])] == ["samplesheet", "metadatasheet", "metadatasheet"]

    def test_a_port_that_has_changed_is_rebuilt(self):
        edges = ["o-inPro-1-999-5_i-3017-0-999-2", STORED_EDGES[1]]
        _, sent = _roundtrip(client=_settings_client(details=_stored(edges=edges)))
        assert sent["edges"] == ["o-inPro-1-252-5_i-3017-0-252-2", STORED_EDGES[1]]

    @pytest.mark.parametrize("new_first", [True, False])
    def test_a_new_connection_takes_its_inputs_saved_end(self, new_first):
        def edit(graph):
            graph["processes"].append({"key": "second", "process_id": 2356})
            new = {"from": "g-9", "to": "second", "input": 1}
            graph["connections"] = [new] + graph["connections"] if new_first else graph["connections"] + [new]
        client = _client(details=DETAILS_1545, created={"id": 1545})
        _, sent = _roundtrip(edit, client=client, pipeline_id=1545)
        added = [e for e in sent["edges"] if e not in EDGES_1545]
        assert len(added) == 1 and added[0].startswith("o-inPro-1-638-9_")
        assert [e for e in sent["edges"] if e in EDGES_1545] == EDGES_1545
        assert sent["edges"][0 if new_first else -1] == added[0]

    def test_a_node_that_now_has_another_kind_is_rebuilt_not_reused(self):
        rebuilt, swapped = "o-inPro-1-252-2_pi-3017-0-252-1", "pi-3017-0-252-1_o-inPro-1-252-2"
        stored = {"g-1": {"param": "p1777"}, "g-2": {"param": "inPro"}}
        same = {"g-1": {"param": "p1777"}, "g-2": {"param": "inPro"}}
        changed = {"g-1": {"param": "p1778"}, "g-2": {"param": "inPro"}}
        assert server._reuse_stored_edges(same, [rebuilt], stored, [swapped]) == [swapped]
        assert server._reuse_stored_edges(changed, [rebuilt], stored, [swapped]) == [rebuilt]

    def test_a_connection_stored_twice_is_saved_once_with_the_first_stored_string(self):
        edges = [_swap(STORED_EDGES[0]), STORED_EDGES[0], STORED_EDGES[1]]
        _, sent = _roundtrip(client=_settings_client(details=_stored(edges=edges)))
        assert sent["edges"] == [_swap(STORED_EDGES[0]), STORED_EDGES[1]]

    def test_malformed_stored_edges_are_skipped(self):
        nodes = {"g-5": {"param": "inPro"}, "g-2": {"param": "3017"}, "g-9": {"param": "outPro"}}
        stored = ["bad", "x_y", 5, "-2357-0-131-5_-2356-0-637-0", _swap(STORED_EDGES[0])]
        assert server._reuse_stored_edges(nodes, STORED_EDGES, nodes, stored) == [_swap(STORED_EDGES[0]), STORED_EDGES[1]]

    def test_a_connection_moved_to_another_slot_with_the_same_parameter_id_is_rebuilt(self):
        processes = copy.deepcopy(PROCESSES)
        processes[3017]["inputs"].append(_param(252, "text", "text", "val", "other"))
        raw = {"g-1": [354.6, 389, "3017", "check", {}], "g-2": [82.3, 453.7, "inPro", "label", {}],
               "g-3": [768.0, 453.7, "outPro", "report", {}]}
        stored = ["o-inPro-1-252-2_i-3017-0-252-1", "i-outPro-1-201-3_o-3017-0-201-1"]
        client = _settings_client(processes=processes, details=_stored(nodes=raw, edges=stored))

        def edit(graph):
            assert graph["connections"][0] == {"from": "g-2", "to": "g-1", "input": 0}
            graph["connections"][0]["input"] = 1
        _, sent = _roundtrip(edit, client=client)
        assert sent["edges"] == ["o-inPro-1-252-2_i-3017-1-252-1", stored[1]]

    def test_a_new_connection_takes_the_first_reused_end_of_its_input(self):
        edges = list(EDGES_1545)
        edges[2] = "o-inPro-1-111-9_i-2356-1-547-0"
        edges[3] = "o-inPro-1-222-9_i-2356-2-638-0"

        def edit(graph):
            graph["processes"].append({"key": "second", "process_id": 2356})
            graph["connections"].append({"from": "g-9", "to": "second", "input": 1})
        client = _client(details=_details_1545(edges), created={"id": 1545})
        _, sent = _roundtrip(edit, client=client, pipeline_id=1545)
        assert sent["edges"][:-1] == edges
        assert sent["edges"][-1].startswith("o-inPro-1-111-9_i-")

    def test_a_rebuilt_connection_keeps_its_own_saved_input_end(self):
        edges = list(EDGES_1545)
        edges[3] = "o-inPro-1-777-9_i-2356-2-999-0"
        _, sent = _save_1545(edges)
        assert sent["edges"] == edges[:3] + ["o-inPro-1-777-9_i-2356-2-638-0"] + edges[4:]
        assert len(_input_ports(edges)) == 3
        assert len(_input_ports(sent["edges"])) == 3

    @pytest.mark.parametrize("new_first", [True, False])
    def test_a_new_connection_takes_the_first_reused_end_and_the_own_end_stays(self, new_first):
        edges = list(EDGES_1545)
        edges[3] = "o-inPro-1-777-9_i-2356-2-999-0"
        _, sent = _save_1545(edges, _with_second_process(new_first))
        added = "o-inPro-1-638-9_i-2356-1-547-10"
        kept = edges[:3] + ["o-inPro-1-777-9_i-2356-2-638-0"] + edges[4:]
        assert sent["edges"] == ([added] + kept if new_first else kept + [added])
        assert len(_input_ports(sent["edges"])) == 3

    def test_a_new_connection_takes_a_reused_end_even_when_an_own_end_comes_first(self):
        nodes = _edge_nodes()
        stored = ["o-inPro-1-777-9_i-2356-1-999-0", _STORED_B]
        rebuilt = ["o-inPro-1-547-9_i-2356-1-547-0", _REBUILT_B, _REBUILT_X]
        assert server._reuse_stored_edges(nodes, rebuilt, nodes, stored) == [
            "o-inPro-1-777-9_i-2356-1-547-0", _STORED_B, "o-inPro-1-222-9_i-2356-1-547-2"]

    @pytest.mark.parametrize("new_first", [True, False])
    def test_with_no_reused_edge_both_saved_ends_stay_and_a_new_connection_takes_the_first(self, new_first):
        edges = list(EDGES_1545)
        edges[2] = "o-inPro-1-111-9_i-2356-1-998-0"
        edges[3] = "o-inPro-1-222-9_i-2356-2-999-0"
        _, sent = _save_1545(edges)
        kept = edges[:2] + ["o-inPro-1-111-9_i-2356-1-547-0", "o-inPro-1-222-9_i-2356-2-638-0"] + edges[4:]
        assert sent["edges"] == kept
        assert len(_input_ports(edges)) == 3
        assert len(_input_ports(sent["edges"])) == 3
        _, sent = _save_1545(edges, _with_second_process(new_first))
        added = "o-inPro-1-111-9_i-2356-1-547-10"
        assert sent["edges"] == ([added] + kept if new_first else kept + [added])
        assert len(_input_ports(sent["edges"])) == 3

    def test_one_saved_end_leaves_the_rebuilt_text_alone(self):
        nodes = _edge_nodes()
        shared = ["o-inPro-1-777-9_i-2356-1-998-0", "o-inPro-1-777-9_i-2356-2-999-0"]
        rebuilt = ["o-inPro-1-547-9_i-2356-1-547-0", "o-inPro-1-547-9_i-2356-2-638-0"]
        assert server._reuse_stored_edges(nodes, rebuilt, nodes, shared) == rebuilt

    def test_a_connection_that_is_gone_does_not_count_for_its_inputs_saved_ends(self):
        nodes = _edge_nodes()
        stored = ["o-inPro-1-111-9_i-2356-1-998-0", "o-inPro-1-222-9_i-2356-2-638-0"]
        rebuilt = ["o-inPro-1-547-9_i-2356-1-547-0"]
        assert server._reuse_stored_edges(nodes, rebuilt, nodes, stored) == rebuilt

    def test_a_swapped_stored_edge_with_an_old_parameter_id_keeps_its_own_end_in_the_rebuilt_order(self):
        edges = list(EDGES_1545)
        edges[2] = "o-inPro-1-111-9_i-2356-1-547-0"
        edges[3] = _swap("o-inPro-1-777-9_i-2356-2-999-0")
        _, sent = _save_1545(edges)
        assert sent["edges"] == edges[:3] + ["o-inPro-1-777-9_i-2356-2-638-0"] + edges[4:]
        assert len(_input_ports(sent["edges"])) == 3

    def test_a_module_end_keeps_its_own_saved_end_when_only_the_inner_process_changed(self):
        stored_nodes = {"g-1": {"param": "inPro"}, "g-2": {"param": "p1545"}}
        rebuilt = ["o-inPro-1-639-1_pi-2357-0-639-2", "o-inPro-1-639-1_pi-2356-1-638-2"]
        stored = ["o-inPro-1-111-1_pi-2999-0-998-2", "o-inPro-1-222-1_pi-2356-1-638-2"]
        assert server._reuse_stored_edges(stored_nodes, rebuilt, stored_nodes, stored) == [
            "o-inPro-1-111-1_pi-2357-0-639-2", stored[1]]
        # Another pipeline in the module node makes both connections new.
        changed = {"g-1": {"param": "inPro"}, "g-2": {"param": "p1546"}}
        assert server._reuse_stored_edges(changed, rebuilt, stored_nodes, stored) == rebuilt

    @pytest.mark.parametrize("candidate,saved_param", [
        ("o-inPro-1-333-9_i-2356-2-547-2", None),     # another slot, same parameter id
        ("o-inPro-1-333-8_i-2356-1-547-2", None),     # the same target and slot, from another input
        ("o-inPro-1-333-9_i-2356-1-999-2", "2358"),   # the target node was saved as another kind
        ("o-inPro-1-333-9_i-2357-1-999-2", None),     # a process end that names another process
        ("o-inPro-1-333-9_pi-2356-1-999-2", None),    # a module end where the node is a process
    ])
    def test_a_stored_edge_that_is_not_its_own_never_gives_its_end(self, candidate, saved_param):
        nodes, stored_nodes = _edge_nodes(), _edge_nodes()
        if saved_param:
            stored_nodes["g-2"]["param"] = saved_param
        stored = [_STORED_A, _STORED_B, candidate]
        assert server._reuse_stored_edges(nodes, [_REBUILT_A, _REBUILT_B, _REBUILT_X], stored_nodes, stored) == [
            _STORED_A, _STORED_B, "o-inPro-1-111-9_i-2356-1-547-2"]

    @pytest.mark.parametrize("candidate", [
        "o-inPro-1-333-9_po-2356-1-999-3",   # an output end where the node is a module
        "o-inPro-1-333-9_i-2356-1-999-3",    # a process end where the node is a module
    ])
    def test_a_stored_end_of_another_kind_on_a_module_never_gives_its_end(self, candidate):
        nodes = _edge_nodes()
        stored = [_STORED_A, _STORED_B, candidate]
        rebuilt = [_REBUILT_A, _REBUILT_B, "o-inPro-1-547-9_pi-2356-1-638-3"]
        assert server._reuse_stored_edges(nodes, rebuilt, nodes, stored) == [
            _STORED_A, _STORED_B, "o-inPro-1-111-9_pi-2356-1-638-3"]

    def test_an_input_saved_as_another_kind_reuses_nothing_and_keeps_the_rebuilt_text(self):
        nodes, stored_nodes = _edge_nodes(), _edge_nodes()
        stored_nodes["g-9"]["param"] = "2356"
        stored = [_STORED_A, _STORED_B, "o-inPro-1-333-9_i-2356-1-999-2"]
        rebuilt = [_REBUILT_A, _REBUILT_B, _REBUILT_X]
        assert server._reuse_stored_edges(nodes, rebuilt, stored_nodes, stored) == rebuilt

    def test_unparseable_stored_edges_and_an_edge_with_an_input_at_both_ends_do_not_give_an_end(self):
        nodes = _edge_nodes()
        rebuilt_module = "o-inPro-1-547-9_pi-2356-1-638-3"
        stored = ["bad", "x_y", 5, None, "a_b_c", "o-inPro-1-777-9_pi-inPro-1-1-3",
                  _STORED_A, _STORED_B]
        assert server._reuse_stored_edges(nodes, [_REBUILT_A, _REBUILT_B, rebuilt_module], nodes, stored) == [
            _STORED_A, _STORED_B, "o-inPro-1-111-9_pi-2356-1-638-3"]

    def test_with_two_matching_stored_edges_the_first_gives_the_end(self):
        nodes = _edge_nodes()
        stored = ["o-inPro-1-111-9_i-2356-1-998-0", "o-inPro-1-222-9_i-2356-1-997-0",
                  "o-inPro-1-333-9_i-2356-1-996-1"]
        assert server._reuse_stored_edges(nodes, [_REBUILT_A, _REBUILT_B], nodes, stored) == [
            "o-inPro-1-111-9_i-2356-1-547-0", "o-inPro-1-333-9_i-2356-1-547-1"]

    def test_a_later_stored_edge_that_can_be_reused_wins_over_an_earlier_own_match(self):
        nodes = _edge_nodes()
        stored = ["o-inPro-1-111-9_i-2356-1-998-0", _STORED_A.replace("111", "222"),
                  "o-inPro-1-333-9_i-2356-1-996-1"]
        assert server._reuse_stored_edges(nodes, [_REBUILT_A, _REBUILT_B], nodes, stored) == [
            "o-inPro-1-222-9_i-2356-1-547-0", "o-inPro-1-333-9_i-2356-1-547-1"]

    def test_a_process_saved_with_a_numeric_param_keeps_the_text_of_a_swapped_edge(self):
        raw = {key: {"nodeName": node[3], "xCoordinate": node[0], "yCoordinate": node[1], "param": node[2],
                     "nodeSettings": copy.deepcopy(node[4])} for key, node in STORED_NODES_RAW.items()}
        raw["g-2"]["param"] = 3017
        edges = [_swap(STORED_EDGES[0]), STORED_EDGES[1]]
        _, sent = _roundtrip(client=_settings_client(details=_stored(nodes=raw, edges=edges)))
        assert sent["edges"] == edges

    def test_a_type_mismatch_is_refused_even_when_it_is_already_stored(self):
        edges = EDGES_1545 + ["o-2356-0-385-0_i-2357-0-639-5"]
        client = _client(details=_details_1545(edges), created={"id": 1545})
        client, graph = _new_graph(client, 1545)
        with pytest.raises(ToolError) as refused:
            _save(client, graph, 1545)
        assert "wants" in json.loads(str(refused.value))["detail"]
        assert _posts(client) == []

    def test_module_edges_keep_their_stored_ends(self):
        swapped = ["pi-3017-0-252-1_o-inPro-1-252-2", "po-3017-0-201-1_i-outPro-1-201-3"]
        details = _with_edges(DETAILS_1800, 1800, swapped)
        client = _client(details=details, modules={1777: DETAILS_1777}, created={"id": 1800})
        _, sent = _roundtrip(client=client, pipeline_id=1800)
        assert sent["edges"] == swapped

    def test_a_module_end_with_an_old_parameter_id_is_rebuilt(self):
        edges = ["o-inPro-1-999-2_pi-3017-0-999-1", "i-outPro-1-201-3_po-3017-0-201-1"]
        client = _client(details=_with_edges(DETAILS_1800, 1800, edges), modules={1777: DETAILS_1777}, created={"id": 1800})
        _, sent = _roundtrip(client=client, pipeline_id=1800)
        assert sent["edges"] == ["o-inPro-1-252-2_pi-3017-0-252-1", "i-outPro-1-201-3_po-3017-0-201-1"]

    # ----- create and preview -----

    def test_create_and_preview_honor_explicit_keys_and_settings(self):
        graph = dict(
            processes=[{"key": "g-3", "process_id": 3017, "settings": PROBE}],
            inputs=[{"key": "label", "name": "inputParam"}],
            outputs=[{"key": "report", "name": "outputParam", "settings": {"pubWeb": "html"}}],
            connections=[{"from": "label", "to": "g-3"}, {"from": "g-3", "to": "report"}],
        )
        client = _client(created={"id": 9})
        out = _run(server.create_pipeline_config, client, name="x", pipeline_group_id=1, **graph)
        assert out["nodes"]["g-3"]["nodeSettings"] == PROBE
        assert out["nodes"]["g-4"]["nodeName"] == "inputParam" and out["nodes"]["g-4"]["nodeSettings"] == {}
        assert out["nodes"]["g-5"]["nodeSettings"] == {"pubWeb": "html"}
        _run(server.create_pipeline, client, name="x", pipeline_group_id=1, confirm_create=True, **graph)
        (post,) = _posts(client)
        assert post.kwargs["data"]["nodes"]["g-3"]["nodeSettings"] == PROBE
        assert sorted(post.kwargs["data"]["nodes"]) == ["g-3", "g-4", "g-5"]
        assert not [e for m, e in _calls(client) if e.endswith("/details")]

    # ----- kept and copies -----

    def _stored_graph(self):
        graph = server._graph_arguments(copy.deepcopy(STORED_NODES), STORED_EDGES)
        _drop_settings(graph)
        return graph

    def _build(self, graph, kept):
        return server._build_pipeline(
            _settings_client(), graph["processes"], graph["connections"], graph["inputs"], graph["outputs"],
            graph["modules"], pipeline_id=1900, stored_nodes=copy.deepcopy(STORED_NODES),
            stored_edges=list(STORED_EDGES), kept=kept)

    def test_kept_lists_nodes_that_kept_a_setting_in_build_order(self):
        kept = []
        builder, labels = self._build(self._stored_graph(), kept)
        assert kept == [
            {"key": "g-2", "name": "check", "kind": "process", "settings": ["pubWebApp"]},
            {"key": "g-7", "name": "Inner module", "kind": "module", "settings": ["pubWebApp"]},
            {"key": "g-5", "name": "label", "kind": "input", "settings": sorted(INPUT_SETTINGS)},
            {"key": "g-9", "name": "report", "kind": "output", "settings": sorted(OUTPUT_SETTINGS)},
        ]
        assert builder.nodes == STORED_NODES and labels == {k: k for k in STORED_NODES}

    def test_kept_leaves_out_pub_web_when_publish_changes_it(self):
        graph = self._stored_graph()
        graph["outputs"][0]["publish"] = "rdata"
        kept = []
        builder, _ = self._build(graph, kept)
        assert kept[-1] == {"key": "g-9", "name": "report", "kind": "output",
                            "settings": sorted(n for n in OUTPUT_SETTINGS if n != "pubWeb")}
        assert builder.nodes["g-9"]["nodeSettings"]["pubWeb"] == "rdata"

    def test_kept_leaves_out_explicit_cleared_and_unmatched_nodes(self):
        graph = self._stored_graph()
        graph["processes"][0]["settings"] = {}
        graph["inputs"][0]["settings"] = dict(INPUT_SETTINGS)
        graph["outputs"] = [{"key": "fresh"}]
        graph["connections"] = []
        kept = []
        self._build(graph, kept)
        assert kept == [{"key": "g-7", "name": "Inner module", "kind": "module", "settings": ["pubWebApp"]}]

    def test_without_kept_nothing_is_recorded(self):
        builder, _ = self._build(self._stored_graph(), None)
        assert builder.nodes == STORED_NODES

    def test_resolve_settings_does_not_change_what_it_is_given(self):
        stored = copy.deepcopy(STORED_NODES)
        before_stored = copy.deepcopy(stored)

        spec = {"key": "g-9", "publish": "html", "settings": copy.deepcopy({k: v for k, v in OUTPUT_SETTINGS.items() if k != "pubWeb"})}
        before_spec = copy.deepcopy(spec)
        result, kept = server._resolve_settings(spec, "output", "outPro", stored)
        assert result["pubWeb"] == "html" and kept == []
        result["pubWebApp"]["app"].append("9")
        result["pubDmeta"]["feature"] = "changed"
        assert spec == before_spec and stored == before_stored

        spec = {"key": "g-9", "publish": "rdata"}
        result, kept = server._resolve_settings(spec, "output", "outPro", stored)
        assert result["pubWeb"] == "rdata"
        assert kept == sorted(n for n in OUTPUT_SETTINGS if n != "pubWeb")
        result["pubWebApp"]["app"].append("9")
        result["pubDmeta"]["feature"] = "changed"
        assert spec == {"key": "g-9", "publish": "rdata"} and stored == before_stored
        assert stored["g-9"]["nodeSettings"] == OUTPUT_SETTINGS


def _with_edges(details, pipeline_id, edges):
    """Details of a pipeline with its saved edges replaced."""
    changed = json.loads(json.dumps(details))
    changed["pipeline"][f"main_pipeline_{pipeline_id}"]["edges"] = json.dumps({"edges": edges})
    return changed


# ---------------------------------------------------------------------------
# update_pipeline lists the nodes whose saved settings were kept
# ---------------------------------------------------------------------------

KEPT_ALL = [
    {"key": "g-2", "name": "check", "kind": "process", "settings": ["pubWebApp"]},
    {"key": "g-5", "name": "label", "kind": "input",
     "settings": ["defVal", "dropDown", "inDescOpt", "inLabelOpt", "showSett"]},
    {"key": "g-7", "name": "Inner module", "kind": "module", "settings": ["pubWebApp"]},
    {"key": "g-9", "name": "report", "kind": "output", "settings": ["pubDmeta", "pubWeb", "pubWebApp"]},
]
SETTING_NAMES = ["defVal", "dropDown", "showSett", "inDescOpt", "inLabelOpt", "pubWeb", "pubDmeta", "pubWebApp"]
PIPELINE_TOOLS = ["create_pipeline_config", "create_pipeline", "update_pipeline"]
CLEAR_PUB_WEB = "remove `publish`, remove `pubWeb` from `settings`, and still send `settings`, as `{}` if nothing is left"


def _saved(edit=None, client=None):
    """get_pipeline, an optional edit of its graph, update_pipeline.

    Returns (the response, the nodes that were posted).
    """
    client, graph = _new_graph(client)
    if edit is not None:
        graph = _edited(graph, edit)
    out = _save(client, graph)
    (post,) = _posts(client)
    return out, post.kwargs["data"]["nodes"]


def _by_key(out):
    return sorted(out["kept_settings"], key=lambda entry: entry["key"])


def _words(tool):
    return " ".join(_tools()[tool].description.split())


def _stored_with(node, settings):
    """A client whose saved node `node` carries these settings in place of the usual ones."""
    raw = copy.deepcopy(STORED_NODES_RAW)
    raw[node][4] = settings
    return _settings_client(details=_stored(nodes=raw))


class TestKeptSettings:
    def test_a_graph_without_settings_lists_every_node_that_kept_some(self):
        out, nodes = _saved(_drop_settings)
        assert _by_key(out) == KEPT_ALL
        assert len(out["kept_settings"]) == 4
        assert nodes["g-9"]["nodeSettings"] == OUTPUT_SETTINGS

    def test_an_unchanged_graph_lists_nothing(self):
        out, _ = _saved()
        assert out["kept_settings"] == []

    def test_a_node_saved_with_empty_settings_is_not_listed(self):
        out, nodes = _saved(_drop_settings, client=_stored_with("g-5", {}))
        assert [e["key"] for e in _by_key(out)] == ["g-2", "g-7", "g-9"]
        assert nodes["g-5"]["nodeSettings"] == {}

    def test_a_node_sent_with_empty_settings_is_not_listed(self):
        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "inputs", "g-5")["settings"] = {}
        out, nodes = _saved(edit)
        assert [e["key"] for e in _by_key(out)] == ["g-2", "g-7", "g-9"]
        assert nodes["g-5"]["nodeSettings"] == {}

    def test_a_label_matching_nothing_is_not_listed(self):
        def edit(graph):
            _drop_settings(graph)
            _relabel(graph, "g-5", "fresh")
        out, nodes = _saved(edit)
        assert [e["key"] for e in _by_key(out)] == ["g-2", "g-7", "g-9"]
        assert [n["nodeSettings"] for n in nodes.values() if n["nodeName"] == "label"] == [{}]

    def test_an_unused_g_number_matching_nothing_is_not_listed(self):
        def edit(graph):
            _drop_settings(graph)
            _relabel(graph, "g-5", "g-6")
        out, nodes = _saved(edit)
        assert [e["key"] for e in _by_key(out)] == ["g-2", "g-7", "g-9"]
        assert nodes["g-6"]["nodeName"] == "label" and nodes["g-6"]["nodeSettings"] == {}

    def test_a_saved_key_used_by_another_kind_of_node_is_not_listed(self):
        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "processes", "g-2")["process_id"] = 2357
            graph["connections"] = [c for c in graph["connections"] if "g-2" not in (c["from"], c["to"])]
        out, nodes = _saved(edit)
        assert [e["key"] for e in _by_key(out)] == ["g-5", "g-7", "g-9"]
        assert nodes["g-2"]["param"] == "2357" and nodes["g-2"]["nodeSettings"] == {}

    def test_publish_that_changes_pub_web_lists_the_other_kept_settings(self):
        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "outputs", "g-9")["publish"] = "rdata"
        out, nodes = _saved(edit)
        assert next(e for e in out["kept_settings"] if e["key"] == "g-9")["settings"] == ["pubDmeta", "pubWebApp"]
        assert nodes["g-9"]["nodeSettings"]["pubWeb"] == "rdata"

    def test_publish_equal_to_the_saved_value_lists_pub_web_too(self):
        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "outputs", "g-9")["publish"] = "html"
        out, _ = _saved(edit)
        assert next(e for e in out["kept_settings"] if e["key"] == "g-9")["settings"] == [
            "pubDmeta", "pubWeb", "pubWebApp"]

    def test_publish_over_a_node_that_stores_only_pub_web_does_not_list_it(self):
        def edit(graph):
            _drop_settings(graph)
            _entry(graph, "outputs", "g-9")["publish"] = "rdata"
        out, nodes = _saved(edit, client=_stored_with("g-9", {"pubWeb": "html"}))
        assert [e["key"] for e in _by_key(out)] == ["g-2", "g-5", "g-7"]
        assert nodes["g-9"]["nodeSettings"] == {"pubWeb": "rdata"}

    def test_publish_removed_and_empty_settings_clear_pub_web(self):
        def edit(graph):
            entry = _entry(graph, "outputs", "g-9")
            entry.pop("publish", None)
            entry["settings"] = {}
        out, nodes = _saved(edit, client=_stored_with("g-9", {"pubWeb": "html"}))
        assert nodes["g-9"]["nodeSettings"] == {}
        assert out["kept_settings"] == []

    def test_an_output_with_neither_publish_nor_settings_keeps_pub_web(self):
        def edit(graph):
            entry = _entry(graph, "outputs", "g-9")
            entry.pop("publish", None)
            entry.pop("settings", None)
        out, nodes = _saved(edit, client=_stored_with("g-9", {"pubWeb": "html"}))
        assert nodes["g-9"]["nodeSettings"] == {"pubWeb": "html"}
        assert out["kept_settings"] == [{"key": "g-9", "name": "report", "kind": "output", "settings": ["pubWeb"]}]

    def test_the_response_has_exactly_the_known_keys(self):
        out, _ = _saved(_drop_settings)
        assert sorted(out) == sorted(["pipeline_id", "edges", "connections", "unconnected_inputs",
                                      "previous_edges", "next_steps", "kept_settings"])
        assert out["next_steps"] == ["get_pipeline(1900) to check the saved graph."]
        assert out["pipeline_id"] == 1900

    def test_each_save_returns_its_own_list(self):
        first, _ = _saved(_drop_settings)
        second, _ = _saved()
        assert len(first["kept_settings"]) == 4 and second["kept_settings"] == []

    # ----- help text: short phrases for each rule, on whitespace collapsed text -----

    @pytest.mark.parametrize("tool", PIPELINE_TOOLS)
    def test_shared_help_states_the_key_and_settings_rules(self, tool):
        text = _words(tool)
        assert "any label you choose" not in text
        for name in SETTING_NAMES:
            assert f"`{name}`" in text
        assert "`g-`" in text and "up to nine digits" in text
        assert "any other string is a label" in text
        assert "`settings` on an entry of any kind" in text
        assert "`{}` or null means no settings" in text
        assert "`publish` is shorthand for `settings.pubWeb`" in text
        assert ("When there is no saved node to keep them from (always in `create_pipeline` and the preview, "
                "and for a new label in an update), entries without `settings` start with none "
                "(plus `publish` on an output)") in text
        assert "because there is no saved node to keep them from" not in text
        assert "`launchRunParam` is a non-empty string or null" in text
        assert "Unknown names are refused" in text
        assert "truthy `publish` that is not a string is refused" in text
        assert "any other string is a label and gets a fresh number, but an update refuses a saved key that is not of the `g-N` form" in text
        assert "A missing, empty or null `publish` means not given" in text
        assert "and so is a given one that differs from a `pubWeb` in `settings`" in text
        assert "A given `publish` when `settings` has no `pubWeb` sets it and is not refused" in text
        assert "and so is one that differs from `settings.pubWeb`" not in text

    def test_preview_and_create_help_ask_for_the_node_settings_too(self):
        assert "Show the user `connections`, `unconnected_inputs` and any node settings" in _words("create_pipeline_config")
        assert "show the user its connections and any node settings" in _words("create_pipeline")

    def test_update_help_warns_about_every_settings_change(self):
        text = _words("update_pipeline")
        assert "every node setting that will be added, changed or cleared" in text
        assert "settings lost because a node is removed, uses a label or changes kind" in text

    def test_update_help_says_what_a_label_does(self):
        text = _words("update_pipeline")
        assert "For a node that is already saved, use its `g-N` key from get_pipeline" in text
        assert "A label always makes a new node with a new number" in text
        assert "or the label is the one used to create the pipeline" in text
        assert "It keeps no saved settings or edge text" in text
        assert "saved options of existing runs may no longer apply to it" in text
        assert "A `g-N` key that matches no saved node makes a new node with that number and no kept settings" in text
        assert "if a saved node has that key now, the new node also gets its settings when the kind matches and `settings` is left out" in text
        assert "Use a new label in the entry and in its connections (get_pipeline can name `legacy` as `g-legacy` there)" in text
        assert "and include any settings the node should have" in text

    def test_update_help_says_what_an_empty_publish_does(self):
        text = _words("update_pipeline")
        assert "A missing, empty or null `publish` means not given, so it changes nothing" in text
        assert "removing or emptying only `publish` does not clear the report type" in text
        assert "If `publish` is given and `settings` has a different `pubWeb`, the save is refused" in text
        assert "If only `pubWeb` is removed from `settings`, a given `publish` puts it back" in text
        assert "If the values differ, the save is refused" not in text
        assert "a `publish` left out leaves the kept `pubWeb` alone" not in text
        assert text.count("puts it back") == 1

    def test_update_help_says_what_previous_edges_holds(self):
        text = _words("update_pipeline")
        assert "`previous_edges` (the edges before the save)" in text
        assert "the graph before the save" not in text

    def test_create_help_says_nothing_about_a_saved_graph(self):
        for tool in ("create_pipeline_config", "create_pipeline"):
            text = _words(tool)
            assert "kept_settings" not in text
            assert "keeps the saved settings" not in text

    def test_update_help_states_the_keep_rules(self):
        text = _words("update_pipeline")
        for phrase in ("`g-N`", "`settings`", "`kept_settings`", "replaces"):
            assert phrase in text
        assert "keeps the saved settings of the node with that key and kind" in text
        assert "`{}` or null clears them" in text
        assert "an object replaces every setting" in text
        assert "does not merge" in text
        assert "The graph replaces the old one entirely: pass every" in text
        assert ("an unchanged connection between the same saved nodes (same keys and kinds) "
                "keeps its saved edge text") in text
        assert "unless a process or module port has changed" in text

    def test_update_help_names_the_exceptions_to_replacing_the_graph(self):
        text = _words("update_pipeline")
        assert "The exceptions are the node settings and saved edge text that are kept, as described below" in text
        assert "Node settings are the one thing it can keep" not in text

    def test_update_help_makes_the_start_empty_rule_conditional(self):
        text = _words("update_pipeline")
        assert "When there is no saved node to keep them from" in text
        assert "An entry without `settings` keeps the saved settings" in text

    def test_update_help_says_what_to_do_about_publish(self):
        text = _words("update_pipeline")
        assert "`get_pipeline` shows both `publish` and `settings.pubWeb`" in text
        assert "change both" in text
        assert "the save is refused" in text
        assert "puts it back" in text
        assert CLEAR_PUB_WEB in text

    def test_update_help_says_what_to_do_about_chosen_numbers_and_saved_keys(self):
        text = _words("update_pipeline")
        assert "can pick up the saved options of runs" in text
        assert "Use a label for an unrelated node" in text
        assert "cannot be reused" in text

    def test_update_help_describes_kept_settings_in_the_returns_part(self):
        text = _words("update_pipeline")
        returns = text[text.index("Returns "):]
        assert "`kept_settings`" in returns
        assert "`key`, `name`, `kind` and `settings`" in returns
        assert "only nodes whose `settings` were left out" in returns
        assert "only settings whose saved value did not change" in returns
        assert "The save has already happened" in returns
        assert "check that each listed node is the one you meant" in returns

    @pytest.mark.parametrize("tool", ["create_pipeline_config", "update_pipeline"])
    def test_preview_limit_is_stated(self, tool):
        text = _words(tool)
        assert "The preview does not read the saved pipeline" in text
        assert "cannot show which settings or edge text an update will keep" in text
        assert "numbers for new labels can differ" in text
        assert "an update can refuse a graph the preview accepts" in text

    def test_create_pipeline_does_not_describe_the_preview(self):
        assert "The preview does not read the saved pipeline" not in _words("create_pipeline")

    def test_get_pipeline_help_states_the_publish_rule(self):
        text = _words("get_pipeline")
        assert "`settings`" in text
        assert "`publish` and `settings.pubWeb`" in text
        assert "change both" in text
        assert CLEAR_PUB_WEB in text
        assert "An entry carries its saved `settings` when it has any" in text
        assert "An output also carries `publish` when its report type (`pubWeb`) is set" in text
        assert "Removing or emptying only `publish` changes nothing" in text
