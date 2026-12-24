"""
Every tool the server registers carries MCP annotations that say whether it
changes anything, whether it may delete, overwrite or stop something, and
whether it reaches past Foundry Connect.
"""

import asyncio

import pytest

from src.foundry_mcp import server
from src.foundry_mcp.tool_annotations import TOOL_ANNOTATIONS, annotations_for


def _listed_tools():
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


def test_table_names_exactly_the_registered_tools():
    registered = set(_listed_tools())
    assert len(registered) == 162
    assert registered - set(TOOL_ANNOTATIONS) == set(), "tools missing from tool_annotations.py"
    assert set(TOOL_ANNOTATIONS) - registered == set(), "tool_annotations.py lists tools that do not exist"


def test_every_tool_is_served_with_all_three_hints():
    for name, tool in _listed_tools().items():
        annotations = tool.annotations
        assert annotations is not None, name
        assert annotations == TOOL_ANNOTATIONS[name], name
        assert annotations.readOnlyHint is not None, name
        assert annotations.destructiveHint is not None, name
        assert annotations.openWorldHint is not None, name


def test_a_read_only_tool_is_never_destructive():
    for name, annotations in TOOL_ANNOTATIONS.items():
        if annotations.readOnlyHint:
            assert annotations.destructiveHint is False, name


@pytest.mark.parametrize(
    "name",
    [
        "delete_metadata_field",
        "delete_process_script_asset",
        "workbench_delete",
        "workbench_terminate",
        "terminate_run",
        "app_terminate",
        "hpc_app_stop",
        "workbench_stop",
        "workspace_cancel",
        "put_process_script_asset",
        "update_run",
        "update_process",
        "update_pipeline",
        "app_execute",
        "workspace_run",
        "skill_update",
        "skill_move",
        "skill_delete",
        "skill_revert",
        "skill_tree_update",
        "skill_tree_delete",
        "skill_set_inclusion",
        "skill_editor_remove",
        "skill_scope_manager_remove",
    ],
)
def test_tools_that_delete_overwrite_or_stop_are_destructive(name):
    assert annotations_for(name).destructiveHint is True


@pytest.mark.parametrize(
    "name",
    [
        "initiate_run",
        "hpc_app_launch",
        "notebook_open",
        "workbench_launch",
        "workbench_start",
        "workspace_run",
        "export_process_revision",
        "export_pipeline_revision",
        "publish_process_revision",
        "create_dataset_from_accessions",
    ],
)
def test_tools_that_spend_compute_or_publish_outside_are_open_world(name):
    annotations = annotations_for(name)
    assert annotations.readOnlyHint is False
    assert annotations.openWorldHint is True


def test_capturing_an_example_writes_but_is_not_destructive():
    # Each capture is stored as a new record; an earlier one is never
    # overwritten or deleted.
    annotations = annotations_for("capture_process_example")
    assert annotations.readOnlyHint is False
    assert annotations.destructiveHint is False
    assert annotations.openWorldHint is False


def test_name_prefixes_that_only_read_are_read_only():
    for name, annotations in TOOL_ANNOTATIONS.items():
        if name.startswith(("list_", "get_", "search_", "check_")):
            assert annotations.readOnlyHint is True, name


def test_an_unclassified_tool_is_refused():
    with pytest.raises(KeyError, match="no entry in tool_annotations.py"):
        annotations_for("a_tool_nobody_classified")


def test_setting_inclusion_replaces_decisions_but_a_personal_switch_does_not():
    assert annotations_for("skill_set_inclusion").destructiveHint is True
    assert annotations_for("skill_set_active").destructiveHint is False


def test_adding_a_person_writes_and_removing_one_is_destructive():
    for name in ("skill_editor_add", "skill_scope_manager_add"):
        annotations = annotations_for(name)
        assert annotations.readOnlyHint is False and annotations.destructiveHint is False, name
    for name in ("skill_editors_list", "skill_editor_candidates", "skill_scope_managers_list"):
        assert annotations_for(name).readOnlyHint is True, name
