"""
MCP tool annotations for every tool this server registers.

Each tool is listed once, under the kind of effect it has. MCP clients read
these hints to decide when to ask the person before a call:

- readOnlyHint: the tool changes nothing.
- destructiveHint: the tool may delete, overwrite, stop or replace something
  that already exists. Only meaningful when readOnlyHint is false.
- openWorldHint: the tool reaches past Foundry Connect's own records: a git
  repository, a public sequence archive, a container registry, or compute on
  a cluster or cloud that the person may pay for.

`annotations_for` raises for a tool that is not listed here, so a new tool
cannot be registered without someone deciding its hints.
"""

from mcp.types import ToolAnnotations

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
READ_ONLY_EXTERNAL = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
WRITES = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
WRITES_EXTERNAL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
DESTRUCTIVE_EXTERNAL = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)

_GROUPS = {
    # Reads Foundry Connect records and run outputs. Changes nothing.
    "READ_ONLY": (
        "fetch_report",
        "list_processes",
        "list_files",
        "download_file",
        "load_file",
        "get_report_dirs",
        "get_all_report_paths",
        "list_runs",
        "get_run",
        "get_run_log",
        "list_published_outputs",
        "get_run_details",
        "list_run_environments",
        "get_run_advanced_settings",
        "list_projects",
        "get_project",
        "get_study",
        "list_knowledge_bases",
        "search_knowledge_base",
        "read_knowledge_source",
        "list_knowledge_claims",
        "skills_catalog",
        "skills_browse",
        "skill_read",
        "skill_versions",
        "skill_diff",
        "skill_deleted_list",
        "skill_owners_list",
        "skill_tree_deleted_list",
        "skill_inclusion_list",
        "skill_scopes_list",
        "skill_editors_list",
        "skill_editor_candidates",
        "skill_scope_managers_list",
        "list_pipelines",
        "list_featured_pipelines",
        "recommend_pipeline",
        "watch_run",
        "summarize_results",
        "list_results",
        "suggest_apps",
        "diff_run_defaults",
        "get_started",
        "plan_run",
        "list_all_processes",
        "get_process_details",
        "get_process_revisions",
        "compare_process_revisions",
        "list_process_parameters",
        "get_process_parameters",
        "list_menu_groups",
        "get_menu_group_by_name",
        "list_datasets",
        "search_datasets",
        "search_collections",
        "get_collection_details",
        "get_collection_fields",
        "search_canvas",
        "get_canvas_details",
        "get_canvas_fields",
        "search_metadata_fields",
        "get_field_details",
        "search_metadata_records",
        "get_metadata_record",
        "list_apps",
        "discover_app_endpoints",
        "hpc_app_list",
        "hpc_app_status",
        "app_operation_status",
        "compute_open",
        "workbench_list",
        "workbench_applications",
        "list_process_script_assets",
        "get_pipeline_repository",
        "export_pipeline_wdl",
        "list_pipeline_menu_groups",
        "get_process_publication_status",
        "get_process_example",
        "get_pipeline",
        "get_pipeline_ports",
        "create_pipeline_config",
        "list_pipeline_revisions",
        "workspace_list",
        "workspace_job_status",
        "get_job_result",
    ),
    # Reads a git repository, or the files on a run's cluster, outside
    # Foundry Connect. Changes nothing.
    "READ_ONLY_EXTERNAL": (
        "check_process_import",
        "check_pipeline_import",
        "preflight_run",
    ),
    # Creates new records in Foundry Connect. Nothing existing is changed.
    "WRITES": (
        "save_knowledge_note",
        "skill_create",
        "skill_tree_create",
        "skill_tree_restore",
        "skill_set_active",
        "skill_editor_add",
        "skill_scope_manager_add",
        "create_vmeta_dataset",
        "create_run",
        "duplicate_run",
        "create_project",
        "prepare_samples",
        "duplicate_process",
        "create_process",
        "create_process_parameter",
        "create_menu_group",
        "create_collection",
        "add_files_to_dataset",
        "create_canvas",
        "create_metadata_field",
        "create_metadata_record",
        "validate_process_revision",
        "capture_process_example",
        "create_pipeline",
        "create_process_config",
    ),
    # Creates something outside Foundry Connect: starts compute the person may
    # pay for, pushes to a git repository without force, or reads a public
    # archive, a registry or a repository to create a new record.
    "WRITES_EXTERNAL": (
        "create_dataset_from_accessions",
        "hpc_app_launch",
        "notebook_open",
        "workbench_launch",
        "workbench_start",
        "workbench_extend",
        "workspace_create",
        "export_process_revision",
        "import_process_from_repository",
        "export_pipeline_revision",
        "import_pipeline_from_repository",
        "reserve_process_publication",
        "publish_process_revision",
    ),
    # Changes, replaces, deletes or stops something that already exists in
    # Foundry Connect's own records or its shared app server.
    "DESTRUCTIVE": (
        "upload_file",
        "update_run",
        "update_run_advanced_settings",
        "make_sample_sheet",
        "update_process",
        "update_metadata_field",
        "delete_metadata_field",
        "update_metadata_record",
        "update_metadata_records",
        "app_terminate",
        "connect_process_repository",
        "put_process_script_asset",
        "delete_process_script_asset",
        "connect_pipeline_repository",
        "deprecate_process_revision",
        "update_pipeline",
        "skill_update",
        "skill_move",
        "skill_delete",
        "skill_revert",
        "skill_tree_update",
        "skill_tree_delete",
        "skill_set_inclusion",
        "skill_editor_remove",
        "skill_scope_manager_remove",
    ),
    # Acts on a cluster, a cloud machine or a running app in a way that may
    # overwrite earlier outputs, change files or stop work: launching a run,
    # running a workspace command, editing and running cells in a live
    # notebook, calling an app endpoint, resizing a machine, or stopping,
    # cancelling or removing cluster jobs and cloud machines.
    "DESTRUCTIVE_EXTERNAL": (
        "initiate_run",
        "workspace_run",
        "app_execute",
        "workbench_edit",
        "launch_app",
        "terminate_run",
        "hpc_app_stop",
        "workbench_stop",
        "workbench_terminate",
        "workbench_delete",
        "workspace_cancel",
    ),
}

TOOL_ANNOTATIONS: dict[str, ToolAnnotations] = {}
for _label, _names in _GROUPS.items():
    _annotations = {
        "READ_ONLY": READ_ONLY,
        "READ_ONLY_EXTERNAL": READ_ONLY_EXTERNAL,
        "WRITES": WRITES,
        "WRITES_EXTERNAL": WRITES_EXTERNAL,
        "DESTRUCTIVE": DESTRUCTIVE,
        "DESTRUCTIVE_EXTERNAL": DESTRUCTIVE_EXTERNAL,
    }[_label]
    for _name in _names:
        if _name in TOOL_ANNOTATIONS:
            raise ValueError(f"tool {_name!r} is listed in more than one annotation group")
        TOOL_ANNOTATIONS[_name] = _annotations


def annotations_for(tool_name: str) -> ToolAnnotations:
    """Return the annotations for a tool, or raise if it was never classified."""
    try:
        return TOOL_ANNOTATIONS[tool_name]
    except KeyError:
        raise KeyError(
            f"tool {tool_name!r} has no entry in tool_annotations.py; "
            "add it to the group that matches what it does"
        ) from None
