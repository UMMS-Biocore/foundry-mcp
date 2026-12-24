# Foundry Connect MCP Server

Connect AI assistants to Foundry Connect bioinformatics workflows. Works with Cursor, Claude Desktop, and other MCP-compatible tools.

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)

---

## Quick Start (Docker)

**1. Run the server:**

```bash
docker compose up --build -d
```

**2. Configure your AI client** (`~/.cursor/mcp.json` for Cursor):

```json
{
  "mcpServers": {
    "foundry": {
      "url": "http://127.0.0.1:8705/mcp",
      "headers": {
        "X-Foundry-Connect-Hostname": "https://your-viafoundry-instance.com",
        "X-Foundry-Connect-Token": "your-personal-access-token"
      }
    }
  }
}
```

**3. Restart your AI client** and start chatting!

---

## Getting Your Personal Access Token

To connect any AI assistant to Foundry Connect, you need a Personal Access Token (PAT) configured for MCP usage.

> **Header names:** the examples below use `X-Foundry-Connect-Token` / `X-Foundry-Connect-Hostname`. The legacy `X-ViaFoundry-Token` / `X-ViaFoundry-Hostname` headers are still accepted for backward compatibility, so existing configurations keep working.

**1.** Log in to your Foundry Connect instance and click your **Profile** icon in the top-left corner. Select **Personal Access Tokens**.

**2.** Click **Create New Token**. Fill in the following:

- **Token Name** — A descriptive label (e.g., "Claude Code MCP", "Cursor MCP").
- **Expiration Date** — Choose when the token expires. Default is 30 days; maximum is 1 year.
- **Token Usage** — Select **MCP (Model Context Protocol)**. This generates a token with the required `via_mcp_` prefix for use with AI assistants.

**3.** Click **Create Token**. Your token will be displayed once — copy it immediately and store it securely. You will not be able to view it again.

**4.** After creation, Foundry Connect provides a ready-to-use MCP configuration snippet under **Usage Examples**. Use the **MCP** tab and select your client (Cursor or VS Code) from the dropdown to get a config block you can copy directly into your editor. For Claude Code and Claude Desktop, see the configuration sections below.

### Explore Pipelines

- "What pipelines are available in Foundry Connect?"
- "Show me details about the RNA-Seq pipeline"
- "What parameters does process 42 need?"
- "Show me the revision history for pipeline 123"
- "Create a new process based on an existing one"

### Launch Apps

- "What apps are available?"
- "Launch CellxGene"
- "Run the JupyterLab app"
- "Show me all available applications"
- "Start RStudio in cluster mode"

### Search Data

- "Find datasets related to 'human genome'"
- "Search for collections about cancer studies"
- "Show me details about collection 15"
- "Search for canvas visualizations about RNA-Seq"
- "What metadata fields does this collection have?"

### Manage Metadata

- "Search for metadata records matching 'cancer'"
- "Show me metadata record 456"
- "What metadata fields are defined in the system?"
- "Create a new metadata record for my experiment"

---

## Available Tools (119 Total)

### 🧭 Getting Started & Planning (4 tools)

Go from a scientific goal to a pipeline and the choices its run needs.

| Tool | What It Does |
| ---- | ------------ |
| `get_started` | The order of tools for common tasks: starting an analysis, finding out why a run failed, finding results, or running a chain of workspace steps |
| `list_featured_pipelines` | List the curated, ready to run pipelines |
| `recommend_pipeline` | Suggest curated pipelines for a scientific goal, with the reason for each and a past run to copy |
| `plan_run` | Show the choices a pipeline run needs (samples, design, genome, steps) with their values from a past run |

---

### 📊 Report Management (11 tools)

Access and manage Foundry Connect reports and files.

| Tool                   | What It Does                                         |
| ---------------------- | ---------------------------------------------------- |
| `fetch_report`         | Get complete report data with metadata               |
| `list_processes`       | List all processes that generated output in a report |
| `list_files`           | List files (all or by specific process)              |
| `download_file`        | Download a file: a figure (.png, .jpg) or a PDF page comes back as an image you can see (`page=N` picks the PDF page), other files up to 48 KB inline, larger as a link (`delivery="url"` always returns a link) |
| `load_file`            | Read one page of a table, or a small text file |
| `upload_file`          | Upload files to reports                              |
| `get_report_dirs`      | Get available directories for file uploads           |
| `get_all_report_paths` | Get all accessible file paths in a report            |
| `list_results` | List a finished run's outputs grouped by type (differential expression, quality control, quantification, alignments) |
| `summarize_results` | Summarize a finished run's findings: differentially expressed genes per comparison, the strongest changes and a quality verdict |
| `suggest_apps` | Suggest which of your installed apps to open a run's results in, and with which file (launches nothing) |

---

### 🏃 Run Management (21 tools)

Find, prepare, check, launch, follow and stop pipeline runs.

| Tool        | What It Does                                              |
| ----------- | --------------------------------------------------------- |
| `list_runs` | List and search for runs/pipeline executions              |
| `get_run`   | Get detailed run info by ID or name (supports fuzzy match)|
| `get_run_log`         | Execution logs for a run (diagnose failures); `attempt_id` optional |
| `get_run_details`     | Compact run config; `verbose=True` returns the full editable inputs/processOptions |
| `list_published_outputs` | Where each final output of a run lives on its run environment (`dir`), plus the files copied back for reports; `attempt_id` optional |
| `diff_run_defaults`   | Read back only the inputs and processOptions that differ from the pipeline defaults, or are empty where a default exists |
| `create_vmeta_dataset`| Create an empty vmeta dataset (returns _id for run inputs)      |
| `duplicate_run`       | Duplicate a run into a project/pipeline; returns `duplicatedRunId` |
| `list_projects`       | List the projects you own                                      |
| `get_project`         | One project's description, runs, studies and the knowledge bases in scope (works for projects shared with you) |
| `get_study`           | One study's summary, linked projects and the knowledge bases in scope |
| `list_knowledge_bases` | Knowledge bases in scope for a project or a study, or all you can open |
| `search_knowledge_base` | Search one knowledge base: source titles, claims and matching text |
| `read_knowledge_source` | Read one source file of a knowledge base                      |
| `list_knowledge_claims` | The claims recorded in a knowledge base, with quote and citation |
| `save_knowledge_note` | Save a new note in a knowledge base, or the next version of one |
| `skills_catalog`      | The skill trees you can read, and whether each is on for you  |
| `skills_browse`       | The folders and skills inside one folder of a skill tree      |
| `skill_read`          | A skill's SKILL.md and file list, or one of its files at any version |
| `skill_versions`      | Every version of a skill, oldest first                        |
| `skill_diff`          | A unified diff of a skill's files between two versions        |
| `skill_deleted_list`  | The skills deleted from a tree (editors of the tree only)     |
| `skill_create`        | Create a skill in a tree you may change, or in your own private tree when `tree_uuid` is left blank |
| `skill_update`        | Write or remove a skill's files as one new version, refused if someone changed it since you read it |
| `skill_move`          | Move a skill to another folder with the skills nested under it |
| `skill_delete`        | Delete a skill; a branch needs `include_nested=true`          |
| `skill_revert`        | Put a skill back to an earlier version, or restore a deleted one |
| `skill_owners_list`   | The organizations, groups and private or public owners a skill tree may be made for |
| `skill_tree_create`   | Make a skill tree for an owner                                |
| `skill_tree_update`   | Change a tree's title, description or tags, refused if someone changed it since you read it |
| `skill_tree_delete`   | Delete a skill tree you manage                                |
| `skill_tree_restore`  | Restore a deleted skill tree                                  |
| `skill_tree_deleted_list` | The deleted skill trees you manage                        |
| `skill_inclusion_list` | Which skills a tree, your organizations and your groups exclude or turn off by default |
| `skill_set_inclusion` | Exclude, turn off by default or include a skill, folder or tree for a scope |
| `skill_set_active`    | Switch a skill, folder or tree on or off for yourself          |
| `skill_scopes_list`   | The organizations and groups you may set skill inclusion for   |
| `skill_editors_list`  | The editors of an organization or group tree, with name and email |
| `skill_editor_candidates` | The owner's members who can be made editors                |
| `skill_editor_add`    | Make a member of the tree's owner an editor, named by email    |
| `skill_editor_remove` | Take editing rights away, named by email                       |
| `skill_scope_managers_list` | The delegates who may set skill inclusion for an organization or group |
| `skill_scope_manager_add` | Let a member set skill inclusion for the scope, named by email |
| `skill_scope_manager_remove` | Take that right away, named by email                    |
| `create_project`      | Create a private project                                       |
| `list_pipelines`      | Search every pipeline you can read                             |
| `create_run`          | Create a new run of a pipeline; returns its form, your run environments and a proposed execution directory |
| `list_run_environments`| Run environments you can launch a run on, with a proposed directory each |
| `update_run`          | Save a run's inputs, processOptions, run environment, directories, name and executor settings before launch; send only what changes (`group_id` is required only when `permission` is 15 and the run has no saved group) |
| `get_run_advanced_settings` | A run's container (Docker, Singularity or off), executor settings for all processes and per process overrides; writes nothing |
| `update_run_advanced_settings` | Change those settings in place on a run not yet launched, after the user confirms (`confirm_update`) |
| `make_sample_sheet` | Build a differential expression run's group and comparison sheets and place them where the run expects them |
| `preflight_run` | Check a run before launch: dataset files, sample sheet paths and names, replicates, required inputs and the disk space estimate |
| `initiate_run`        | Launch a prepared run (newrun/resumerun/rerun)                 |
| `watch_run` | Show a run's progress: steps done, the step running now and any that failed (call it again for an update) |
| `terminate_run` | Stop a run's jobs and mark it Terminated. Cannot be undone, so it asks for confirmation (`confirm_terminate=True`) |

---

### 🔬 Process & Pipeline Management (21 tools)

Create, explore, and manage bioinformatics pipelines.

| Tool                        | What It Does                                        |
| --------------------------- | --------------------------------------------------- |
| `list_all_processes`        | Search and page the processes you can read |
| `get_process_details`       | Get a process's full configuration, scripts and parameters |
| `get_process_revisions`     | Get the revision history of a process |
| `compare_process_revisions` | Show what changed between two revisions of a process, as a diff per changed file |
| `duplicate_process`         | Copy a process so the copy can be changed on its own |
| `create_process`            | Create a new custom process |
| `update_process`            | Update an existing process in place, keeping port ids (with ownership guard) |
| `list_process_script_assets` | List the R, Python or shell files attached to a process revision, with their contents |
| `put_process_script_asset` | Attach or replace a script on a process revision; returns it to draft and is refused on a published revision |
| `delete_process_script_asset` | Remove a script from a process revision; returns it to draft and is refused on a published revision |
| `create_process_config`     | Generate process configuration helper               |
| `list_process_parameters`   | List all available parameter definitions            |
| `get_process_parameters`    | Get parameters filtered by name, type, or qualifier |
| `create_process_parameter`  | Create new parameter definition                     |
| `get_pipeline`              | Read a pipeline's fields and graph, each connection named by process and port, each node with any saved `settings` |
| `get_pipeline_ports`        | List a pipeline's inputs and outputs as a module, with their slots and types |
| `create_pipeline_config`    | Preview a pipeline built from processes and modules, type checking every connection (writes nothing) |
| `create_pipeline`           | Create that pipeline, private, after the user confirms (`confirm_create`) |
| `list_pipeline_revisions`   | List a pipeline's revisions; each has its own pipeline id |
| `export_pipeline_wdl`       | Export a pipeline as a WDL package, with its required inputs and the reason for each placeholder task (writes nothing) |
| `update_pipeline`           | Save a new graph over a private, unpinned pipeline in place, after the user confirms (`confirm_update`). Entries without `settings` keep the saved ones when the `g-N` key and node kind match, and `kept_settings` lists them |

---

### 🔗 Git Repositories (9 tools)

Export processes and pipelines to git, and import them from git. Connecting and
exporting need write permission on the process or pipeline. Imported code has not
been reviewed on your installation, so run the matching check first and import only
after the user agrees.

| Tool | What It Does |
| ---- | ------------ |
| `connect_process_repository` | Connect a process to its git repository (https only); the repository URL cannot be changed later |
| `export_process_revision` | Commit, tag and push a process revision to its connected repository; no commit is made if nothing changed |
| `check_process_import` | List the processes a repository publishes, or show what importing one would do (writes nothing) |
| `import_process_from_repository` | Import the checked revision as a new process, after the user agrees (`confirm_import`) |
| `connect_pipeline_repository` | Connect a pipeline to its git repository and folder, or replace that connection, including its stored login (https only) |
| `get_pipeline_repository` | Read a pipeline's repository connection and last exported tag; needs write permission |
| `export_pipeline_revision` | Push a pipeline, with every process and module it uses, to its connected repository; each gets its own tag |
| `check_pipeline_import` | Show what importing a pipeline would do for each process, module and the pipeline itself, and whether it can be applied (writes nothing) |
| `import_pipeline_from_repository` | Import a checked pipeline with the processes and modules it uses, after the user agrees |

---

### 🏷️ Process Publication (7 tools)

Take a process revision from draft to a published revision in its connected
repository: validate it, start publication, capture an accepted test run as its
example, then publish. Every tool needs write permission on the process and
Foundry Connect 2.29.1 or later. Test runs are started from the normal run flow,
not from these tools.

| Tool | What It Does |
| ---- | ------------ |
| `get_process_publication_status` | Show the revision's state and which publication requirement is unmet, and why (writes nothing) |
| `validate_process_revision` | Validate the revision's contract and record the result |
| `reserve_process_publication` | Start publication: reserve the container digest and open a publication attempt |
| `capture_process_example` | Capture an accepted test run as the revision's example |
| `get_process_example` | Read the revision's example; the HTML report only when asked (`include_report`) |
| `publish_process_revision` | Publish the revision once, permanently, after the user agrees (`confirm_publish`) |
| `deprecate_process_revision` | Mark a published revision as no longer recommended, with a reason and an optional successor, after the user agrees (`confirm_deprecate`); cannot be undone |

---

### 📂 Menu Group Management (4 tools)

Organize processes into groups, and find the groups pipelines are listed under.

| Tool                     | What It Does                                   |
| ------------------------ | ---------------------------------------------- |
| `create_menu_group`      | Create new menu group for organizing processes |
| `list_menu_groups`       | List the process menu groups |
| `get_menu_group_by_name` | Find a process menu group's ID by name |
| `list_pipeline_menu_groups` | List the pipeline menu groups, a separate list from the process menu groups |

---

### 🚀 App Management & Launch (9 tools)

Discover and launch applications in Foundry Connect, and work in a running cluster
notebook.

| Tool                     | What It Does                                                 |
| ------------------------ | ------------------------------------------------------------ |
| `list_apps`              | List all available applications with names, IDs, and details |
| `launch_app`             | Launch/run an application with specified parameters          |
| `discover_app_endpoints` | Discover available API endpoints (advanced/debugging)        |
| `hpc_app_launch`         | Launch an app (marimo by default) as a job on a cluster run environment, with chosen data roots mounted |
| `hpc_app_list`           | List your cluster app launches and their states              |
| `hpc_app_status`         | Check one cluster app launch: state, end reason and mounts   |
| `hpc_app_stop`           | Stop a cluster app launch, after the user confirms           |
| `app_execute` | Read, create, edit, run and delete cells, or run code, in your running cluster notebook (marimo); every call is recorded. Needs the **Run code in my cluster notebooks** permission, and each app must run on its own web origin (set up by an administrator) |
| `app_operation_status` | Wait up to 50 seconds for an `app_execute` operation and return its result |

---

### 🖥️ Compute Sessions (11 tools)

Manage your Workbench cloud VMs and shared server apps, and open any compute
session. Every tool that starts, stops, changes or deletes a session needs the
**Manage my compute sessions** permission: reconnect the assistant and tick that
box if a tool answers `compute_control_not_granted`. No tool reads a VM login or
any other browser credential; `compute_open` only builds a link the person opens
in their own browser.

| Tool                     | What It Does                                                 |
| ------------------------ | ------------------------------------------------------------ |
| `compute_open`           | Build the Foundry Connect link that opens an existing session (Workbench, shared server app or cluster app) in the browser |
| `workbench_list`         | List your Workbench machines with their state and allowed actions |
| `workbench_applications` | List the Workbench applications you can launch and the machine types |
| `workbench_launch`       | Launch a billed Workbench machine, after the user confirms   |
| `workbench_stop`         | Stop a machine and keep its disk                             |
| `workbench_start`        | Resume a stopped machine                                     |
| `workbench_extend`       | Move a machine's auto stop, up to 10 days ahead              |
| `workbench_edit`         | Rename a machine, change its machine type or grow its disk   |
| `workbench_terminate`    | Delete a machine's cloud VM. Asks for confirmation (`confirm_terminate=True`) |
| `workbench_delete`       | Remove an ended machine from your list. Asks for confirmation (`confirm_delete=True`) |
| `app_terminate`          | Terminate a shared server app instance. Asks for confirmation (`confirm_terminate=True`) |

---

### 📦 Workspaces (6 tools)

Run code in a container in a workspace on a run environment that has container
execution turned on. A job that needs approval returns a link: a person opens
it in Foundry Connect and approves there. No tool can approve a job.

| Tool                   | What It Does                                                        |
| ---------------------- | ------------------------------------------------------------------- |
| `workspace_list`       | List your workspaces, optionally on one run environment             |
| `workspace_create`     | Create a workspace on a run environment                             |
| `workspace_run`        | Run a command as a job, or as a chain step that starts after another step ends (`after`, `when`, `hold`); returns its `submission_key` (reuse it to retry the same job) and, when approval is needed, the approval link |
| `workspace_job_status` | Read a job by its `submission_key`                                  |
| `get_job_result`       | Read a finished job's figure (as an image), values table (at most 500 rows), provenance blocks, exit code and output |
| `workspace_cancel`     | Cancel a queued or running job, or a waiting chain step; steps waiting on it are skipped |

---

### 🗂️ Dataset & Collection Management (9 tools)

Search and organize datasets and collections.

| Tool                     | What It Does                                 |
| ------------------------ | -------------------------------------------- |
| `list_datasets`          | List datasets you own, were shared or public |
| `search_datasets`        | Search the files inside one dataset          |
| `search_collections`     | Search for dataset collections               |
| `get_collection_details` | Get detailed collection information          |
| `get_collection_fields`  | Get metadata schema for a collection         |
| `create_collection`      | Create new dataset collection                |
| `add_files_to_dataset`   | Add files to existing dataset                |
| `prepare_samples` | Build a sample dataset from fastq paths, pairing R1 and R2 automatically and reporting any missing mate |
| `create_dataset_from_accessions` | Build a sample dataset from public accessions (GEO, SRA, ENA, DDBJ, BioSample, ArrayExpress); the run downloads the reads |

---

### 🎨 Canvas & Visualization Management (4 tools)

Create and explore data visualizations and dashboards.

| Tool                 | What It Does                                |
| -------------------- | ------------------------------------------- |
| `search_canvas`      | Search for canvas visualizations/dashboards |
| `get_canvas_details` | Get detailed canvas configuration           |
| `get_canvas_fields`  | Get fields/schema for a canvas              |
| `create_canvas`      | Create new canvas visualization             |

---

### 📋 Metadata Field Management (5 tools)

Define, explore and change metadata field schemas.

| Tool                     | What It Does                                            |
| ------------------------ | ------------------------------------------------------- |
| `search_metadata_fields` | Search metadata field definitions                       |
| `get_field_details`      | Get detailed field information                          |
| `create_metadata_field`  | Create new metadata field definition                    |
| `update_metadata_field`  | Change some settings of a field and keep the rest       |
| `delete_metadata_field`  | Delete a field definition (needs `confirm_delete=True`) |

---

### 📝 Metadata Record Management (5 tools)

Manage metadata data records.

| Tool                      | What It Does                       |
| ------------------------- | ---------------------------------- |
| `search_metadata_records` | Search for metadata data records   |
| `get_metadata_record`     | Get specific metadata record by ID |
| `create_metadata_record`  | Create new metadata data record    |
| `update_metadata_record`  | Update fields on one existing record (confirm first) |
| `update_metadata_records` | Update fields on many records in one collection, all rows checked before any write (confirm first) |

---

## Example Usage

```
You: "List all processes in report 3461"
AI: Found 2 processes: cellranger_multi, scRNA_Analysis_Module

You: "Show files in cellranger_multi"
AI: Found 3 files: web_summary.html (6MB), vdj_b_annotations.csv...

You: "Load the gene expression file"
AI: [displays table with gene expression data]

You: "Show me the files in cellranger_multi"
AI: Found 3 files:
    - all_all_web_summary.html (6.09 MB)
    - all_all_vdj_b_filtered_contig_annotations.csv (0.90 MB)
    - all_all_vdj_t_filtered_contig_annotations.csv (4.52 MB)

You: "Load the first CSV file and show me the first 5 rows"

AI: Here are the first 5 rows of the VDJ B cell annotations:
    [Table with barcode, contig_id, chain, v_gene, d_gene, j_gene columns...]
```

---

### Launching Applications

```
You: "What apps are available in Foundry Connect?"

AI: Let me list the available applications for you.
    [Uses list_apps()]

    Available applications:
    1. CellxGene (ID: 42) - Interactive single-cell data visualization
    2. JupyterLab (ID: 23) - Interactive notebook environment
    3. RStudio (ID: 15) - R statistical computing environment
    4. IGV (ID: 8) - Integrative Genomics Viewer
    ...

You: "Launch CellxGene for me"

AI: I'll launch CellxGene for you.
    [Uses list_apps(search="CellxGene") to find the app]
    Found: CellxGene (ID: 42)

    [Uses launch_app(app_id="42", run_type="standalone")]

    ✓ CellxGene has been launched successfully!
    You can access it once it's ready.

You: "Can you start RStudio in cluster mode?"

AI: Sure! Let me launch RStudio on the cluster.
    [Uses list_apps(search="RStudio")]
    Found: RStudio (ID: 15)

    [Uses launch_app(app_id="15", run_type="cluster")]

    ✓ RStudio launched in cluster mode!
```

---

### Creating Custom Pipelines

```
You: "I need to create a new process that runs STAR alignment. Can you help?"

AI: I'll help you create a STAR alignment process. First, let me get a list
    of available menu groups so we can organize it properly.

    [Lists menu groups]

You: "Put it in the RNA-Seq menu group"

AI: Perfect. Now, what input parameters do you need? Typically STAR needs:
    - FASTQ files (input)
    - Genome index directory (input)
    - Output directory (output)

You: "Yes, that's right. Also add a threads parameter"

AI: I'll create the process configuration with those parameters...
    [Creates and shows configuration]

    Would you like me to create this process now?
```

---

### Exploring Research Data

```
You: "Find all datasets related to breast cancer from 2024"

AI: Found 8 datasets matching 'breast cancer' from 2024:
    1. breast_cancer_rnaseq_cohort1_2024.bam
    2. breast_cancer_chipseq_h3k27ac_2024.bed
    3. BRCA_patient_samples_2024.fastq
    ...

You: "Show me the collection details for the RNA-seq dataset"

AI: Collection: Breast Cancer RNA-Seq Cohort 1 (2024)
    - ID: 1245
    - 120 patient samples
    - Created: 2024-03-15
    - Owner: oncology_research_team
    - Description: Comprehensive transcriptome analysis of breast cancer patients
    - Fields: patient_id, tissue_type, tumor_stage, collection_date, treatment_status

You: "What metadata fields are available for this collection?"

AI: The collection has 12 metadata fields:
    [Lists fields with types and descriptions]
```

---

## Configuration

### Claude Code

Claude Code supports MCP servers at two levels — project-scoped (shared with your team) and global (available across all your projects).

**Option A: CLI command** — The fastest way to add the Foundry Connect MCP server:

```bash
# Add globally (available in all projects)
claude mcp add --transport http --scope user foundry \
  --header "X-Foundry-Connect-Token: via_mcp_your-personal-access-token" \
  https://mcp.viafoundry.com/mcp

# Or add to the current project only
claude mcp add --transport http --scope project foundry \
  --header "X-Foundry-Connect-Token: via_mcp_your-personal-access-token" \
  https://mcp.viafoundry.com/mcp
```

**Option B: Manual configuration** — Add the config JSON directly to the appropriate file:

*Project-level* — Create a `.mcp.json` file in your project root. This makes Foundry Connect tools available to anyone who opens this project in Claude Code:

```json
{
  "mcpServers": {
    "foundry": {
      "type": "http",
      "url": "https://mcp.viafoundry.com/mcp",
      "headers": {
        "X-Foundry-Connect-Token": "via_mcp_your-personal-access-token"
      }
    }
  }
}
```

*Global* — Add the same configuration to `~/.claude.json` to make Foundry Connect tools available across all your projects:

```json
{
  "mcpServers": {
    "foundry": {
      "type": "http",
      "url": "https://mcp.viafoundry.com/mcp",
      "headers": {
        "X-Foundry-Connect-Token": "via_mcp_your-personal-access-token"
      }
    }
  }
}
```

> **Note:** The MCP server URL depends on your Foundry Connect deployment. For GCP-hosted instances, use `https://mcp.gcp.viafoundry.com/mcp` instead. Check with your Foundry Connect administrator for the correct URL.

### Claude Desktop

Edit the Claude Desktop configuration file:

- **Mac:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "foundry": {
      "url": "https://mcp.viafoundry.com/mcp",
      "headers": {
        "X-Foundry-Connect-Token": "via_mcp_your-personal-access-token"
      }
    }
  }
}
```

Restart Claude Desktop after saving for the changes to take effect.

### claude.ai code sandbox

Figures (.png, .jpg) and PDF pages need no sandbox and no allowlist:
`download_file` has the Foundry Connect server render them and returns them as
image content, one PDF page at a time (`page=N`). Any other large file is
handed over as a link for Claude to fetch in its code sandbox. On claude.ai
that sandbox reaches only allowlisted hosts, so for those files add your
Foundry Connect host first: Settings, Capabilities, Code execution and
file creation, set network egress to **Package managers and specific domains**
and add the host under **Additional allowed domains**. On a Team or Enterprise
plan an org admin does this in Admin settings, Capabilities. Then start a new
chat. Without it the download fails with HTTP 403, and the link answer's
`if_download_blocked` tells Claude to say so. Claude Code and other local
clients need nothing.

### Cursor / VS Code

Foundry Connect generates a ready-to-use config snippet when you create your token — select **Cursor** or **VS Code** from the dropdown and click **Copy Code**. Paste it into:

- **Cursor:** `~/.cursor/mcp.json`
- **VS Code:** Your MCP extension config file

### Custom Port

```bash
PORT=9000 docker compose up
```

### All Client Config Locations

| Client                   | Config File                                                       |
| ------------------------ | ----------------------------------------------------------------- |
| Claude Code (project)    | `.mcp.json` (project root)                                        |
| Claude Code (global)     | `~/.claude.json`                                                   |
| Claude Desktop (Mac)     | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Claude Desktop (Windows) | `%APPDATA%\Claude\claude_desktop_config.json`                     |
| Cursor                   | `~/.cursor/mcp.json`                                              |
| VSCode Continue          | `~/.continue/config.json`                                         |

---

## Security

The MCP server has two security modes to prevent misuse as an open proxy:

### Open Mode (Development/Localhost)

In open mode, clients can specify any Foundry Connect instance via the `X-Foundry-Connect-Hostname` header. This is the default when:

- Running standalone with `docker compose up` in the `mcp/` directory
- `FRONTEND_HOSTNAME` environment variable is not set
- `FRONTEND_HOSTNAME` is a localhost address (`localhost`, `127.0.0.1`, `0.0.0.0`, etc.)

**Client configuration (open mode):**

```json
{
  "mcpServers": {
    "foundry": {
      "url": "http://127.0.0.1:8705/mcp",
      "headers": {
        "X-Foundry-Connect-Hostname": "https://your-viafoundry.com",
        "X-Foundry-Connect-Token": "via_mcp_your-token"
      }
    }
  }
}
```

### Fixed Hostname Mode (Production)

In production deployments, the server locks to a specific Foundry Connect instance, ignoring client-provided `X-Foundry-Connect-Hostname` headers. This prevents the server from being used as an open proxy.

**Enabled when** `FRONTEND_HOSTNAME` is set to a non-localhost value (typically from Foundry Connect's `.env` file):

```bash
FRONTEND_PROTOCOL=https
FRONTEND_HOSTNAME="prod.viafoundry.com"
FRONTEND_PATH_PREFIX="/beta"
```

This constructs the fixed hostname: `https://prod.viafoundry.com/beta`

**Client configuration (fixed hostname mode):**

```json
{
  "mcpServers": {
    "foundry": {
      "url": "https://your-mcp-server.com/mcp",
      "headers": {
        "X-Foundry-Connect-Token": "via_mcp_your-token"
      }
    }
  }
}
```

> **Note:** In fixed hostname mode, clients only need to provide `X-Foundry-Connect-Token`. The `X-Foundry-Connect-Hostname` header is ignored.

### OAuth Connect

In addition to the `X-Foundry-Connect-Token` / `X-Foundry-Connect-Hostname` headers above, the server also accepts an OAuth bearer credential:

```
Authorization: Bearer via_mcp_your-token
```

When a request uses `Authorization: Bearer`, the server derives the Foundry Connect hostname from the request's `Host` header instead of `X-Foundry-Connect-Hostname`. If a request is unauthenticated, the server responds `401` with a `WWW-Authenticate` header pointing MCP clients at the Foundry Connect backend's `/.well-known/oauth-protected-resource` metadata, so OAuth-capable clients (like Claude) can discover and complete the authorization flow automatically instead of requiring a token to be pasted in by hand.

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `FRONTEND_HOSTNAME` | Target Foundry Connect hostname. If set (non-localhost), enables fixed hostname mode | None (open mode) |
| `FRONTEND_PROTOCOL` | Protocol for fixed hostname | `https` |
| `FRONTEND_PATH_PREFIX` | Path prefix for fixed hostname (e.g., `/beta`) | None |

---

## Cloud Deployment (HTTPS)

> **Security Note:** When deploying to cloud platforms, use fixed hostname mode to prevent the MCP server from being used as an open proxy. Set `FRONTEND_HOSTNAME` to your Foundry Connect instance.

### Google Cloud Run

```bash
gcloud run deploy foundry-mcp \
  --source . \
  --port 8705 \
  --set-env-vars="FRONTEND_HOSTNAME=your-viafoundry.com,FRONTEND_PROTOCOL=https"
```

### Fly.io

```bash
fly launch
fly secrets set FRONTEND_HOSTNAME=your-viafoundry.com FRONTEND_PROTOCOL=https
```

Then update your client config with the HTTPS URL:

```json
{
  "foundry": {
    "url": "https://your-app.fly.dev/mcp",
    "headers": {
      "X-Foundry-Connect-Token": "via_mcp_your-token"
    }
  }
}
```

---

## Alternative: Local Installation (without Docker)

```bash
# Install
pip install git+https://github.com/UMMS-Biocore/foundry-mcp.git

# Run server
foundry-mcp --port 8705
```

---

## Development

```bash
git clone https://github.com/UMMS-Biocore/foundry-mcp.git
cd foundry-mcp
pip install -e ".[dev]"
```

### Project Structure

```
foundry-mcp/
├── src/foundry_mcp/
│   ├── server.py        # MCP HTTP server
│   ├── client.py        # Foundry Connect client
│   ├── config.py        # Configuration
│   └── utils.py         # Utility functions
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

---

## Troubleshooting

**Server not responding?**

- Check container is running: `docker ps`
- Check logs: `docker logs foundry-mcp`

**Authentication failed?**

- Verify your token is valid in Foundry Connect web UI
- Check `X-Foundry-Connect-Hostname` includes `https://`

**Tools not showing in IDE?**

- Restart IDE completely (quit and reopen)
- Verify mcp.json syntax is valid JSON

---

## License

Apache 2.0 - see [LICENSE](LICENSE)
