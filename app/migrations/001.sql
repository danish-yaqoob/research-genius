CREATE TABLE projects (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, question TEXT NOT NULL, constraints_text TEXT NOT NULL,
    mode TEXT NOT NULL, example TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, created TEXT NOT NULL,
    config TEXT NOT NULL, routes TEXT NOT NULL DEFAULT '{}', next_at REAL, plan_error TEXT DEFAULT ''
);
CREATE TABLE lanes (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
    objective TEXT NOT NULL, status TEXT NOT NULL, position INTEGER NOT NULL, parent TEXT REFERENCES lanes(id),
    merged_into TEXT REFERENCES lanes(id), request TEXT NOT NULL DEFAULT '', created TEXT NOT NULL
);
CREATE INDEX lanes_project ON lanes(project_id, position);
CREATE TABLE rounds (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), number INTEGER NOT NULL,
    state TEXT NOT NULL, started TEXT NOT NULL, finished TEXT, summary TEXT NOT NULL DEFAULT '{}',
    UNIQUE(project_id, number)
);
CREATE TABLE records (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), lane_id TEXT REFERENCES lanes(id),
    round_id TEXT REFERENCES rounds(id), task_key TEXT NOT NULL, role TEXT NOT NULL,
    provider TEXT NOT NULL, model TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
    verification TEXT NOT NULL, input TEXT NOT NULL, output TEXT NOT NULL, created TEXT NOT NULL,
    updated TEXT NOT NULL, UNIQUE(project_id, task_key)
);
CREATE INDEX records_project ON records(project_id, created DESC);
CREATE TABLE decisions (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), lane_id TEXT NOT NULL REFERENCES lanes(id),
    round_id TEXT REFERENCES rounds(id), action TEXT NOT NULL, details TEXT NOT NULL,
    state TEXT NOT NULL, created TEXT NOT NULL, resolved TEXT
);
CREATE INDEX decisions_project ON decisions(project_id, state);
CREATE TABLE experiments (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), lane_id TEXT NOT NULL REFERENCES lanes(id),
    round_id TEXT NOT NULL REFERENCES rounds(id), name TEXT NOT NULL, state TEXT NOT NULL,
    source TEXT NOT NULL, digest TEXT NOT NULL, params TEXT NOT NULL, result TEXT NOT NULL,
    created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX experiments_project ON experiments(project_id, created DESC);
CREATE TABLE usage (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), record_id TEXT NOT NULL REFERENCES records(id),
    provider TEXT NOT NULL, model TEXT NOT NULL, reserved_tokens INTEGER NOT NULL, reserved_cost REAL,
    input_tokens INTEGER, output_tokens INTEGER, cost REAL, state TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX usage_project ON usage(project_id);
