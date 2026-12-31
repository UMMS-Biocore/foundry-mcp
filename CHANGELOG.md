# Changelog

## [Unreleased]

### Added
- **`get_run_log`** starts its summary with the server's plain explanation of a
  failure it recognises, for example a Java that is too new for the run's
  Nextflow, and returns it as `data.explanation`. A server that sends none
  gives the same answer as before.
- **Model databases.** `get_process_details`, `get_process_revisions` and the
  answers of `create_process`, `update_process` and `duplicate_process` list
  the model databases a process needs (`modelDatabases`, ids). `create_run`,
  `list_run_environments` and `get_run_details` (with `verbose=True` or
  `fields=["runEnvironment"]`, not in its default summary) show which of them
  each run environment has declared (`id` and `declared`), and
  `modelDatabaseShortfall`, the ids for which a launch there would be refused.
  `preflight_run` fails a run whose chosen environment has such a shortfall.
  The directory of a database is never returned. A server without the feature
  sends no such field, and none is added. When an environment's executor cannot
  use any model database, the server's `modelDatabaseUnsupportedBy` names it,
  and `preflight_run` advises choosing another run environment instead of
  declaring the databases.

### Fixed
- **Inactive run environments** are no longer offered. `create_run`,
  `list_run_environments` and `get_run_details` (with `verbose=True` or
  `fields=["runEnvironment"]`) leave them out, except the one a run already
  has selected, which is marked `active: false`. `preflight_run` fails a run
  whose selected environment is inactive. A server that does not send the
  flag gives the same answers as before.
- **`update_process` no longer deletes a port because the request left it out.**
  A port list that leaves out a stored port is refused, and nothing is saved.
  To delete ports, list their ids in `removeParameterIds`; the port lists may
  then be left out.
- **`create_process`** and **`update_process`** pass `modelDatabases` to the
  API. The SDK models dropped it, so a process was saved without it and failed
  at launch. A field left out keeps the stored list on update, `[]` clears it,
  and anything but a list of strings (`null` included) is refused before
  anything is sent. A refusal shows the server's own reason. If a save succeeds
  but the answer does not show the list asked for, the result carries
  `modelDatabasesWarning`.
- **`upload_file`** shows the server's own reason for a refused upload, as
  `Upload refused: ...`, without the SDK's wrapping text and error code.
- **`get_run_details`** no longer returns the stored variables of a run
  environment (`variable` and `bashVariable`) with `verbose=True` or
  `fields=["runEnvironment"]`. Every other field is unchanged.
- **`create_process`** and **`update_process`** pass `gpus`, `gpu_memory_gb`,
  `cpus`, `memory_gb` and `time_min` to the API. The SDK models dropped them, so
  a process created with GPUs was stored with none. A field left out keeps the
  stored value on update; `null` clears `gpu_memory_gb`, `cpus`, `memory_gb` or
  `time_min`. A value the server would refuse (a negative or non-integer
  number) is refused before anything is sent.
- **`get_process_details`** (and the answers of both save tools) return those
  fields when the server sends them.

### Changed
- **Lab skills need the user's yes.** The server's instructions, the
  `skill_read` and `skills_catalog` descriptions and the `use_skills` recipe no
  longer tell a client to look up lab skills on its own and apply them. They
  say to look when the user asks, to show the whole text, and to follow or save
  it only after the user says yes. Every `skill_read` and `skill_diff` answer that
  carries text starts its `next_steps` with the same rule, or says not to use
  the text when it is cut. The data returned is unchanged.
- **`skill_create`** takes an optional `tree_uuid`. Left blank, it saves into
  the caller's own private tree, which the first save makes. A person with more
  than one private tree is told to choose one. `skills_catalog` and
  `skills_browse` also answer `can_manage` and `head_commit` for a tree, and
  `skills_browse` lists `broken_links`, the links hidden from readers because
  their target is deleted or unreadable.
- **`create_process`**, **`duplicate_process`** and **`create_pipeline`** send an
  `Idempotency-Key` header, one new key per tool call. A dropped connection, a
  timeout, a gateway 502 or 504, and the server's "still being saved" answer are
  retried with the same key, so a retry cannot save a second row. A key the
  server says was already used for a different save is refused with an error
  that names the `saved_id`. A save that could not be confirmed (a 502, a 504,
  a dropped connection, or a save still running after the retries; no new
  attempt starts after about 90 seconds) is reported as possibly made, with a pointer to
  check before trying again. Only these three tools send a key.
  **Requirement:** retry safety needs a Foundry Connect server that supports
  the `Idempotency-Key` header (the hosted connector does). Against an older
  server a retried save can create a second copy.

### Added
- **Skill trees, inclusion and delegation** (17 tools). `skill_owners_list`
  names the owners a tree may be made for. `skill_tree_create`,
  `skill_tree_update`, `skill_tree_delete`, `skill_tree_restore` and
  `skill_tree_deleted_list` make and keep a tree. `skill_inclusion_list`,
  `skill_set_inclusion`, `skill_set_active` and `skill_scopes_list` show and
  set which skills a tree, an organization or a group excludes or turns off by
  default, and let a person switch a skill off for themselves. Excluded cannot
  be switched on by a person.
  `skill_editors_list`, `skill_editor_candidates`, `skill_editor_add` and
  `skill_editor_remove` name the editors of an organization or group tree by
  email. `skill_scope_managers_list`, `skill_scope_manager_add` and
  `skill_scope_manager_remove` name the delegates who may set inclusion for an
  organization or group. An email must match exactly one member. Adding
  someone who already holds the role, or removing a member who does not, answers
  success and changes nothing, so a lost answer is simply sent again. A
  delegate who left the organization or group no longer appears and cannot be
  removed with these tools. A tree editor does not decide what the members of a
  group see. `get_started` gains a `share a skill tree` topic.
  **Requirement:** needs a Foundry Connect version with skill trees, editors
  and scope delegation.
- **`skill_read`** passes through a skill's `children` (at most 40, with
  `children_truncated`), the `agents` it suggests, and a `kind` for each file
  (persona, template, code, text or other). The tool description and the server
  instructions say to read a parent first and open only the child that fits the
  goal, not every child. A server that does not answer these fields is read as
  before.
- **`download_file`** returns a figure or a PDF page as image content. For a
  `.png`, `.jpg`, `.jpeg` or `.pdf` file, `delivery="auto"` (and the new
  `delivery="image"`) has the Foundry Connect server render it, so the model
  sees it without a code sandbox or an allowlisted host. A PDF comes back one
  page at a time: `page=N` (1 based) picks the page, and the answer carries
  `page_count`. Other files, and `delivery="url"` and `"inline"`, behave as
  before. In `auto` mode an older server without the route (404 or 405), a
  file over 50MB or a type it cannot render falls back to the inline or link
  delivery; `delivery="image"` answers an error instead. A page past the end
  of a PDF is an error that names `page_count`. The `if_download_blocked` hint
  now says images and PDFs can be viewed without the sandbox.
  **Requirement:** needs a Foundry Connect server with the image preview
  route.
- **`skill_create`** and **`skill_update`**: write a skill, or change its files
  as one new version. An update needs the `base_commit` that `skill_read` now
  answers, and is refused with `conflict` when someone changed the skill
  since. It replaces no file the caller cannot have read in full (over 100000
  characters, or not text), and neither replaces nor removes a file of a
  nested skill. `semver` raises the
  skill's version without editing the header by hand.
- **`skill_move`**, **`skill_delete`** and **`skill_revert`**: move a skill with
  the skills nested under it, delete one, and go back to an earlier version or
  restore a deleted skill. Deleting a skill that holds others names them and
  needs `include_nested=true`.
- Every skill change carries a `change_id`. A call whose answer was lost is
  repeated with the same id and never lands twice.
- `skills_browse` and file reads with `skill_read` answer `can_write`.
  `get_started` gains an `edit a skill` topic.
- These tools need a Foundry Connect version whose skill reads answer the
  commit to base a change on.
- **`skills_catalog`**: lists the skill trees the account can read, the lab
  knowledge Foundry Connect keeps as skills, and whether each is on for the
  caller. Pages with `cursor`; `include_inactive` also lists trees that are off.
- **`skills_browse`**: lists the folders and skills directly inside one folder
  of a tree, 40 at a time. An entry with a `skill_uuid` is a skill.
- **`skill_read`**: reads a skill by `path` or `skill_uuid`. A path alone
  answers the current SKILL.md body and file list; with `version` or `file`
  it reads one file at that version. A deleted skill read with no version
  answers its last content and says it is deleted. A binary file is named as
  binary, and text over 100000 characters is cut and says `truncated`.
- **`skill_versions`**: a skill's history, oldest first, with each version's
  semver, path, change summary, author, date and whether it is the deletion.
- **`skill_diff`**: a unified diff of a skill's own files between two
  versions, cut and marked `truncated` when it is too long.
- **`skill_deleted_list`**: the skills deleted from a tree, for editors of
  the tree, each with its last path and last version.
- The server now sends `instructions` to every client: read `skills_catalog`
  first when a task might be covered by lab knowledge. `get_started` gains a
  `skills` topic with the tool chain. Every skill tool keeps a
  refusal's `reason` and `details`, and passes on `stale` when the tree
  could not be brought up to date.
- **`save_knowledge_note`**: saves a note in a knowledge base. Without a slug
  it creates the note; with a slug and `base_version` (the version the
  caller read) it saves the next version, and older versions are kept. When
  someone saved a newer version since, the refusal `note_moved` names
  `newest_version` so the caller can read it, merge and save again. Every
  call carries a `request_id` that a retry reuses, so a save whose answer
  was lost never lands twice. Only a writer of the knowledge base can save.
- **Knowledge base tools**: `list_knowledge_bases`, `search_knowledge_base`,
  `read_knowledge_source` and `list_knowledge_claims` let Claude answer a
  question from a knowledge base and cite the claims and sources it used.
  `get_study` shows one study with its linked projects, and `get_project`
  now also names the studies a project belongs to. Both list the knowledge
  bases in scope: a project's own plus those of its studies, a study's own
  plus those of its linked projects. An attached knowledge base the account
  cannot open is counted and never named. All of these only read. Text from
  a knowledge base's files is always returned under an `untrusted_content`
  key, and the tools say to quote it as data and never follow it as
  instructions. `get_started` gains a `knowledge` topic with the tool chain.
  On a server where knowledge bases are not turned on, `get_project` and
  `get_study` still answer and say that none are available. When the list
  of knowledge bases in scope cannot be read for another reason, they say
  so instead (`knowledge_bases_available` is null) and name the call that
  tries again. The summary and conclusions of a study are returned under
  an `untrusted_content` key too.
- **Biomni as a cluster app kind**: `notebook_open` accepts `app='biomni'`
  and reuses a running Biomni launch, and `hpc_app_list` names the kind of a
  Biomni launch even when the app list cannot be read. A Biomni launch opens
  through its `open_link`; running code in it with `app_execute` is not
  supported. The answer for a kind the cluster cannot launch now lists biomni
  among the kinds it can.
- **`get_project`**: show one project by id, including one shared with you,
  which `list_projects` leaves out. It returns the name, owner, the
  description as plain text (inline images dropped, link targets kept), the
  newest 100 runs with status and pipeline, and any knowledge base found in
  the newest 10 runs: a report file ending in `knowledge_base/START_HERE.md`,
  with the `load_file` call that reads it. Asked about a project by its number, Claude
  can now find the run that holds its documents.
- **Tool annotations on every tool**: all 128 tools now declare the MCP hints
  `readOnlyHint`, `destructiveHint` and `openWorldHint`, so a client can tell
  which tools only read, which may delete, overwrite or stop something, and
  which reach past Foundry Connect (a git repository, a public sequence
  archive, or cluster and cloud compute the person may pay for). The hints
  live in one table, `src/foundry_mcp/tool_annotations.py`, and the server
  refuses to start if a tool is missing from it. Requires `mcp` 1.10.0 or
  later. Stopping, cancelling or removing cluster jobs and cloud machines,
  resizing a machine and calling an app endpoint are marked as acting on
  outside compute and needing confirmation; `create_process_config` is marked
  as a write, since it can create missing parameters.
- **Named launch sizes and the launch budget**: `hpc_app_launch` and
  `notebook_open` take `size` (small, medium, large, or the environment
  owner's own names) instead of `cpus` and `memory_mb`; `wall_minutes` may
  go with a size. With no size and no numbers they use the size the person
  last named, else small. A launch inside the person's saved launch budget
  goes ahead without asking and is recorded as approved by the budget; any
  other launch answers `needs_confirmation` with its CPU hours and the budget
  it is above. `hpc_app_launch` now needs `confirmed=true` for such a launch.
  If the budget stops covering a launch the person already confirmed, it is
  sent once more with no budget claim instead of asking again.
  No tool writes the budget: only the person, signed in in a browser, can.
  A server without sizes keeps working with numbers and a confirmation.

### Fixed
- **`capture_process_example`** is no longer marked destructive. Each capture
  is stored as a new record and earlier ones are kept, so nothing is
  overwritten or deleted. It is still marked as a tool that writes.
- **Script asset tools report the server's reason**: `list_process_script_assets`,
  `put_process_script_asset` and `delete_process_script_asset` now fail the way
  the publication tools do. A refusal, such as an edit to a published revision,
  carries the server's message and status instead of a generic HTTP error text.
  These tools now raise an error rather than returning an error object.
- **`notebook_open` and `hpc_app_launch` use the app's own size**: a size left
  at 0 (omitted) is no longer filled with 1 CPU, 4096 MB and 60 minutes. It is
  left out of the launch request, so the server uses the app's declared size,
  else its kind default. An app that declares 2 CPUs or more memory can now be
  launched without passing sizes. The `needs_confirmation` answer and its CPU
  hours estimate show the size that would be used. A size you pass is still
  validated and sent unchanged. `hpc_app_launch` now treats 0 as omitted too.

### Added
- **Process publication tools**: seven tools take a process revision to
  publication from the assistant. `get_process_publication_status` shows the
  state and the unmet requirement with its reason; `validate_process_revision`,
  `reserve_process_publication` and `capture_process_example` climb the
  requirements; `get_process_example` reads the example and leaves its HTML
  report out unless `include_report` is true; `publish_process_revision`
  publishes permanently and `deprecate_process_revision` retires a published
  revision. The last two send nothing unless `confirm_publish` or
  `confirm_deprecate` is true. A refusal is raised with the server's message
  and status. Needs Foundry Connect 2.29.1 or later.
- **`notebook_open` opens the notebook and starts on an explicit request**: when
  the person's own message asks to start or open a notebook, the assistant
  passes `confirmed=true` at the default size without asking, opens `open_link`
  in its built in browser when it has one, and then edits cells with
  `app_execute` without asking which notebook. Vague messages still never
  launch. The `next_step` texts, the `notebook_open` and `app_execute`
  descriptions and the `get_started` notebook recipe say so.
- **Open my notebook**: `notebook_open(app)` is the whole open flow in one call.
  It reuses your running marimo, jupyter or shiny launch (no confirmation
  needed) and launches only when there is none and the call is confirmed, through the same path as
  `hpc_app_launch`. It waits up to about 50 seconds for the launch to run and
  answers one block: launch id, state, run environment id and name, resources,
  `ends_at`, `open_link` (a Foundry Connect page link with no login in it),
  `can_run_code` and a `next_step`. A new launch needs `confirmed=true`: without it the answer is
  `needs_confirmation` with the run environment, the resources and the CPU hours
  at most, and nothing is launched.
  rstudio, dash and generic answer "not available on the cluster yet".
  `get_started(topic="notebooks")` describes the flow.
- **`app_execute` and `app_operation_status` without a launch id**: `launch_id`
  is optional. The launch `notebook_open` last answered with is used while it
  runs, else your single running marimo notebook. Several or none answer
  `needs_choice` with the candidates. Jupyter and shiny answer that running code
  is not supported for them yet, with the `open_link`.
- **`next_step` on the cluster app tools**: `hpc_app_launch`, `hpc_app_status`,
  `hpc_app_list` and `hpc_app_stop` now say what to do next, and `hpc_app_list`
  shows each launch's app kind and run environment name.

- **No login secret in a cluster app answer**: any address or key that could
  carry a login (a `url`, a ticket, a cookie, a `?t=` query) is removed from the
  cluster app answers. Give the person `open_link` instead.
- **`app_execute` description**: the administrator can allow running code with
  one origin per launch or by allowing the shared origin. A 409
  `app_origin_not_isolated` means neither is turned on.
- **Node settings on pipelines**: `get_pipeline`'s `graph` now carries each
  node's `settings`, and `create_pipeline_config`, `create_pipeline` and
  `update_pipeline` accept `settings` on entries of every kind (`defVal`,
  `dropDown`, `showSett`, `inDescOpt`, `inLabelOpt`, `pubWeb`, `pubDmeta` and
  `pubWebApp`), checked before anything is saved. `update_pipeline` returns
  `kept_settings`, the nodes whose saved settings were kept because the entry
  sent no `settings`, with the setting names kept, so the caller can check that
  each is the node they meant. On an output, `publish` is shorthand for
  `settings.pubWeb`. Needs `viafoundry_sdk` 1.5.0.
- **Export a pipeline as WDL**: `export_pipeline_wdl(pipeline_id)` returns a
  pipeline as a WDL package that runs with miniwdl outside Foundry Connect: the
  files, the inputs you must supply, and one record per task written as a
  placeholder with the reason. It writes nothing on a server. The WDL engine
  must be turned on for your account and for the installation. A pipeline that
  cannot be written as WDL is refused with its reasons, and a package too large
  to show inline comes back as a list of file paths and sizes with a pointer to
  the Portability tab.
- **Launch limits for cluster apps**: `hpc_app_launch` now tells the assistant to
  read each run environment's limits (app caps for cpus, memory and wall time,
  the Longest job limit and CPU minutes per window) from the launch options,
  and to keep cpus x minutes and wall minutes within them. A launch refused for
  being over a limit returns the environment's limits, so the request can be
  lowered, or the person told that the environment's owner can raise the limit.
- **Compute session tools**: `workbench_list`, `workbench_applications`,
  `workbench_launch`, `workbench_stop`, `workbench_start`, `workbench_extend`,
  `workbench_edit`, `workbench_terminate` and `workbench_delete` manage your
  Workbench cloud VMs, `app_terminate` stops a shared server app instance, and
  `compute_open` builds the Foundry Connect link that opens an existing
  session in the person's browser without launching anything. Every list
  entry carries its `kind`, `session_id`, compute state and allowed actions.
  Terminate and delete are destructive and refuse to run without an explicit
  confirmation flag. A launch or change is never retried, and a lost answer
  is reported as unknown. No tool reads or sets a VM login. The tools that
  change a session need the "Manage my compute sessions" permission, and a
  connection without it is told to reconnect and tick that box.
- **Disk space estimate in preflight**: `preflight_run(run_id, input_bytes=None)`
  now asks the server how much space the run is expected to need (scaled from
  past runs of the same pipeline revision, or a rough multiple of the input
  size when there is too little history) and how much is free under the
  execution directory. The answer is a `size_estimate` warning section with
  the figure, its work and report parts, what the input size leaves out and
  whether it exceeds the free space. It never fails the preflight, and an
  older server without the estimate gets a one line note. A dataset created
  from accessions passes its raw size along on its own.
- **Notebook cell tools for assistants**: `app_execute` reads, creates, edits,
  runs and deletes cells in your running cluster notebook, and
  `app_operation_status` waits on a long one. Every call carries an operation
  id, so a retry never runs code twice. A result that was lost is reported as
  `outcome_unknown` and is never rerun, and a cell that changed under the
  assistant comes back as `conflict` with nothing written. Images come back as
  image content. The tools need the permission to run apps.
- **Where a run's outputs were published**: `list_published_outputs(run_id,
  attempt_id=None)` lists each final output of a run with the folder it was
  published to on the run environment (or its s3 or gs address), the files
  the platform copied back for reports and a count, so an agent reads an
  output in place instead of guessing paths. An empty file list does not mean
  the folder is empty, and `truncated` says when paths were left out. It
  reads only, and an older server without the listing gets a clear message.
- **Read back a run against its defaults**: `diff_run_defaults(run_id)` lists
  only the saved inputs and per process form fields (processOptions) whose
  value differs from the pipeline default, each with its default, plus the
  ones left empty where the pipeline has a default and saved keys the
  pipeline does not define. An agent confirms its edits in a few lines
  instead of reading every entry. It reads only.
- **Cluster app launches**: `hpc_app_launch`, `hpc_app_list`,
  `hpc_app_status` and `hpc_app_stop` launch an app (marimo by default) as a
  batch job on one of your cluster run environments, list and check those
  launches, and stop one. Each answer carries the mount map and the Foundry
  Connect link where the person opens the app. A launch is never retried, and
  a lost or gateway answer is reported as unknown with a pointer to
  `hpc_app_list`, so a second job is not started. The tools need a connection
  with the permission to run apps.
- **Pipeline header on create and update**: `create_pipeline` and
  `update_pipeline` take an optional `script_pipe_header` and save it as
  the pipeline header, so a copied pipeline keeps its header config.
  `update_pipeline` keeps the saved header when none is given.
- **Publish directory for a new run**
  - `create_run` now proposes a publish directory per run environment
    (`proposed_publish_directory`: the environment's declared default, else a
    `publish` folder inside the proposed execution directory) and its next
    steps ask the agent to confirm it with the user before saving it with
    `update_run(publish_dir=...)`. An optional `publish_dir` saves a confirmed
    path on the new run right away, so final results are kept outside the
    work folder that cleanup removes.
- **`preflight_run` warns about empty process forms**: a new
  `process_forms` check names each per process form that has no value in
  any field, or that the run never saved, and warns when the run has no
  process options at all while the pipeline defines forms. It warns rather
  than fails, since a process may rightly run on its built in defaults. A
  required path input whose default is a placeholder such as `NO_FILE` now
  fails `empty_inputs` until it is given a real path.
- **Terminate a stale or hung run**
  - `terminate_run(run_id, confirm_terminate)` stops a run's scheduler jobs
    and marks it Terminated, only when `confirm_terminate` is `True`. A run
    the platform still shows as running no longer blocks a relaunch until
    a person steps in. When the server cannot confirm the job stopped, it
    refuses and the tool returns its reason. After a kill, start a new
    attempt rather than resuming, since a resumed run can reuse stale task
    exit files.
- **Update and delete metadata fields**
  - `update_metadata_field(field_id, update_data)` changes only the given
    settings of a field, such as its label or enum. Keys outside the
    server's field update schema (for example `active`, `collectionID` or
    `perms`) and an empty update are refused before anything is sent.
    The tool reads the field first and sends back the current value of the
    boolean flags (`required`, `unique`, `hidden`, `deprecated` and the
    rest) that the server resets to false when an update leaves them out,
    so changing an enum no longer makes a required field optional.
    `ontology` is passed through untouched.
  - `delete_metadata_field(field_id, confirm_delete)` deletes a field
    definition only when `confirm_delete` is `True`. Records keep the
    values they already store under that field.
- **Build pipelines that use another pipeline as a module**
  - `create_pipeline_config`, `create_pipeline` and `update_pipeline` take
    `modules`, each `{"key", "pipeline_id", "name"?, "x"?, "y"?}`. A
    connection names a module node by its key and picks a module port by
    0-based slot or name with `output` and `input`, type checked like a
    process port.
  - `get_pipeline_ports(pipeline_id)` lists a pipeline's inputs and outputs
    as a module, each with its slot, name, file type and qualifier, so a
    pipeline can be checked before it is used as a module. It writes
    nothing.
  - `get_pipeline` returns `graph`, its graph as the processes, modules,
    inputs, outputs and connections arguments the save tools take, so an
    edited copy can be passed straight back to `update_pipeline`.
  - A module that is, or holds, the pipeline being saved or any revision of
    it is refused, and modules nest at most five deep. Requires
    `viafoundry_sdk` 1.4.0.
- **Switch a run's intermediate file cleanup off**
  - `update_run` takes `cleanup_enabled`. `False` keeps every intermediate
    file of the run, so results that live only in its work folder are not
    deleted after the run ends. `True` switches cleanup back on with the
    saved delay, or with `cleanup_delay_hours` when given. `False` together
    with `cleanup_delay_hours` is refused before anything is sent.

### Changed
- **Data sourcing tips for agents**: the `create_dataset_from_accessions`
  description and the `get_started` analysis recipe now point agents to the
  ENA filereport API for run accessions and FASTQ links and to the Europe
  PMC REST API for papers, and warn that NCBI web pages (PMC, GEO) return a
  captcha to automated clients. No behaviour change.
- **`create_run` saves the default process forms**: a new run of a
  Foundry pipeline now gets its per process forms (and the pipeline form)
  filled with the pipeline's defaults, the same values the Run page fills
  for a new run, so the forms no longer open blank. Forms and fields the
  run already holds are kept as they are; only missing ones are added. A
  form the Run page computes from other fields (an array row with an
  autoform rule) is left for the Run page to fill and is named in
  `process_option_defaults.left_to_run_page`. External pipelines are left
  alone. If the save is refused, the run is still returned with
  `process_option_defaults_error`.
- **`plan_run` falls back to pipeline defaults**: a pipeline with no
  successful run you can see used to get an empty plan. It now gets one
  built from the pipeline's input definitions and their defaults, read
  through the most recent run of the pipeline in any state, with the same
  hiding of reference paths and step switches. The new `source` field reads
  `pipeline_defaults` (or `example_run` for a plan copied from a run), and
  the summary says plainly the values are defaults, not an example run.
  Such a plan never suggests `duplicate_run`. The empty plan remains only
  when no run of the pipeline is visible at all, and then points at
  `create_run`, which lists the definitions.
- **`update_run(process_options=...)` now merges instead of replacing**
  (behaviour change). The save endpoint replaces a run's whole set of
  process forms, so sending one form, or one form with only some fields,
  used to empty every form and field left out. The tool now reads the
  saved forms first and merges the given ones into them: given fields
  overwrite, a given spreadsheet column replaces that column whole, and
  saved fields and forms left out are kept. Spreadsheet columns must still
  be equal length after the merge. If the saved forms cannot be read, the
  save is refused. The reply names the forms merged and the saved forms
  kept. Pass `replace_process_options=True` to send the set as given and
  remove the forms left out on purpose.
- **`create_run` returns compact input definitions by default**
  - Each input now carries only its name, required, default and type (and
    section for external pipelines); pass `full_definitions=True` to
    `create_run` or `list_run_environments` for descriptions and options.
  - `get_run_details` takes `fields` to return only some top level keys of
    the full run object instead of the whole of it.
- **`get_run_log` shows failed tasks first**
  - `get_run_log` now starts with the run's failed tasks when its trace
    has any: each task's name, exit code, work directory and the last 20
    lines of its error output, taken from the error block Nextflow writes
    for that task. At most 5 tasks are listed and the reply says how many
    more were cut. The log tail follows unchanged, and a run with no trace
    or no failed task gets the same reply as before.
- **`list_all_processes` searches and pages, and its default output changed**
  - New `search` (case-insensitive, over name and summary), `limit` (default
    50, max 500) and `offset`. A bare call now returns the first 50
    processes instead of every one, so an install with thousands of
    processes no longer floods the context.
  - Each process appears once (the server repeated a process once per
    matching group membership), as a compact `{id, name, summary}` row,
    with `total`, `returned`, `offset` and a next page hint.
- **An administrator can update another user's process**
  - `update_process` no longer refuses an administrator on ownership. The
    server already authorizes an admin to update any process and keeps its
    owner, so the tool now does the same and reports the owner as
    `updated_as_admin_for_owner_id`. Every port guard still applies. Any
    other user is refused as before.
- **Pipelines that use another pipeline as a module**
  - `get_pipeline` now reads a pipeline holding a module node (`param`
    `p<pipeline id>`) instead of returning `connections_error`. It lists
    those nodes in `modules`, names each module port by the module
    pipeline's own input or output node, and reports module inputs nothing
    feeds in `unconnected_inputs`.
  - `update_pipeline` now saves a pipeline that uses a module. Pass every
    module along with the rest of the graph; `get_pipeline`'s `graph` holds
    them all.
- **A failed workspace job's next step fits why it failed**
  - `next_step` on a `failed` job now depends on its failure reason. A
    command that never ran (its session failed to start, its workspace was
    destroyed, the server refused to start it, or it was cancelled) is no
    longer told to fix the command. A command whose session ended before it
    saved a result is told it may have partly run, and a timed out one is
    told to raise `wall_minutes`. Any other reason keeps the general step.
- **A failed workspace job says why in its status**
  - `workspace_job_status` on a `failed` job now returns the server's
    `failure` (its reason and exit code) and, when the job's result can be
    read, `exit_code` and `stderr_tail`, the last 2 KiB of its standard
    error. It also returns `next_step`, which says to fix the command and
    submit it again under a new `submission_key`. When the result cannot be
    read, the failure reason is returned alone.
- **Large result files stay out of the conversation**
  - `download_file` in `auto` mode (the default) now returns a file inline
    only up to 48KB; a larger file comes back as the signed link. The link
    answer starts with `"action": "fetch_in_sandbox"`, carries `file_size`
    and tells the model to run `download_command` in its code sandbox rather
    than ask for the file inline, when the link expires, and that calling
    again gives a new link. `delivery="inline"` still returns up to 5MB.
    When a server issues no link, the hint now points at `delivery="inline"`.
  - `load_file` no longer reads the whole file through the SDK. It streams
    the file and pages it: `offset` (default 0), `limit` (default 200, at
    most 2000) and `columns` select the rows and columns, and `.gz` files are
    read too. The answer lists `columns` once and `rows` as arrays, with
    `offset`, `returned`, `has_more` and `next_offset`, and stops near 80,000
    characters with `truncated` set. `format="records"` keeps one object per
    row under `data`, also paged. Reading stops with an error that points
    at `download_file(delivery='url')` once 64MB after decompression would
    have to be read, or a line is longer than 1MB, so a small `.gz` that
    expands without bound or a huge offset cannot exhaust the server. The
    separator defaults to a comma for
    `.csv` and a tab otherwise. A file that is not a table is returned as
    text up to 64KB and refused above that, with a hint to use
    `download_file(delivery='url')`.
  - `list_files` with a `process_name` that names no process now lists the
    files under the top level folder of that name. When neither matches,
    the error lists the process names and folders and suggests
    `list_results(run_id)`.

### Added
- **Workspace commands that run in a session**
  - `workspace_run` reads the answer a server gives when a run environment
    runs short commands in one session per workspace. Such a command comes
    back with status `routed`, its `lane` (`session` when a live session
    takes it, `wait_for_session` while one starts), the server's `reason`, and
    `session_requested_at` (null when it waits for the next session), instead
    of `uncertain`. A command that got its own job still reads `submitted`,
    and now carries `lane` and `reason` when the server sends them.
- **Say which host the claude.ai code sandbox must allow**
  - The `download_file` link answer carries `if_download_blocked`, naming
    the Foundry host from the link: if the sandbox refuses the download
    (HTTP 403 from a proxy, connection rejected), Claude tells the user to
    add that host under claude.ai Settings, Capabilities, allowed domains
    (or ask an org admin), then start a new chat, rather than retrying or
    asking for the file inline. Until the host is allowed, the hint tells
    Claude to read a table a page at a time with `load_file` (`offset`,
    `limit`, `columns`, following `next_offset` while `has_more`), which
    works without the sandbox reaching the host.
  - `get_started` adds a `next_steps` line with the same reminder, naming
    the configured Foundry host when a client can be built and using
    generic wording otherwise. The results recipe points at
    `if_download_blocked`.
- **Ask `download_file` for a link at any size**
  - `download_file` takes an optional `delivery`: `auto` (the default, and
    the behaviour so far: inline base64 up to 5MB, a link above), `url` (a
    short lived link with a ready curl command at any size, and no body is
    read first) or `inline` (the bytes, refused with a hint above 5MB). An
    unknown value is refused before any call. A code sandbox should pass
    `url`, because a client that truncates long tool results corrupts inline
    base64 well under 5MB.
- **Workspace job results**
  - `get_job_result` reads a finished workspace job's result: the
    `figure.png` it wrote to `outputs/<submission_key>/`, returned as an image,
    its `values.csv` capped at 500 rows, its `provenance.json` blocks, its exit
    code and the end of its standard output and error. A file that is missing,
    too large or malformed is listed in `unavailable`. Read only; it needs a
    Foundry Connect server with the job result route.
- **Chains of workspace steps**
  - `get_started` has a fourth recipe, `chain_workspace_steps` (topic
    "chain"): when no step needs a person's decision, a chain of steps runs as
    one workspace job, a script under `set -e` whose gate steps end with
    `exit 1`. Agents offer it before asking a user to keep a session open, and
    say the trade-off: every step gets the largest step's resources, and nobody
    reviews a result between steps.
- **Run advanced settings**
  - `get_run_advanced_settings` reads a run's container (docker, singularity
    or off, with image and run options), its executor settings for all
    processes (queue, memory, cpu, time, cluster options) and its per process
    overrides, and says whether the run can still be edited. It writes nothing.
  - `update_run_advanced_settings` takes `confirm_update` and changes them in
    place on the run. Only the values given change: exec_all and each
    process_exec row merge onto the saved ones, null removes an override, and
    a container change always sends both the Docker and Singularity switches.
    It refuses a run that has been launched, and returns the settings before
    the save and as read back after it. Checked live on run 12388, a duplicate
    of run 12366.
- **Build pipelines from processes**
  - `get_pipeline` reads a pipeline's fields and its graph as the editor saves
    it, and spells out every connection by process, port name and slot.
  - `create_pipeline_config` previews a new pipeline from processes, pipeline
    inputs and outputs, and connections between them. Each connection is type
    checked (file type must match; a value connects only to a value), a refusal
    names the node by the caller's key, and process inputs nothing feeds are
    listed. It writes nothing.
  - `create_pipeline` takes the same arguments plus `confirm_create`, rebuilds
    and rechecks the graph, and creates a new private pipeline. It never saves
    over an existing one.
  - `list_pipeline_revisions` lists every revision of a pipeline. Each
    revision has its own pipeline id (1545 is v1.0.3, 1776 is v1.0.4).
  - `update_pipeline` takes the same graph arguments plus `confirm_update`
    and saves the rebuilt graph over an existing pipeline in place, keeping
    its other fields. It refuses a pipeline that is public or group shared,
    pinned, or not editable by the signed in account, because a save changes
    it under every run that uses it. It returns the previous edges too.
  - Needs viafoundry_sdk 1.3.0 (`client.pipelines`).
- **Workspaces: run code in a container on a run environment**
  - `workspace_list` and `workspace_create` list and create your workspaces on
    a run environment that has container execution turned on.
  - `workspace_run` runs a command as a job. It returns a `submission_key`;
    calling again with that key reads or retries the same job, and a new key
    starts a new job. Every retry inside one call sends the same key, so a lost
    answer never starts a second job. A job is reported as not submitted only
    when the server refuses it with a 4xx. When the answer is lost on every
    try (a gateway error, no connection, an answer that cannot be read or a
    redirect to an unusable address), a later try is refused with no outcome
    after an earlier one was lost, or the server answers with an outcome this
    client does not know, the call reports the job as `uncertain` with its
    key, so the client can read it back or retry with the same key. A key you
    pass is checked before any request, and a command over 32 KiB is refused
    locally.
  - When the run environment needs a person's approval, `workspace_run` and
    `workspace_job_status` return an `approve_at` link. A person approves in a
    signed in Foundry Connect session; no tool can approve or reject a job.
  - `workspace_job_status` reads a job by its key and `workspace_cancel` stops
    a queued or running one.
  - Refusals (a cap reached, a rejected or expired request, a key reused with a
    different job, a job that cannot be cancelled) are raised as MCP errors
    with the server's `reason` and a sentence saying what to do. A 401 or 403
    says to check the client's token, a lost connection in any workspace tool
    is a clear error (after a `workspace_create` one, check `workspace_list`
    before trying again), and a hostname that is not a full URL is named as
    the problem.
  - A refused `workspace_run` or `workspace_create` now says what kind of
    refusal it was, when the server sends it: `category` (a used up limit is
    `quota` with HTTP 429, a request over a limit is `ceiling` with HTTP 422,
    a folder that is not allowed is `mount_policy` with the `mount` index),
    `retryable`, and the limit's `limit` and `current` figures. A quota or
    ceiling refusal adds a `next_step` sentence (wait and call again, remove
    files or workspaces you no longer need, or ask for less), and a storage
    refusal names disk use in bytes. A refusal from an older server without
    these fields reads as before.
- **Pipelines and processes from git**
  - `connect_pipeline_repository`, `get_pipeline_repository` and
    `export_pipeline_revision` connect a pipeline to a git repository and
    export it, with every process and module it uses, each under its own tag.
  - `check_pipeline_import` reports what importing a pipeline folder would do
    (one status per process, module and the pipeline, and whether it can be
    applied). `import_pipeline_from_repository` imports the revision that was
    checked. `list_pipeline_menu_groups` lists the groups a pipeline can go in.
  - `check_process_import` lists the processes a repository publishes, or
    resolves one revision with its contract and consent text.
    `import_process_from_repository` imports it as a new process, only with
    `confirm_import=True` and the commit id the check reported.
  - Refusals from these tools are raised as MCP errors, so a refused import or
    export never reads as a success.
- **Listing datasets**
  - `list_datasets(scope=...)` lists the datasets you own (`mine`, the
    default), those shared with you or your groups (`shared`), public ones
    (`public`), or all you can read (`all`), with an optional name search and
    paging. Each row gives the dataset id, name, owner, file count, canvas
    ids, dates and tags, so a dataset can be picked as a run's reads input.
    `search_datasets` now says it searches the files inside one dataset.
- **Starting a run from scratch**
  - `list_projects`, `create_project` and `list_pipelines` find or create where a
    run lives and which pipeline it runs.
  - `create_run(pipeline_id, project_id, name)` creates an unlaunched run and
    returns its form, the run environments you can launch on, and a proposed
    execution directory for each (the environment's declared default, else
    `/home/<login>/foundry-connect-runs/<run name>`).
  - `list_run_environments(run_id)` shows the same for an existing run.
  - `update_run` can now set the run environment, launch and publish
    directories, and the run name, and sends only the fields you give it.
    `preflight_run` reports a missing run environment or execution directory
    before launch.
- **Task resources for a run**
  - `update_run(exec_settings=...)` sets the queue, memory, cpu, time and
    scheduler options every task asks for (`globalExec`) and per process
    overrides (`processExec`), in the shape `get_run_details(verbose=True)`
    reports, so settings copied from a run that worked can be saved as is.
  - `update_run(singularity_options=...)` sets the Singularity run options,
    for example extra `-B` binds, and keeps the run's image.
  - `preflight_run` warns (`executor_resources`) when tasks go to a batch
    scheduler such as LSF or Slurm and neither the run nor its environment
    sets memory, since the scheduler's site default can kill large tasks.
- **Public accessions to a sample dataset**
  - `create_dataset_from_accessions(name, accessions, canvas_id="", dry_run=False)`
    turns GEO (GSE, GSM), SRA/ENA/DDBJ (SRP, ERP, DRP, PRJNA, PRJEB, SRX,
    ERX, SRR, ERR, DRR, SAMN, SAMEA) and ArrayExpress (E-MTAB) accessions
    into a sample dataset whose records the run downloads from SRA. Runs are
    resolved through ENA (GEO via NCBI eutils, ArrayExpress via BioStudies)
    and grouped by sample, with the layout from ENA and the total raw size.
    Anything that cannot be resolved is listed with its reason, and mixed
    layouts or non RNA libraries come back as warnings. `dry_run=True`
    returns the plan and writes nothing. The result names the dataset's
    `layout` and the `mate` value the run must carry, and
    `peak_inputs_bytes_estimate` (6x the raw size, measured on a staging run)
    for budgeting storage, since the download writes uncompressed fastq first.
  - `preflight_run` fails (`layout`) when the attached dataset's layout
    disagrees with the run's `mate` input, or mixes layouts.
  - `update_run(cleanup_delay_hours=...)` turns on the cleanup of a run's
    intermediate files and sets how many hours after the run ends it happens.

### Fixed
- `update_pipeline` no longer drops node settings. A caller who sends
  `get_pipeline`'s keys without `settings` now keeps the saved settings of each
  node with the same key and kind, instead of losing them. A `g-N` key is now
  used as the node's key in `create_pipeline_config`, `create_pipeline` and
  `update_pipeline`, and unchanged connections keep their saved edge text. An
  update refuses a saved key that cannot be reused, with a message that says to
  use a new label. Needs `viafoundry_sdk` 1.5.0.
- `update_pipeline` now gives labelled nodes new numbers on every update,
  where it used to number them from g-1 each time. This includes resending the
  labels used to create the pipeline. Saved options of existing runs may no
  longer apply, so use the keys from `get_pipeline` for saved nodes. Removing
  or emptying only `publish` on an output from `get_pipeline` no longer clears
  the report type. To clear it, also remove `pubWeb` and still send `settings`.
- Per process form defaults now match the Run page: a field's `defVal` wins
  over `defaultVal`, and when a form lists a field twice the first one wins.
  `create_run`'s default process forms, `diff_run_defaults` and `plan_run`'s
  pipeline default fallback all read defaults this way.
- `get_run` and `watch_run` no longer report a finished run as still
  running until the next periodic status check. Both now show when the
  status was last checked, the Nextflow exit status and the first error
  line (`status_check`, empty fields left out). When an active run already
  has an exit status, or its last check is more than 30 minutes old (two of
  the server's default 15 minute polls), they ask the server to sync the
  run once and report the refreshed status with `status_refreshed`. They
  never wait or retry; a failed sync is reported in `status_refresh_error`
  and the earlier status is kept.
- `preflight_run` no longer warns "No genome build is set" on a pipeline
  that takes no genome build. The warning now fires only when the
  pipeline's input definitions name a genome build input and the run
  leaves it empty with no pipeline default, and it names that input. When
  the definitions cannot be read, only a genome build the run saved is
  judged.
- An empty dataset or collection id in a run input is now always null. The
  server reports an unset `vmetaCollectionId` or `collectionId` as `""` on
  some runs and `null` on a duplicated one, so a copy did not compare equal
  to its source. `get_run_details(verbose=True)`, the run form from
  `create_run` and `list_run_environments`, and the inputs `update_run` sends now turn `""` into
  `null`. Ids that are set are left untouched.
- `create_dataset_from_accessions` timed out over a connector on a list of
  about 20 runs or GEO samples, because it asked ENA (and NCBI, for a GSM)
  once per accession. Runs and experiments now go to the ENA portal search
  in batches of 200, one accession type per call, and GEO series and samples
  to one esearch and one esummary per 100. A run or sample a batch does not
  return is still listed in `unresolved` with its reason, and a batch ENA
  refuses is retried one accession at a time so only the bad one is
  reported. Measured live: 200 runs plan in under a second, 20 GEO samples
  in about two.
- `download_file` failed for files larger than about 15MB, because the whole
  file came back base64 encoded in one tool result. A file up to 5MB still
  comes back inline. A larger one now comes back as `download_url` with a
  ready `download_command` (curl) that saves it to disk, and the server stops
  reading it after 5MB instead of holding the whole file in memory.
- `list_pipelines` returned nothing for a user who owns no pipelines. It now
  asks for released, your own and shared pipelines one view at a time and
  merges them, since the server narrows a combined filter to their overlap.
- `create_run` and `list_run_environments` now list the pipeline's inputs in
  `input_definitions` (name, type, required, default, description, options),
  required ones first. A fresh run has no saved inputs, so the form used to
  show none.
- `create_project` now reports the project's name instead of `None`.
- `update_run` no longer refuses a call that leaves out `permission`. It
  keeps the run's saved permission and group, so a client changing only the
  inputs or the environment does not have to look them up first.
- `update_run(exec_settings=...)` now accepts the `processExec` key of a
  process inside a module (`procGnum-<n>p<module>`, as
  `get_run_details(verbose=True)` reports it). It used to refuse every
  process that a pipeline pulls in through a module.
- A refused or failed `update_run` now comes back as an MCP error
  (`isError`), so a client can no longer read a save that did not happen as
  a success. The text is the same `{"error": ...}` JSON as before.
- `workspace_job_status` now documents the `refused` status and the job's
  `refusal` field: an approved job the server refused to start (storage
  quota, a mount outside the allowed data roots) reads `refused` with the
  refusal code, instead of `starting`. A resubmit with the same
  `submission_key` retries it.
- `preflight_run` no longer fails an input set to `NA`, the value
  `update_run` asks for on an input the run does not use. Such inputs are
  listed in an `unused_inputs` warning so a person can confirm them. `NA`
  still fails on an input the pipeline requires with no default, and blanks
  and the other placeholders (`NO_FILE`, `None`, `null`) fail as before.

- **A missing record reads as missing**: tools now pass on the server's own
  message when something is not found, for example a collection id that no
  longer exists, instead of a generic not found text that looked like a wrong
  route. Needs `viafoundry_sdk` 1.4.1.

## [1.3.0] - 2026-09-30

### Added
- **Updating metadata records**
  - `update_metadata_record(canvas_id, collection_name, data_id, update_data)`
    changes fields on an existing record. Only the keys you send change, so
    filling in one column leaves the rest of the record as it was.
  - `update_metadata_records(canvas_id, collection_name, updates)` does the same
    for many records at once, such as setting a group on every sample in a
    dataset. Every row is checked before anything is written, so one bad row
    means nothing changes. After that, each record gets its own result, and one
    failure does not stop the rest.
  - Both refuse the keys that identify a record or control access to it
    (`_id`, `owner`, `perms`, `DID`), and both are writes: assistants should
    show the changes and ask before calling them.

- **Watching a run, and honest logs (Phase 4)**
  - `watch_run(run_id)` reports how far a run has actually got — steps done,
    which step is running now, which failed and with what exit code — instead of
    a single status word. It reads Nextflow's task trace, which is the only
    place that detail exists.
  - `get_run_log` no longer tells you to "try again shortly" for a run whose
    logs are gone. Finished runs whose directory has been cleaned up now say so
    plainly and point at what still works, instead of implying the logs are on
    their way.

- **Results and apps (Phase 3)** — what a finished run actually found, instead
  of a list of files:
  - `summarize_results(run_id)` reports the significant genes per comparison,
    the strongest movers each way, and an alignment/QC verdict. An RNA-seq run
    produces five parallel DESeq2 outputs, so it also reports where the
    quantifiers agree — on the reference run that is three genes found by all
    five. It reads only the small result tables, never the multi-megabyte HTML
    reports, and treats "no genes were significant" as a result rather than an
    error.
  - `list_results(run_id)` groups a run's outputs by what they are —
    differential expression, quality control, quantification, alignments —
    with readable sizes, hiding and counting intermediates.
  - `suggest_apps(run_id)` recommends which viewer to open results in (GSEA
    Explorer, Cellxgene, IGV), matching against the apps actually installed so
    it never points at one that is missing.
- **Getting data in, and pre-flight (Phase 2)** — the steps between "I have
  fastqs" and a correctly-configured run:
  - `preflight_run(run_id)` checks a run for the mistakes that waste cluster
    time *before* it launches: a sample dataset with no files, a design-file
    path that does not exist, sheet sample names that do not match the dataset
    (in both directions), groups without replicates, empty inputs. Every
    finding carries a plain-language fix. Live on staging it correctly passes
    healthy runs and flags a real example run whose dataset is missing and
    whose two design files point at paths that are gone.
  - `prepare_samples(name, files)` builds a sample dataset from a list of fastq
    paths in one call, pairing R1/R2 automatically across the conventions that
    occur in practice, and refusing to silently drop a file whose name
    collapses to another sample's.
  - `make_sample_sheet(run_id, groups, comparisons)` authors the
    experimental-design sheets and places them where the run expects them,
    refusing a group without replicates or a comparison naming an unknown
    group.
- **Guided discovery and launch (Phase 1)** — a scientist who states a *goal*
  instead of naming a pipeline is now guided all the way to launch:
  - `recommend_pipeline(goal)` matches plain-language goals to pipelines and
    explains why, understanding assay language the catalog never spells out
    (chromatin accessibility → ATAC-seq, SNPs → variant calling). It returns the
    most recent successful run to clone, and returns *nothing* rather than
    guessing when no pipeline plausibly fits.
  - `plan_run(pipeline_id)` reduces a pipeline to at most 8 answerable
    decisions with plain-language labels, hiding the reference/index paths and
    process-option groups that make up the bulk of its inputs (live: 70 inputs
    and 61 option groups on RNA-seq become 8 questions). It states what it
    withheld rather than dropping it silently.
  - `list_featured_pipelines()` exposes the admin-curated catalog as the
    starting point for discovery, instead of the full process list.
  - `get_started()` returns the tool chain for the three journeys people arrive
    with: starting an analysis, diagnosing a failure, finding results.

- **Better failure diagnosis from chat** — `get_run_log` now returns the log
  that actually carries the failure. On real cluster (LSF) runs the backend
  returns no `.command.*` files and `err.log` is a fixed 42-byte job-starter
  stub, which the previous ordering handed back as "the most relevant log".
  Substantive logs (`log.txt`, `.nextflow.log`) now outrank near-empty stubs.
- Run-execution tools: `get_run_details`, `create_vmeta_dataset`, `duplicate_run`,
  `update_run`, `initiate_run` — enables duplicating and launching runs via MCP
  (previously runs were read-only). `update_run` enforces the `permission`+`groupId`
  requirement, rejects empty-string input values, and checks equal-length
  spreadsheet arrays.
- **OAuth Bearer token support** - Accept `Authorization: Bearer` credentials and emit `WWW-Authenticate` for OAuth discovery.
- **Chat-friendly run journey (Phase 0)** — `get_run_log` surfaces execution
  logs (`.command.err`/Nextflow tail) so failed runs are diagnosable from chat;
  `get_run` now returns a plain-language `status_display` + `next_steps`;
  `get_run_details` returns a compact summary by default (`verbose=True` for the
  full editable config); all use a shared `{summary, next_steps, data}` envelope.
  The compact summary carries the run's own name and a plain-text description
  (stored HTML stripped), keeps each sample input's `vmetaCollectionId` so
  samples can be re-pointed, and handles the dict-shaped `inputs` that external
  (nf-core/Nextflow) pipelines return instead of a list.

### Fixed
- **`update_process` no longer recreates every process port.** Each call used
  to delete and re-add every input and output port, even for a script-only
  edit, so every port got a new id and output ports lost their publish pattern.
  Ports are now matched to the stored ones by id, or else by display name, and
  updated in place. Only new ports are added, and only ports left out of a side
  you send are removed. Leave `inputParameters` or `outputParameters` out to
  keep that side as it is. Emptying a side needs `removeAllInputParameters` or
  `removeAllOutputParameters`. The result reports which ports were kept,
  updated, added and removed, and a refused port change sends nothing. Needs
  viafoundry_sdk 1.1.0, and the tool refuses to update with an older SDK.
- `list_runs` no longer advertises `pipelineId` as a sort field. The backend
  excludes it from its own whitelist, so any model that followed the tool
  contract got a hard 400; it is now aliased to `pipelineName`.

## [1.2.2] - 2026-03-06

### Added

- **`update_process`** - New tool to update an existing process with ownership guardrails to prevent cross-user modifications

### Changed

- **`remove_none` utility** - Extracted shared `remove_none` helper from `create_process` and `update_process` into `utils.py`
- **User identity endpoint** - Use correct `api/auth/v1/user` endpoint for resolving current user identity

## [1.2.1] - 2026-02-10

### Fixed

- **421 "Invalid Host header" behind reverse proxy** - Disabled MCP SDK DNS rebinding protection (`TransportSecuritySettings(enable_dns_rebinding_protection=False)`) which rejected non-localhost `Host` headers forwarded by Apache (`ProxyPreserveHost On`) and nginx. Auth is already handled by `CredentialsMiddleware`. See [python-sdk#1798](https://github.com/modelcontextprotocol/python-sdk/issues/1798).
- **Uvicorn access log showing proxy IP instead of real client IP** - Enabled `proxy_headers=True` and `forwarded_allow_ips="*"` in uvicorn so access logs resolve the real client IP from `X-Forwarded-For` instead of the Docker-internal proxy address (e.g. `10.99.0.1`).

## [1.2.0] - 2026-02-05

### Fixed

- **`duplicate_process`** - Removed unsupported `new_name` parameter to match SDK
- **`search_datasets`** - Changed to `dataset_id` and `filter_data` parameters (was `query`/`collection_id`)
- **`search_collections`** - Changed to `filter_data` parameter (was `query`)
- **`search_canvas`** - Changed to `filter_data` parameter (was `query`)
- **`search_metadata_fields`** - Changed to `filter_data` parameter (was `query`)
- **`search_metadata_records`** - Added required `canvas_id` and `collection_name` parameters
- **`create_collection`** - Now passes `collection_data` dict directly to SDK
- **`add_files_to_dataset`** - Changed to `file_data` dict (was `file_ids` list)
- **`create_metadata_record`** - Added `canvas_id`, `collection_name`, `data_entry` parameters
- **`get_metadata_record`** - Added `canvas_id`, `collection_name`, `data_id` parameters

### Changed

- **`upload_file`** - Now accepts base64-encoded content instead of local file path; `remote_dir` is now required
- **`download_file`** - Now returns base64-encoded content instead of saving to local filesystem

These changes enable file upload/download to work correctly when MCP server runs in Docker or remotely.

### Added

- **File size limit** - 200MB limit for upload/download with informative error messages
- **Request timeout** - 20s connect, 300s read timeout to prevent hanging
- **Path traversal protection** - Security validation with logging for upload file names
- **Enhanced error responses** - Detailed diagnostics including status code, reason, and response text
- **Route path validation** - Check for missing/empty routePath before download attempts

## [1.1.1] - 2026-01-30

### Changed

- **BREAKING: Renamed `filter_process_parameters` to `get_process_parameters`**
  - Aligns with SDK method rename from `filter_parameters` to `get_parameters`
  - Now calls `process.get_parameters(name=, qualifier=, fileType=, id_=)` directly

### Removed

- **Removed `get_pipeline_parameters` tool** - This tool was removed from the ViaFoundry SDK

### Fixed

- **Documentation: Added missing Run Management tools to README**
  - Added `list_runs` and `get_run` tools that were missing from documentation
  - Updated total tool count from 42 to 41

## [1.1.0] - 2025-12-08

### Changed

- **BREAKING: Removed STDIO server** - Simplified to HTTP-only architecture
  - Deleted `server.py` (STDIO transport)
  - Renamed `viafoundry-mcp-http` command to `viafoundry-mcp`
  - HTTP server is now the only transport method

### Improved

- **Code consistency** - All tool handlers now use `serialize_response()` utility
  - Better handling of nested Pydantic models
  - Protection against circular references
  - Consistent JSON serialization across all 42 tools

### Migration

If upgrading from 1.0.x:

- The `viafoundry-mcp-http` command is now just `viafoundry-mcp`
- STDIO transport is no longer supported
- HTTP configuration in `mcp.json` remains the same

## [1.0.1] - 2025-11-05

### Added

- **Major Expansion: 42 New Tools Across 4 Phases** (50 tools total):

  **Phase 1 - High-Impact Read Tools** (10 tools):
  - `get_process_revisions` - Get revision history for a specific process/pipeline
  - `list_process_parameters` - List all available parameters in ViaFoundry
  - `get_pipeline_parameters` - Get parameters for a specific pipeline by ID
  - `search_canvas` - Search for canvas visualizations in ViaFoundry
  - `get_canvas_details` - Get detailed information about a specific canvas
  - `search_metadata_fields` - Search for metadata field definitions
  - `get_collection_fields` - Get metadata fields for a specific collection
  - `search_metadata_records` - Search for metadata data records
  - `get_metadata_record` - Get a specific metadata record by ID
  - `get_all_report_paths` - Get all file paths for a specific report

  **Phase 2 - Workflow Enablers** (7 tools):
  - `duplicate_process` - Duplicate an existing process/pipeline
  - `filter_process_parameters` - Filter parameters by name, qualifier, file type, or ID
  - `add_files_to_dataset` - Add files to a dataset in a collection
  - `create_collection` - Create a new collection in the metadata system
  - `create_metadata_record` - Create a new metadata record in a collection
  - `get_field_details` - Get detailed information about a metadata field
  - `get_canvas_fields` - Get all fields associated with a canvas

  **Phase 3 - Advanced Management** (11 tools):
  - `create_process_config` - Create a process configuration
  - `create_process` - Create a new process/pipeline
  - `update_process` - Update an existing process/pipeline
  - `create_process_parameter` - Create a new process parameter
  - `update_process_parameter` - Update an existing process parameter
  - `create_canvas` - Create a new canvas visualization
  - `update_canvas` - Update an existing canvas
  - `create_metadata_field` - Create a new metadata field
  - `update_metadata_field` - Update an existing metadata field
  - `update_collection` - Update a collection
  - `update_metadata_record` - Update a metadata record

  **Phase 4 - Complete Coverage** (14 tools):
  - `delete_process` - Delete a process/pipeline
  - `delete_process_parameter` - Delete a process parameter
  - `delete_collection` - Delete a collection
  - `delete_canvas` - Delete a canvas
  - `delete_metadata_field` - Delete a metadata field
  - `delete_metadata_record` - Delete a metadata record
  - `create_menu_group` - Create a new menu group
  - `list_menu_groups` - List all menu groups
  - `update_menu_group` - Update a menu group
  - `get_menu_group_by_name` - Get menu group by name

### Fixed

- **SDK Method Call Corrections**:
  - Fixed menu group methods to use `process` module (not `metadata`)
  - Fixed parameter method names: `filter_parameters`, `create_parameter`, `update_parameter`, `delete_parameter`
  - Removed 2 non-existent tools: `collect_report_files`, `process_parameter`
  - All 50 tools now verified against ViaFoundry SDK

### Improved

- **Tool Count**: Expanded from 12 to 50 tools
- **Test Coverage**: Updated integration tests with 50-tool verification
- **Code Quality**: All SDK method calls verified and corrected

### Summary

This major release brings comprehensive ViaFoundry functionality to MCP:

- **CRUD Operations**: Full create, read, update, delete support for processes, metadata, and canvases
- **Workflow Management**: Tools for duplicating processes, managing parameters, and organizing data
- **Menu Groups**: Complete menu group management (create, list, update, get by name)
- **Data Management**: Dataset creation, file management, and metadata operations
- **Quality Assurance**: All tools verified against SDK, all tests passing (11/11)

**Tool Breakdown by Module**:

- Reports: 9 tools
- Process: 19 tools
- Metadata: 22 tools

**Total: 50 verified, working tools**

## [1.0.0] - 2025-11-04

### Added

- **Process/Pipeline Management Tools** (2 new tools):
  - `list_all_processes` - List all processes/pipelines in ViaFoundry
  - `get_process_details` - Get detailed information about a specific process by ID

- **Metadata & Dataset Search Tools** (3 new tools):
  - `search_datasets` - Search for dataset files in ViaFoundry metadata system
  - `search_collections` - Search for collections in ViaFoundry metadata system
  - `get_collection_details` - Get detailed information about a specific collection by ID

- **Interactive Setup**:
  - `viafoundry-mcp-setup` command for easy credential configuration
  - Interactive prompts when credentials are missing
  - Automatic .env file creation in recommended location

- **Test Suite**:
  - Unit tests for configuration management
  - Unit tests for client management
  - Integration tests for MCP tools
  - 11 test cases with pytest

### Changed

- **Code Reorganization**:
  - Renamed `mcp_server/` to `src/viafoundry_mcp/`
  - Split code into modular files: `server.py`, `client.py`, `config.py`
  - Created proper `test/` directory structure
  - Better separation of concerns

- **Documentation**:
  - Completely rewritten README with user-centric approach
  - Step-by-step IDE setup for Cursor, Claude Code, VSCode
  - Comprehensive troubleshooting section
  - Real-world example conversations

- **Tools**:
  - Expanded from 7 tools to 12 tools total
  - Categorized tools by function (Reports, Processes, Metadata)

### Summary

This release completes the ViaFoundry MCP implementation with:

- Full ViaFoundry API coverage (12 tools)
- Interactive credential management
- Modular, maintainable codebase
- Comprehensive test suite
- User-friendly documentation

## [0.1.0] - 2025-11-03

### Added

- Initial release of ViaFoundry MCP Server
- 7 MCP tools for ViaFoundry interaction:
  - fetch_report
  - list_processes
  - list_files
  - download_file
  - load_file
  - upload_file
  - get_report_dirs
- Automatic .env file detection from multiple locations
- Support for installation from GitHub
- UV package manager compatibility
- Comprehensive documentation (README, QUICKSTART, README-MCP)

### Changed

- **BREAKING**: Removed bundled viafoundry-sdk folder
  - SDK now installed automatically from PyPI
  - Cleaner package structure
  - Easier maintenance and updates

- **IMPROVED**: Simplified IDE configuration
  - No longer need to pass credentials in IDE config
  - Credentials automatically loaded from .env file
  - Multiple .env file locations supported:
    1. `~/.config/viafoundry-mcp/.env` (recommended)
    2. `mcp_server/.env` (development)
    3. `~/.viafoundry-mcp.env` (legacy)

### Fixed

- Environment variable loading from various working directories
- Package installation compatibility issues

### Security

- Credentials stored only in .env files (git-ignored)
- No credentials in configuration files
- Bearer token authentication with ViaFoundry

## Installation

### From GitHub

```bash
pip install git+https://github.com/viascientific/viafoundry-mcp.git
```

### From PyPI (Coming Soon)

```bash
pip install viafoundry-mcp
```

### Development

```bash
git clone https://github.com/viascientific/viafoundry-mcp.git
cd viafoundry-mcp
pip install -e .
```

## Migration Guide

### Upgrading from Pre-release

If you had the bundled SDK version:

1. **Remove old installation**:

   ```bash
   pip uninstall viafoundry-mcp viafoundry_sdk
   ```

2. **Install new version**:

   ```bash
   pip install git+https://github.com/viascientific/viafoundry-mcp.git
   ```

3. **Update IDE configuration** (simplified):

   ```json
   {
     "viafoundry": {
       "command": "viafoundry-mcp"
     }
   }
   ```

4. **Move credentials** (optional, for cleaner setup):
   ```bash
   mkdir -p ~/.config/viafoundry-mcp
   mv mcp_server/.env ~/.config/viafoundry-mcp/.env
   ```

## What Changed?

### Before (Complex Configuration)

```json
{
  "viafoundry": {
    "command": "viafoundry-mcp",
    "env": {
      "VIAFOUNDRY_HOSTNAME": "https://...",
      "VIAFOUNDRY_USERNAME": "...",
      "VIAFOUNDRY_PASSWORD": "..."
    }
  }
}
```

### After (Simple Configuration)

```json
{
  "viafoundry": {
    "command": "viafoundry-mcp"
  }
}
```

Credentials are now automatically loaded from your .env file!
