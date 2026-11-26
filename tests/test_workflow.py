import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app import demo, experiments
from app.providers import ProviderError, Registry
from app.store import Problem, Store
from app.workflow import Workbench, settings


class WorkbenchFixture(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "workbench.sqlite3"
        self.store = Store(self.path)
        self.workbench = Workbench(self.store, Registry(None))
        self.addCleanup(self.workbench.close)

    def project(self, **extra):
        question = demo.PRIME_QUESTION if extra.get("example") == "primes" else "Does the sequence have a bound?"
        return self.workbench.create({"title": "Finite mathematics fixture", "question": question,
                                      "lanes": 2, **extra}, inline=True)

class WorkflowTests(WorkbenchFixture):
    def test_demo_keeps_real_finite_observations_and_scripted_roles_distinct(self):
        self.workbench.seed()
        project = self.store.projects()[0]
        pid = project["id"]
        result = self.store.overview(pid)
        self.assertEqual(10, len(result["lanes"]))
        self.assertEqual("completed", result["rounds"][0]["state"])
        artifact = self.workbench.experiment(pid, result["experiments"][0]["id"])
        evidence = artifact["result"]["observation"]
        self.assertEqual([7, 11, 13], evidence["first_decrease"])
        self.assertEqual(1228, evidence["pairs"])
        self.assertEqual(1228, sum(row["count"] for row in evidence["distribution"]))
        self.assertEqual(experiments.digest(artifact["source"]), artifact["digest"])
        records = self.store.records(pid)
        self.assertTrue(any(r["provider"] == "python" and r["kind"] == "experiment" for r in records))
        self.assertTrue(any(r["provider"] == "python" and r["verification"] == "established" for r in records))
        self.assertTrue(all(r["provider"] == "demo" for r in records if r["kind"] == "review"))
        self.assertEqual(3, sum(d["state"] == "pending" for d in result["decisions"]))
        self.assertEqual(0, result["usage"]["calls"])

    def test_workflow_approval_split_terminate_resume_and_persistence(self):
        pid = self.project(example="primes", lanes=3)["id"]
        with self.assertRaisesRegex(Problem, "approved project"):
            self.workbench.start(pid, inline=True)
        self.workbench.approve(pid)
        self.workbench.start(pid, inline=True)
        first = self.store.overview(pid)
        with self.assertRaisesRegex(Problem, "pending"):
            self.workbench.start(pid, inline=True)
        for item in first["decisions"]:
            self.workbench.decision(pid, {"id": item["id"], "outcome": "reject" if item["action"] == "continue" else "approve",
                                          "note": "Synthetic fixture direction"})
        after = self.store.overview(pid)
        child = next(lane for lane in after["lanes"] if lane["parent"])
        self.assertEqual("Compare frequency by range", child["name"])
        self.assertTrue(any(lane["status"] == "terminated" for lane in after["lanes"]))
        self.assertTrue(any(d["state"] == "rejected" for d in after["decisions"]))
        with self.assertRaisesRegex(Problem, "resolved"):
            self.workbench.decision(pid, {"id": first["decisions"][0]["id"], "outcome": "approve"})
        self.workbench.stop(pid)
        self.assertEqual("stopped", self.store.overview(pid)["state"])
        self.workbench.resume(pid)
        self.workbench.start(pid, inline=True)
        restored = Store(self.path).overview(pid)
        self.assertEqual([2, 1], [r["number"] for r in restored["rounds"]])
        self.assertFalse(any(d["state"] == "pending" for d in restored["decisions"]))
        self.assertTrue(any(r["lane_id"] == child["id"] for r in self.store.records(pid, {"q": "normalized"})))

    def test_researcher_can_revise_plan_before_approval(self):
        proposed = self.project()
        lane = proposed["lanes"][0]
        self.workbench.decision(proposed["id"], {"lane": lane["id"], "action": "revise",
                                               "title": lane["name"], "objective": "Use exactly 100 terms."})
        updated = self.store.overview(proposed["id"])
        self.assertEqual("Use exactly 100 terms.", updated["lanes"][0]["objective"])
        self.assertEqual(lane["objective"], updated["decisions"][0]["details"]["previous_objective"])
        self.assertEqual("awaiting_approval", updated["state"])

    def test_merge_and_cross_project_constraints(self):
        first, second = self.project(), self.project()
        pid = first["id"]
        self.workbench.approve(pid)
        source, target = first["lanes"]
        with self.assertRaisesRegex(Problem, "Lane not found"):
            self.workbench.decision(pid, {"lane": source["id"], "action": "merge", "target": second["lanes"][0]["id"]})
        self.workbench.decision(pid, {"lane": source["id"], "action": "merge", "target": target["id"]})
        merged = self.store.overview(pid)["lanes"][0]
        self.assertEqual(("merged", target["id"]), (merged["status"], merged["merged_into"]))

    def test_duplicate_round_claim(self):
        pid = self.project()["id"]
        self.workbench.approve(pid)
        with patch.object(self.workbench.jobs, "submit") as submit, ThreadPoolExecutor(max_workers=2) as workers:
            runs = [workers.submit(self.workbench.start, pid) for _ in range(2)]
            self.assertEqual(1, sum(isinstance(run.exception(), Problem) for run in runs))
            self.assertEqual(1, submit.call_count)
        self.assertEqual(1, len(self.store.overview(pid)["rounds"]))

    def test_due_schedule_can_resume_and_runs_once(self):
        pid = self.project(auto=True, max_rounds=1)["id"]
        self.workbench.approve(pid)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE projects SET next_at=? WHERE id=?", (time.time() - 1, pid))
        self.workbench.timer.start()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            rounds = self.store.overview(pid)["rounds"]
            if rounds and rounds[0]["state"] == "completed":
                break
            time.sleep(.06)
        self.assertEqual(["completed"], [round["state"] for round in rounds])
        with self.assertRaisesRegex(Problem, "limit"):
            self.workbench.start(pid)

    def test_config_validation(self):
        with self.assertRaises(Problem):
            settings({"concurrency": True})
        with self.assertRaises(Problem):
            settings({"lanes": 9, "max_lanes": 8})
        with self.assertRaises(Problem):
            settings({"max_cost": float("inf")})

    def test_generated_artifact_is_digest_approved(self):
        project = self.project()
        pid = project["id"]
        self.workbench.approve(pid)
        job = self.workbench.start(pid, inline=True)
        source = "print(PARAMS['n'] ** 2)"
        self.workbench.save_code(project, project["lanes"][0], job["id"], {"source": source, "params": {"n": 8}})
        self.workbench.save_code(project, project["lanes"][0], job["id"], {"source": source, "params": {"n": 8}})
        [artifact] = self.store.overview(pid)["experiments"]
        self.assertEqual("awaiting_approval", artifact["state"])
        with self.assertRaisesRegex(Problem, "digest"):
            self.workbench.approve_experiment(pid, artifact["id"], {"digest": "different"})
        self.workbench.approve_experiment(pid, artifact["id"], {"digest": artifact["digest"]})
        self.assertEqual("approved", self.workbench.experiment(pid, artifact["id"])["state"])


class LiveRoutingTests(WorkbenchFixture):
    def test_live_role_comparison_and_persisted_provider_usage(self):
        model_path = Path(self.folder.name) / "models.json"
        model_path.write_text(json.dumps({"models": {"a": {"provider": "local", "model": "control"},
                                                     "b": {"provider": "local", "model": "comparison"}},
                                          "routes": {"lead": ["a"], "reasoning": ["a", "b"]}}), encoding="utf-8")
        registry = Registry(model_path)
        self.workbench.registry = self.workbench.agents.registry = registry

        def fixture(name, system, raw, cap, timeout):
            task = json.loads(raw)
            if task["stage"] == "planning":
                return json.dumps({"lanes": [{"name": "Symbolic", "objective": "Inspect parity."}]}), (24, 21)
            return json.dumps({"finding": "Independent synthetic test result."}), (24, 21)

        with patch.object(registry, "complete", side_effect=fixture), patch("app.agents.literature.lookup", return_value=([], [])):
            project = self.project(mode="live", lanes=1, max_calls=5)
            pid = project["id"]
            self.workbench.approve(pid)
            self.workbench.start(pid, inline=True)
        result = self.store.overview(pid)
        reasoning = self.store.records(pid, {"role": "reasoning"})
        self.assertEqual({"control", "comparison"}, {row["model"] for row in reasoning})
        self.assertTrue(all(row["status"] == "done" for row in reasoning))
        self.assertEqual(5, result["usage"]["calls"])
        self.assertEqual(120, result["usage"]["input_tokens"])
        self.assertTrue(any(row["status"] == "error" for row in self.store.records(pid)))

    def test_bounded_retry_and_unknown_price_limit(self):
        model_path = Path(self.folder.name) / "models.json"
        model_path.write_text('{"models":{"local":{"provider":"local","model":"test"}},"routes":{"lead":["local"]}}', encoding="utf-8")
        registry = Registry(model_path)
        self.workbench.registry = self.workbench.agents.registry = registry
        with patch.object(registry, "complete", side_effect=[ProviderError("Provider HTTP 429.", True),
                                                            ('{"lanes":[{"name":"A","objective":"Check."}]}', (1, 1))]):
            project = self.project(mode="live", lanes=1)
        self.assertEqual("awaiting_approval", project["state"])
        self.assertEqual(2, project["usage"]["calls"])
        with patch.object(registry, "complete") as api:
            capped = self.project(mode="live", lanes=1, max_cost=1)
        self.assertEqual("draft", capped["state"])
        api.assert_not_called()

