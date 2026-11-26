"""Project state machine and bounded parallel research rounds."""
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

from . import demo, experiments
from .agents import Agents, TASKS
from .store import Problem, decode, dump, now, uid

FINAL_LANES = {"merged", "terminated", "completed"}
ACTIONS = {"continue", "terminate", "merge", "split", "experiment", "literature", "escalate", "resources", "complete", "revise"}
LIMITS = {
    "lanes": (1, 10, 10), "max_lanes": (1, 100, 20), "concurrency": (1, 8, 4),
    "interval": (1, 1440, 60), "max_rounds": (1, 100, 12), "max_calls": (1, 20_000, 1200),
    "max_tokens": (1000, 100_000_000, 3_000_000), "output_tokens": (256, 8000, 1400),
    "runtime": (10, 3600, 240),
}


def field(data, key, maximum, default=None):
    value = data.get(key, default)
    if not isinstance(value, str) or len(value.strip()) > maximum or (default is None and not value.strip()):
        raise Problem(f"{key} must be text with at most {maximum} characters.")
    return value.strip()


def settings(data):
    config = {}
    for key, (low, high, default) in LIMITS.items():
        value = data.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise Problem(f"{key} must be an integer between {low} and {high}.")
        config[key] = value
    if config["max_lanes"] < config["lanes"]:
        raise Problem("max_lanes must cover all initial lanes.")
    cost = data.get("max_cost")
    if cost is not None and (type(cost) not in (int, float) or not 0 <= cost <= 100_000 or not math.isfinite(cost)):
        raise Problem("max_cost must be a positive amount, zero, or null.")
    auto = data.get("auto", False)
    if type(auto) is not bool:
        raise Problem("auto must be a boolean.")
    return {**config, "auto": auto, "max_cost": cost}


def excerpt(value, limit=460):
    if isinstance(value, str):
        return value[:limit]
    return dump(value)[:limit]


class Workbench:
    def __init__(self, store, registry):
        self.store, self.registry = store, registry
        self.agents = Agents(store, registry)
        self.jobs = ThreadPoolExecutor(max_workers=2, thread_name_prefix="project")
        self.halt = threading.Event()
        self.timer = threading.Thread(target=self.schedule, name="round-scheduler", daemon=True)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE rounds SET state='interrupted',finished=? WHERE state='running'", (now(),))
            db.execute("UPDATE projects SET state='draft',plan_error='Planning was interrupted.' WHERE state='planning'")
            db.execute("UPDATE records SET status='interrupted',updated=? WHERE status='running'", (now(),))
            db.execute("UPDATE experiments SET state='interrupted',updated=? WHERE state='running'", (now(),))
            db.execute("UPDATE lanes SET status='blocked' WHERE status IN ('exploring','experimenting','under_review')")

    def close(self):
        self.halt.set()
        if self.timer.is_alive():
            self.timer.join(2)
        self.jobs.shutdown(wait=True)

    def seed(self):
        if self.store.projects():
            return
        project = self.create({"title": demo.PRIME_TITLE, "question": demo.PRIME_QUESTION,
                               "mode": "demo", "example": "primes", "lanes": 10}, inline=True)
        self.approve(project["id"], bootstrap=True)
        self.start(project["id"], inline=True)

    def create(self, data, inline=False):
        title, question = field(data, "title", 120), field(data, "question", 2400)
        constraints = field(data, "constraints", 2000, "")
        mode = data.get("mode", "demo")
        if mode not in ("demo", "live") or data.get("domain", "mathematics") != "mathematics":
            raise Problem("Choose mathematics and either demo or live mode.")
        example = data.get("example", "")
        if example not in ("", "primes") or (example and mode != "demo"):
            raise Problem("Unknown demo example.")
        if example == "primes" and question != demo.PRIME_QUESTION:
            raise Problem("The bundled prime gap example uses its provided research question.")
        config = settings(data)
        routes = self.registry.validate_routes(data.get("routes", {}))
        pid = uid()
        with self.store.connection(write=True) as db:
            db.execute("""INSERT INTO projects (id,title,question,constraints_text,mode,example,state,created,config,routes)
                          VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (pid, title, question, constraints, mode, example, "draft", now(), dump(config), dump(routes)))
            self.store.record(db, pid, "created", "researcher", "project", "done",
                              {"question": question, "constraints": constraints}, {"finding": "Research project created."})
        self.plan(pid, inline)
        return self.store.overview(pid)

    def plan(self, pid, inline=False):
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if project["state"] != "draft" or db.execute("SELECT 1 FROM lanes WHERE project_id=?", (pid,)).fetchone():
                raise Problem("This project cannot be planned again.", 409)
            db.execute("UPDATE projects SET state='planning',plan_error='' WHERE id=?", (pid,))
        if inline:
            self.make_plan(project)
        else:
            self.jobs.submit(self.make_plan, project)

    def make_plan(self, project):
        pid, error = project["id"], "Planning did not produce a valid lane proposal. Check the lead model and retry."
        try:
            count = project["config"]["lanes"]
            payload = {"stage": "planning", "question": project["question"], "constraints": project["constraints_text"],
                       "task": f"Propose exactly {count} distinct approaches as lanes, an array of name and objective objects."}
            response = self.agents.perform(project, "lead", "plan-" + uid(), payload,
                                           time.monotonic() + project["config"]["runtime"],
                                           simulated=lambda: {"lanes": demo.plan(project)})
            if response:
                proposed = response[0]["value"].get("lanes")
                if isinstance(proposed, list) and len(proposed) == count and all(isinstance(p, dict) for p in proposed):
                    plan = [(field(p, "name", 70), field(p, "objective", 600)) for p in proposed]
                    if len({name.casefold() for name, _ in plan}) == count:
                        with self.store.connection(write=True) as db:
                            if self.store.project(db, pid)["state"] != "planning":
                                return
                            for pos, (name, objective) in enumerate(plan, 1):
                                self.add_lane(db, pid, name, objective, pos)
                            db.execute("UPDATE projects SET state='awaiting_approval' WHERE id=?", (pid,))
                        return
        except Problem as exc:
            error = str(exc)
        except Exception:
            logging.exception("Planning failed")
        with self.store.connection(write=True) as db:
            db.execute("UPDATE projects SET state='draft',plan_error=? WHERE id=? AND state='planning'", (error, pid))

    @staticmethod
    def add_lane(db, pid, name, objective, position, parent=None):
        lid = uid()
        db.execute("""INSERT INTO lanes (id,project_id,name,objective,status,position,parent,created)
                      VALUES (?,?,?,?,?,?,?,?)""", (lid, pid, name, objective, "created", position, parent, now()))
        return lid

    def approve(self, pid, bootstrap=False):
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if project["state"] != "awaiting_approval":
                raise Problem("There is no plan awaiting approval.", 409)
            db.execute("UPDATE projects SET state='active',next_at=? WHERE id=?",
                       (time.time() + project["config"]["interval"] * 60, pid))
            self.store.record(db, pid, "initial-approval", "researcher", "decision", "done", {},
                              {"finding": "Initial demo plan preapproved for the bundled example." if bootstrap else "Initial lane plan approved."},
                              provider="demo" if bootstrap else "system", model="Bootstrap" if bootstrap else "workflow")

    def start(self, pid, inline=False):
        if self.halt.is_set():
            raise Problem("The server is shutting down.", 409)
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if project["state"] != "active":
                raise Problem("An active and approved project is required.", 409)
            if db.execute("SELECT 1 FROM rounds WHERE project_id=? AND state='running'", (pid,)).fetchone():
                raise Problem("A round is already running.", 409)
            if db.execute("SELECT 1 FROM decisions WHERE project_id=? AND state='pending'", (pid,)).fetchone():
                raise Problem("Resolve the pending round decisions first.", 409)
            lanes = [decode(r) for r in db.execute(
                "SELECT * FROM lanes WHERE project_id=? AND status NOT IN ('merged','terminated','completed') ORDER BY position",
                (pid,))]
            if not lanes:
                raise Problem("No lanes are available to run.", 409)
            number = db.execute("SELECT COALESCE(MAX(number),0)+1 FROM rounds WHERE project_id=?", (pid,)).fetchone()[0]
            if number > project["config"]["max_rounds"]:
                raise Problem("The limit on research rounds has been reached.", 409)
            round_id = uid()
            db.execute("INSERT INTO rounds (id,project_id,number,state,started) VALUES (?,?,?,?,?)",
                       (round_id, pid, number, "running", now()))
            self.store.record(db, pid, round_id + ":start", "lead", "round", "done",
                              {"lanes": [lane["id"] for lane in lanes]}, {"finding": f"Round {number} started."}, round_id=round_id)
        if inline:
            self.run(project, lanes, round_id, number)
        else:
            self.jobs.submit(self.run, project, lanes, round_id, number)
        return {"id": round_id, "number": number, "state": "running"}

    def can_work(self, pid, deadline):
        return not self.halt.is_set() and time.monotonic() < deadline and self.agents.running(pid)

    def lane_state(self, pid, lid, status):
        with self.store.connection(write=True) as db:
            if self.store.project(db, pid)["state"] != "stopped":
                db.execute("UPDATE lanes SET status=? WHERE id=?", (status, lid))

    def run(self, project, lanes, round_id, number):
        pid = project["id"]
        config = project["config"]
        deadline = time.monotonic() + config["runtime"]
        state, summary, proposals = "completed", {}, []
        try:
            evidence = {}
            if project["example"] == "primes" and self.can_work(pid, deadline):
                evidence = self.run_demo_experiment(project, lanes[0], round_id, number)
            if project["mode"] == "live":
                self.run_approved(project, round_id, deadline)
            with ThreadPoolExecutor(max_workers=config["concurrency"], thread_name_prefix="lane") as pool:
                futures = [pool.submit(self.explore, project, lane, round_id, number, evidence, deadline) for lane in lanes]
                outputs = [future.result() for future in futures]
            if self.can_work(pid, deadline):
                summary, proposals = self.synthesize(project, lanes, round_id, number, outputs, evidence, deadline)
            if not self.can_work(pid, deadline):
                state = "interrupted" if self.halt.is_set() or not self.agents.running(pid) else "timed_out"
        except Exception:
            logging.exception("Research round failed")
            state, summary = "failed", {"finding": "The round encountered a workflow error. Saved work is available in the timeline."}
        with self.store.connection(write=True) as db:
            if self.store.project(db, pid)["state"] == "stopped":
                state = "interrupted"
            if state == "completed":
                for action, lane, details in proposals:
                    db.execute("""INSERT INTO decisions (id,project_id,lane_id,round_id,action,details,state,created)
                                  VALUES (?,?,?,?,?,?,?,?)""", (uid(), pid, lane, round_id, action, dump(details), "pending", now()))
            else:
                db.execute("""UPDATE lanes SET status='blocked' WHERE project_id=?
                              AND status IN ('exploring','experimenting','under_review')""", (pid,))
            db.execute("UPDATE rounds SET state=?,finished=?,summary=? WHERE id=?", (state, now(), dump(summary), round_id))
            db.execute("UPDATE projects SET next_at=? WHERE id=?", (time.time() + config["interval"] * 60, pid))
            self.store.record(db, pid, round_id + ":finish", "lead", "round", "done",
                              {"state": state}, {"finding": f"Round {number} {state.replace('_', ' ')}.", **summary},
                              round_id=round_id)

    def run_demo_experiment(self, project, lane, round_id, number):
        pid, lid = project["id"], lane["id"]
        limit = min(500_000, 10_000 * 2 ** min(number - 1, 6))
        self.lane_state(pid, lid, "experimenting")
        source, result = experiments.builtin(limit)
        key, ts = uid(), now()
        with self.store.connection(write=True) as db:
            db.execute("INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (key, pid, lid, round_id, "Consecutive prime gap sieve", result["state"], source, experiments.digest(source),
                        dump({"limit": limit}), dump(result), ts, ts))
            self.store.record(db, pid, round_id + ":sieve", "simulation", "experiment", result["state"],
                              {"limit": limit, "experiment": key},
                              {"finding": f"Python sieve {'completed' if result['state'] == 'done' else 'failed'} at {limit:,}.",
                               "experiment": key}, lane=lid, round_id=round_id, provider="python",
                              model="Bundled subprocess", verification="supported" if result["state"] == "done" else "unresolved")
            if result["state"] == "done":
                a, b, c = result["observation"]["first_decrease"]
                self.store.record(db, pid, round_id + ":counterexample-witness", "counterexample", "observation", "done",
                                  {"experiment": key}, {"finding": f"The consecutive primes {a}, {b}, {c} give gaps {b-a} and {c-b}.",
                                                        "experiment": key, "scope": "Exact finite arithmetic on the computed witness."},
                                  lane=lid, round_id=round_id, provider="python", model="Bundled subprocess",
                                  verification="established")
        return {"experiment": key, "observation": result.get("observation", {})}

    def explore(self, project, lane, round_id, number, evidence, deadline):
        pid, lid = project["id"], lane["id"]
        if not self.can_work(pid, deadline):
            return {}
        self.lane_state(pid, lid, "exploring")
        with self.store.connection() as db:
            history = [decode(r)["output"].get("finding", "") for r in db.execute(
                """SELECT * FROM records WHERE lane_id IN (SELECT id FROM lanes WHERE id=? OR merged_into=?)
                   AND status='done' AND role IN ('synthesis','researcher') ORDER BY created DESC LIMIT 4""", (lid, lid))]
            wider = [decode(r)["summary"].get("finding", "") for r in db.execute(
                "SELECT summary FROM rounds WHERE project_id=? AND state='completed' ORDER BY number DESC LIMIT 2", (pid,))]
            artifacts = [decode(row) for row in db.execute(
                "SELECT * FROM experiments WHERE lane_id=? AND state IN ('done','failed') ORDER BY updated DESC LIMIT 3", (lid,))]
        artifact_context = [{"id": row["id"], "digest": row["digest"], "state": row["state"],
                             "params": row["params"], "result_excerpt": excerpt(
                                 {k: v for k, v in row["result"].items() if k not in ("stdout", "observation")}, 950)}
                            for row in artifacts]
        context = {"question": project["question"], "constraints": project["constraints_text"], "objective": lane["objective"],
                   "lane": lane["name"], "round": number, "request": lane["request"], "prior_lane_findings": history,
                   "prior_lead_summaries": wider, "recent_experiments": artifact_context}
        gathered = []
        discovery = ("hypothesis", "reasoning", "proof", "counterexample", "simulation", "coding", "literature")
        priority = {"experiment": ("simulation", "coding"), "literature": ("literature",), "resources": ("simulation", "coding")}
        ahead = priority.get(lane["request"], ())
        plan = (*ahead, *(role for role in discovery if role not in ahead))
        artifact = evidence.get("observation") or {}
        scientific = {k: v for k, v in artifact.items() if k != "distribution"}
        phase = "exploration"
        synthesis = None
        frozen = []
        for role in (*plan, "verification", "critique", "synthesis"):
            if not self.can_work(pid, deadline):
                break
            if role == "verification":
                phase = "review"
                frozen = gathered.copy()
                self.lane_state(pid, lid, "under_review")
            elif role == "synthesis":
                phase = "synthesis"
            visible = frozen if role in ("verification", "critique") else gathered
            compact = [{"record": a["record"], "role": a["role"], "model": a["model"],
                        "finding": excerpt(a["value"].get("finding"), 420),
                        **({"methods": excerpt(a["value"].get("methods"), 700)} if a["role"] in ("proof", "reasoning") else {}),
                        **({"requests": excerpt(a["value"].get("requests"), 260)} if a["value"].get("requests") else {})}
                       for a in visible[-12:]]
            if role in ("verification", "critique"):
                # Comparison routes can produce several submissions for each role.
                compact = [item for item in compact if item["role"] not in ("proof", "reasoning")]
                compact += [{"record": item["record"], "role": item["role"], "model": item["model"],
                             "argument": excerpt({k: v for k, v in item["value"].items()
                                                  if k in {"finding", "methods", "assumptions", "open_questions", "limitations"}}, 2200)}
                            for item in visible if item["role"] in ("proof", "reasoning")]
            payload = {**context, "stage": phase, "task": TASKS[role], "evidence": compact,
                       "experiment_observations": scientific, "experiment": evidence.get("experiment")}
            batch = self.agents.perform(project, role, f"{round_id}:{lid}:{role}", payload, deadline, lid,
                                        round_id, lambda: demo.output(project, lane, role, number, evidence))
            gathered.extend(batch)
            if role == "coding" and project["mode"] == "live":
                for output in batch:
                    self.save_code(project, lane, round_id, output["value"])
            if role == "synthesis" and batch:
                synthesis = batch[0]["value"]
        state = "blocked" if not synthesis else "under_review"
        if synthesis and project["example"] == "primes" and scientific:
            state = {"Gap distribution": "promising", "Modular constraints": "promising",
                     "Counterexample search": "requires_human_review", "Literature mapping": "blocked"}.get(lane["name"], "under_review")
        self.lane_state(pid, lid, state)
        if synthesis and lane["request"]:
            with self.store.connection(write=True) as db:
                db.execute("UPDATE lanes SET request='' WHERE id=? AND request=?", (lid, lane["request"]))
        return {"lane": lid, "name": lane["name"], "successful_tasks": len(gathered), "state": state,
                "findings": [{"record": a["record"], "finding": excerpt(a["value"].get("finding"), 310)}
                             for a in gathered if a["role"] in ("synthesis", "counterexample", "critique")]}

    def synthesize(self, project, lanes, round_id, number, outputs, evidence, deadline):
        pid = project["id"]
        data = evidence.get("observation", {})
        candidates = {lane["id"]: lane for lane in lanes}

        def sample():
            suggested = []
            for lane in lanes:
                if lane["status"] == "created":
                    recommendation = {
                        "Gap distribution": ("split", "Compare frequency by range",
                                             "Compare the normalized frequency of gaps across disjoint intervals."),
                        "Modular constraints": ("continue", "", ""),
                        "Counterexample search": ("terminate", "", ""),
                    }.get(lane["name"])
                    if recommendation and data:
                        action, title, objective = recommendation
                        suggested.append({"lane": lane["id"], "action": action, "title": title, "objective": objective,
                                          "note": {"split": "Compare disjoint intervals before interpreting frequency changes.",
                                                   "continue": "Extend the elementary argument to residues modulo 3.",
                                                   "terminate": "An explicit finite counterexample refutes monotone gaps."}[action]})
            if data:
                a, b, c = data["first_decrease"]
                finding = (f"The sieve tested {data['pairs']:,} consecutive pairs up to {data['limit']:,}. "
                           f"The primes {a}, {b}, {c} give gaps {b-a} and {c-b}, refuting monotonicity.")
            else:
                finding = "The scripted agents recorded proposed mathematical approaches and validation questions."
            return {"finding": finding, "open_questions": ["How does the observed distribution vary across disjoint intervals?"],
                    "proposals": suggested}

        payload = {"stage": "lead_synthesis", "question": project["question"], "round": number, "outputs": outputs,
                   "task": ("Summarize findings, disagreement and duplication in finding and open_questions. "
                            "Return at most three proposals with lane (listed ID), action from "
                            + ", ".join(sorted(ACTIONS)) + ", note, and optional target lane ID for merge or title and objective for split.")}
        result = self.agents.perform(project, "lead", round_id + ":lead", payload, deadline, round_id=round_id, simulated=sample)
        value = result[0]["value"] if result else {}
        proposals, proposed_lanes = [], set()
        items = value.get("proposals", [])
        for item in items[:3] if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            lane, action, target = (item.get(key) if isinstance(item.get(key), str) else "" for key in ("lane", "action", "target"))
            if lane not in candidates or lane in proposed_lanes or action not in ACTIONS:
                continue
            if action == "merge" and (target not in candidates or lane == target):
                continue
            try:
                details = {"note": field(item, "note", 1000, ""), "target": target}
                if action in {"split", "revise"}:
                    details.update({"title": field(item, "title", 70), "objective": field(item, "objective", 600)})
            except Problem:
                continue
            proposals.append((action, lane, details))
            proposed_lanes.add(lane)
            if action in {"terminate", "merge", "escalate"}:
                self.lane_state(pid, lane, "requires_human_review")
        return {"finding": excerpt(value.get("finding") or "No lead synthesis was available. Review task results and errors.", 2000),
                "open_questions": value.get("open_questions", []), "lanes_reviewed": sum(bool(o) for o in outputs),
                "experiment": evidence.get("experiment")}, proposals

    def save_code(self, project, lane, round_id, result):
        source, params = result.get("source"), result.get("params", {})
        if not isinstance(source, str) or not source.strip() or len(source.encode("utf-8")) > 16_000:
            return
        if not isinstance(params, dict) or len(dump(params).encode("utf-8")) > 4000:
            return
        pid, lid, digest = project["id"], lane["id"], experiments.digest(source)
        with self.store.connection(write=True) as db:
            if self.store.project(db, pid)["state"] == "stopped":
                return
            if db.execute("""SELECT 1 FROM experiments WHERE lane_id=? AND digest=? AND params=?
                             AND state IN ('awaiting_approval','approved','running','done')""",
                          (lid, digest, dump(params))).fetchone():
                return
            key, ts = uid(), now()
            db.execute("INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (key, pid, lid, round_id, "Generated Python experiment", "awaiting_approval", source, digest,
                        dump(params), "{}", ts, ts))
            self.store.record(db, pid, key, "coding", "experiment_proposal", "done", {"artifact": key},
                              {"finding": "Generated experiment is awaiting source review.", "experiment": key}, lane=lid, round_id=round_id)

    def run_approved(self, project, round_id, deadline):
        pid = project["id"]
        for _ in range(project["config"]["concurrency"]):
            if not self.can_work(pid, deadline) or deadline - time.monotonic() < 33:
                return
            with self.store.connection(write=True) as db:
                if self.store.project(db, pid)["state"] != "active":
                    return
                row = decode(db.execute("SELECT * FROM experiments WHERE project_id=? AND state='approved' ORDER BY created LIMIT 1",
                                        (pid,)).fetchone())
                if row is None:
                    return
                db.execute("UPDATE experiments SET state='running',updated=? WHERE id=?", (now(), row["id"]))
            output = experiments.docker_worker(row)
            with self.store.connection(write=True) as db:
                db.execute("UPDATE experiments SET state=?,result=?,updated=? WHERE id=?",
                           (output["state"], dump(output), now(), row["id"]))
                self.store.record(db, pid, row["id"] + ":result", "simulation", "experiment", output["state"],
                                  {"experiment": row["id"], "digest": row["digest"]},
                                  {"finding": f"Approved Python artifact {output['state']}.", "experiment": row["id"]},
                                  lane=row["lane_id"], round_id=round_id, provider="docker", model="Isolated Python worker")


    def stop(self, pid):
        with self.store.connection(write=True) as db:
            if self.store.project(db, pid)["state"] != "active":
                raise Problem("Only an active project can be paused.", 409)
            db.execute("UPDATE projects SET state='stopped',next_at=NULL WHERE id=?", (pid,))
            self.store.record(db, pid, uid(), "researcher", "decision", "done", {}, {"finding": "Research paused."})

    def resume(self, pid):
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if project["state"] != "stopped":
                raise Problem("Only paused research can resume.", 409)
            if db.execute("SELECT 1 FROM rounds WHERE project_id=? AND state='running'", (pid,)).fetchone():
                raise Problem("Wait for in-flight tasks to finish.", 409)
            db.execute("UPDATE projects SET state='active',next_at=? WHERE id=?",
                       (time.time() + project["config"]["interval"] * 60, pid))
            self.store.record(db, pid, uid(), "researcher", "decision", "done", {}, {"finding": "Research resumed."})

    def update_settings(self, pid, data):
        permitted = {"auto", "routes", "max_cost", *LIMITS} - {"lanes"}
        if not set(data) <= permitted:
            raise Problem("Unknown or immutable setting.")
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if project["state"] == "planning" or db.execute(
                    "SELECT 1 FROM rounds WHERE project_id=? AND state='running'", (pid,)).fetchone():
                raise Problem("Settings can be changed between rounds.", 409)
            config = settings({**project["config"], **data})
            routes = self.registry.validate_routes(data.get("routes", project["routes"]))
            due = time.time() + config["interval"] * 60 if project["state"] == "active" else None
            db.execute("UPDATE projects SET config=?,routes=?,next_at=? WHERE id=?", (dump(config), dump(routes), due, pid))
            self.store.record(db, pid, uid(), "researcher", "settings", "done", {"settings": sorted(data)},
                              {"finding": "Research settings updated."})

    def schedule(self):
        while not self.halt.wait(1):
            try:
                with self.store.connection() as db:
                    ready = [decode(row) for row in db.execute(
                        """SELECT * FROM projects p WHERE state='active' AND next_at <= ?
                           AND NOT EXISTS (SELECT 1 FROM rounds r WHERE r.project_id=p.id AND r.state='running')
                           AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.project_id=p.id AND d.state='pending')
                           AND EXISTS (SELECT 1 FROM lanes l WHERE l.project_id=p.id AND l.status NOT IN ('merged','terminated','completed'))
                           AND (SELECT COUNT(*) FROM rounds r WHERE r.project_id=p.id) < json_extract(p.config,'$.max_rounds')""", (time.time(),))]
                for project in ready:
                    if project["config"]["auto"]:
                        with suppress(Problem):
                            self.start(project["id"])
            except Exception:
                logging.exception("Scheduler check failed")

    @staticmethod
    def find_lane(db, pid, lid):
        lane = decode(db.execute("SELECT * FROM lanes WHERE id=? AND project_id=?", (lid, pid)).fetchone())
        if lane is None:
            raise Problem("Lane not found.", 404)
        if lane["status"] in FINAL_LANES:
            raise Problem("This lane has already reached a final state.", 409)
        return lane

    def decision(self, pid, data):
        with self.store.connection(write=True) as db:
            project = self.store.project(db, pid)
            if (project["state"] not in ("active", "stopped") and
                    not (project["state"] == "awaiting_approval" and data.get("action") == "revise")) or db.execute(
                    "SELECT 1 FROM rounds WHERE project_id=? AND state='running'", (pid,)).fetchone():
                raise Problem("Decisions are available between research rounds.", 409)
            if "id" in data:
                ident = field(data, "id", 60)
                pending = decode(db.execute("SELECT * FROM decisions WHERE id=? AND project_id=?", (ident, pid)).fetchone())
                if not pending or pending["state"] != "pending":
                    raise Problem("This decision has already been resolved or does not exist.", 409)
                outcome = data.get("outcome")
                if outcome not in ("approve", "reject"):
                    raise Problem("Choose approve or reject.")
                lane_id, action, round_id = pending["lane_id"], pending["action"], pending["round_id"]
                details = pending["details"]
                if "note" in data:
                    details["researcher_note"] = field(data, "note", 1200, "")
            else:
                ident, outcome = uid(), "approve"
                lane_id, action = field(data, "lane", 60), field(data, "action", 30)
                recent = db.execute("SELECT id FROM rounds WHERE project_id=? ORDER BY number DESC LIMIT 1", (pid,)).fetchone()
                round_id = recent[0] if recent else None
                details = {"note": field(data, "note", 1200, ""), "target": field(data, "target", 60, "")}
                if action in {"split", "revise"}:
                    details.update({"title": field(data, "title", 70), "objective": field(data, "objective", 600)})
            if action not in ACTIONS:
                raise Problem("Unknown research action.")
            if outcome == "approve":
                lane = self.find_lane(db, pid, lane_id)
                if action == "merge":
                    target = self.find_lane(db, pid, details.get("target"))
                    if target["id"] == lane_id:
                        raise Problem("Select another active lane to merge into.")
                    db.execute("UPDATE lanes SET status='merged',merged_into=? WHERE id=?", (target["id"], lane_id))
                elif action == "revise":
                    if db.execute("SELECT 1 FROM lanes WHERE project_id=? AND id<>? AND lower(name)=lower(?)",
                                  (pid, lane_id, details["title"])).fetchone():
                        raise Problem("Choose a distinct lane name.", 409)
                    details.update({"previous_title": lane["name"], "previous_objective": lane["objective"]})
                    db.execute("UPDATE lanes SET name=?,objective=? WHERE id=?",
                               (details["title"], details["objective"], lane_id))
                elif action == "split":
                    count, position = db.execute("SELECT COUNT(*),COALESCE(MAX(position),0) FROM lanes WHERE project_id=?",
                                                 (pid,)).fetchone()
                    if count >= project["config"]["max_lanes"]:
                        raise Problem("The project lane limit has been reached.", 409)
                    if db.execute("SELECT 1 FROM lanes WHERE project_id=? AND lower(name)=lower(?)",
                                  (pid, details["title"])).fetchone():
                        raise Problem("Choose a distinct lane name.", 409)
                    details["new_lane"] = self.add_lane(db, pid, details["title"], details["objective"], position + 1, lane_id)
                    db.execute("UPDATE lanes SET status='promising' WHERE id=?", (lane_id,))
                else:
                    status = {"terminate": "terminated", "complete": "completed", "escalate": "requires_human_review",
                              "experiment": "created", "literature": "created", "resources": "created"}.get(action, "promising")
                    db.execute("UPDATE lanes SET status=?,request=? WHERE id=?", (status, action, lane_id))
            elif action in {"terminate", "merge", "escalate"}:
                db.execute("UPDATE lanes SET status='under_review' WHERE id=? AND status='requires_human_review'", (lane_id,))
            resolved = now()
            if "id" in data:
                db.execute("UPDATE decisions SET state=?,resolved=?,details=? WHERE id=?",
                           ("approved" if outcome == "approve" else "rejected", resolved, dump(details), ident))
            else:
                db.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                           (ident, pid, lane_id, round_id, action, dump(details), "approved", resolved, resolved))
            self.store.record(db, pid, ident + ":decision", "researcher", "decision", "done",
                              {"action": action, **details}, {"finding": f"{action.capitalize()} decision {outcome}d."},
                              lane=lane_id, round_id=round_id)
            if project["state"] == "active" and not db.execute(
                    "SELECT 1 FROM decisions WHERE project_id=? AND state='pending'", (pid,)).fetchone():
                db.execute("UPDATE projects SET next_at=? WHERE id=?",
                           (time.time() + project["config"]["interval"] * 60, pid))

    def experiment(self, pid, eid):
        with self.store.connection() as db:
            row = decode(db.execute("SELECT * FROM experiments WHERE id=? AND project_id=?", (eid, pid)).fetchone())
            if row is None:
                raise Problem("Experiment not found.", 404)
            return row

    def approve_experiment(self, pid, eid, data):
        artifact = self.experiment(pid, eid)
        if data.get("digest") != artifact["digest"]:
            raise Problem("Approve the exact source digest.")
        with self.store.connection(write=True) as db:
            changed = db.execute("UPDATE experiments SET state='approved',updated=? WHERE id=? AND state='awaiting_approval'",
                                 (now(), eid)).rowcount
            if not changed:
                raise Problem("This artifact is no longer awaiting approval.", 409)
            self.store.record(db, pid, eid + ":approval", "researcher", "decision", "done",
                              {"digest": artifact["digest"], "experiment": eid},
                              {"finding": "Source approved for the isolated worker."}, lane=artifact["lane_id"],
                              round_id=artifact["round_id"])

