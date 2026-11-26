"""Database setup, migrations, and project-scoped read models."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def uid():
    return uuid4().hex[:16]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


JSON_FIELDS = {"config", "routes", "summary", "details", "input", "output", "params", "result"}


def decode(row):
    if row is None:
        return None
    return {key: json.loads(value) if key in JSON_FIELDS else value for key, value in dict(row).items()}


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection(transaction=False) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)")
            versions = {row[0] for row in db.execute("SELECT version FROM schema_version")}
            for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                version = int(path.stem)
                if version not in versions:
                    db.executescript("BEGIN IMMEDIATE;\n" + path.read_text(encoding="utf-8") +
                                     f"\nINSERT INTO schema_version VALUES ({version});\nCOMMIT;")

    @contextmanager
    def connection(self, write=False, transaction=True):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if transaction:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            if db.in_transaction:
                db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def project(db, pid):
        row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise Problem("Project not found.", 404)
        return decode(row)

    def projects(self):
        with self.connection() as db:
            return [decode(r) for r in db.execute("SELECT * FROM projects ORDER BY created DESC, id")]

    def overview(self, pid):
        with self.connection() as db:
            project = self.project(db, pid)
            for table, order in (("lanes", "position"), ("rounds", "number DESC"),
                                 ("decisions", "created DESC, rowid DESC"),
                                 ("experiments", "created DESC, rowid DESC")):
                columns = "id,project_id,lane_id,round_id,name,state,digest,params,result,created,updated" if table == "experiments" else "*"
                project[table] = [decode(row) for row in db.execute(
                    f"SELECT {columns} FROM {table} WHERE project_id=? ORDER BY {order}", (pid,))]
            project["usage"] = dict(db.execute(
                """SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS input_tokens,
                   COALESCE(SUM(output_tokens),0) AS output_tokens, COALESCE(SUM(cost),0) AS cost,
                   COALESCE(SUM(CASE WHEN cost IS NULL THEN 1 ELSE 0 END),0) AS unpriced,
                   COALESCE(SUM(CASE WHEN state='reported' THEN input_tokens+output_tokens
                                     ELSE reserved_tokens END),0) AS budget_tokens
                   FROM usage WHERE project_id=?""", (pid,)).fetchone())
            project["active_agents"] = db.execute(
                "SELECT count(*) FROM records WHERE project_id=? AND status='running'", (pid,)).fetchone()[0]
            return project

    def records(self, pid, filters=None):
        filters = filters or {}
        clauses, args = ["project_id=?"], [pid]
        for name, column in (("lane", "lane_id"), ("round", "round_id"),
                             ("role", "role"), ("verification", "verification")):
            if filters.get(name):
                clauses.append(column + "=?")
                args.append(filters[name])
        if filters.get("q"):
            term = filters["q"].lower()
            clauses.append("instr(lower(role || ' ' || kind || ' ' || input || ' ' || output),?) > 0")
            args.append(term)
        with self.connection() as db:
            self.project(db, pid)
            return [decode(row) for row in db.execute(
                "SELECT * FROM records WHERE " + " AND ".join(clauses) +
                " ORDER BY created DESC, rowid DESC", args)]

    @staticmethod
    def record(db, pid, key, role, kind, status, payload, output=None, lane=None, round_id=None,
               provider="system", model="workflow", verification="unresolved"):
        rid, ts = uid(), now()
        db.execute("""INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (rid, pid, lane, round_id, key, role, provider, model, kind, status,
                    verification, dump(payload), dump(output or {}), ts, ts))
        return rid

    @staticmethod
    def finish(db, rid, output, verification="unresolved", status="done"):
        db.execute("UPDATE records SET output=?, verification=?, status=?, updated=? WHERE id=?",
                   (dump(output), verification, status, now(), rid))

