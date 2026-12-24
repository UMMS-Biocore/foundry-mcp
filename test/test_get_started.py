"""Tests for get_started — the recipe surface.

X1 in the plan was MCP `prompts`. FastMCP serves them and nginx cannot block
them (prompts/list is a JSON-RPC method inside the same POST body as
tools/list), but whether the claude.ai connector UI *renders* prompts to a user
is unconfirmed — and an unsurfaced recipe helps nobody. Tools are surfaced for
certain, so the recipes live in one.
"""
import json
from unittest.mock import MagicMock, patch

import pytest

from src.foundry_mcp import server


def _recipes(**kwargs):
    return json.loads(server.get_started(**kwargs))


class TestGetStarted:
    def test_needs_no_backend_call(self):
        """Guidance must work before credentials resolve — it is what the model
        reads to find out how to use everything else."""
        parsed = _recipes()
        assert parsed["data"]["recipes"]

    def test_covers_the_three_journeys_a_scientist_arrives_with(self):
        names = " ".join(r["name"].lower() for r in _recipes()["data"]["recipes"])
        assert "start" in names or "new analysis" in names
        assert "fail" in names or "wrong" in names
        assert "result" in names

    def test_the_starting_recipe_chains_discovery_through_to_launch(self):
        recipe = next(r for r in _recipes()["data"]["recipes"]
                      if r["id"] == "start_an_analysis")
        chained = " ".join(recipe["steps"])
        for tool in ("recommend_pipeline", "plan_run", "create_run", "update_run",
                     "preflight_run", "initiate_run", "duplicate_run"):
            assert tool in chained
        # A fresh run is the main path, so it works for someone with no earlier run;
        # copying an example's settings stays available after it.
        assert chained.index("recommend_pipeline") < chained.index("plan_run")
        assert chained.index("plan_run") < chained.index("create_run")
        assert chained.index("create_run") < chained.index("update_run")
        assert chained.index("update_run") < chained.index("preflight_run")
        assert chained.index("preflight_run") < chained.index("initiate_run")
        assert chained.index("initiate_run") < chained.index("duplicate_run")

    def test_the_failure_recipe_reaches_for_the_log(self):
        recipe = next(r for r in _recipes()["data"]["recipes"]
                      if r["id"] == "diagnose_a_failure")
        chained = " ".join(recipe["steps"])
        assert "get_run_log" in chained
        assert "get_run" in chained

    def test_the_results_recipe_leads_with_findings_not_a_file_list(self):
        recipe = next(r for r in _recipes()["data"]["recipes"]
                      if r["id"] == "find_my_results")
        chained = " ".join(recipe["steps"])
        assert "list_runs" in chained
        assert "summarize_results" in chained
        assert "suggest_apps" in chained
        # The findings must come before the file inventory.
        assert chained.index("summarize_results") < chained.index("list_results")

    def test_every_recipe_says_when_to_use_it(self):
        for recipe in _recipes()["data"]["recipes"]:
            assert recipe["when"]
            assert recipe["steps"]
            assert recipe["id"]

    def test_filters_to_one_recipe_by_topic(self):
        parsed = _recipes(topic="failed")
        ids = [r["id"] for r in parsed["data"]["recipes"]]
        assert ids == ["diagnose_a_failure"]

    def test_an_unknown_topic_falls_back_to_everything(self):
        parsed = _recipes(topic="quantum teleportation")
        assert len(parsed["data"]["recipes"]) == 9
        assert "all" in parsed["summary"].lower()

    def test_the_knowledge_topic_names_the_knowledge_base_tools(self):
        parsed = _recipes(topic="knowledge")
        assert [r["id"] for r in parsed["data"]["recipes"]] == ["answer_from_a_knowledge_base"]
        steps = " ".join(parsed["data"]["recipes"][0]["steps"])
        for tool in ("get_project", "get_study", "search_knowledge_base",
                     "list_knowledge_claims", "read_knowledge_source"):
            assert tool in steps
        assert "cite" in steps.lower()
        assert "untrusted_content" in steps

    def test_the_chain_recipe_runs_the_steps_as_one_job(self):
        parsed = _recipes(topic="chain")
        assert [r["id"] for r in parsed["data"]["recipes"]] == ["chain_workspace_steps"]
        recipe = parsed["data"]["recipes"][0]
        chained = " ".join(recipe["steps"])
        assert "set -e" in chained
        assert "exit 1" in chained
        assert "workspace_run" in chained
        assert "workspace_job_status" in chained
        # The trade-off is told, not hidden.
        assert "largest step" in chained
        assert "review" in chained

    @pytest.mark.parametrize("topic", ["write a skill", "save as a skill", "Edit a skill", "change_a_skill"])
    def test_the_skill_change_recipe_reads_before_it_writes(self, topic):
        parsed = _recipes(topic=topic)
        assert [r["id"] for r in parsed["data"]["recipes"]] == ["change_a_skill"]
        steps = " ".join(parsed["data"]["recipes"][0]["steps"])
        order = [steps.index(t) for t in ("skills_catalog(", "skills_browse(", "skill_read(", "skill_update(")]
        assert order == sorted(order)
        assert steps.rindex("skill_read(") > steps.index("skill_update(")
        for word in ("can_write", "base_commit", "skill_create", "change_id"):
            assert word in steps

    @pytest.mark.parametrize("topic", ["skill inclusion", "switch a skill off", "share a skill tree", "skill editors",
                                       "manage_skill_matching"])
    def test_get_started_covers_matching(self, topic):
        parsed = _recipes(topic=topic)
        assert [r["id"] for r in parsed["data"]["recipes"]] == ["manage_skill_matching"]
        steps = " ".join(parsed["data"]["recipes"][0]["steps"])
        for tool in ("skills_catalog", "skill_owners_list", "skill_tree_create", "skill_editor_add",
                     "skill_inclusion_list", "skill_set_inclusion", "skill_set_active", "skill_scopes_list"):
            assert tool in steps
        assert "never decides what the members of a group see" in steps
        assert "organization admin" in steps and "delegates" in steps

    def test_repeats_the_compute_guardrail(self):
        parsed = _recipes()
        blob = json.dumps(parsed)
        assert "HPC" in blob or "compute" in blob
        assert "confirm" in blob.lower()

    def test_uses_the_standard_envelope(self):
        assert list(_recipes()) == ["summary", "next_steps", "data"]


class TestSandboxAllowlistReminder:
    """get_started reminds the model that claude.ai's code sandbox reaches only
    allowlisted hosts, naming this server's Foundry host when it is known."""

    def _with_host(self, hostname):
        client = MagicMock()
        client.auth.hostname = hostname
        with patch.object(server, "get_client", return_value=client):
            return _recipes()

    def _reminder(self, parsed):
        lines = [s for s in parsed["next_steps"] if "allowed domains" in s]
        assert len(lines) == 1
        return lines[0]

    def test_names_the_configured_host(self):
        line = self._reminder(self._with_host("https://foundry.example.org/base"))
        assert "foundry.example.org" in line
        assert "/base" not in line
        assert "sandbox" in line
        assert "download_command" in line
        assert "Settings" in line and "Capabilities" in line
        assert "new chat" in line

    def test_falls_back_to_generic_wording_without_a_client(self):
        with patch.object(server, "get_client", side_effect=ValueError("no client")):
            parsed = _recipes()
        line = self._reminder(parsed)
        assert "Foundry Connect host" in line
        assert "no client" not in json.dumps(parsed)

    def test_falls_back_when_the_host_is_not_a_url(self):
        line = self._reminder(self._with_host(None))
        assert "Foundry Connect host" in line

    def test_results_recipe_points_at_the_blocked_download_hint(self):
        parsed = self._with_host("https://foundry.example.org")
        recipe = next(r for r in parsed["data"]["recipes"] if r["id"] == "find_my_results")
        assert "if_download_blocked" in " ".join(recipe["steps"])
