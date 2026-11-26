# HTTP API

All paths are relative to the local server. JSON mutations use Content-Type application/json. Errors return {"error":"message"} with 400 (validation), 404 (missing object), 409 (state conflict), or 500 (unexpected server error).

| Method | Path | Contract |
|---|---|---|
| GET | /api/health | Server readiness |
| GET | /api/projects | Project summaries |
| POST | /api/projects | title, question, optional constraints, mode, lanes, and limits. Returns a draft project with a queued plan. |
| GET | /api/projects/{id} | Project, lanes, rounds, decisions, usage, and experiments |
| POST | /api/projects/{id}/plan | Retry failed initial planning |
| POST | /api/projects/{id}/approve | Approve the initial plan |
| POST | /api/projects/{id}/round | Queue a round. Returns 202. |
| POST | /api/projects/{id}/stop | Stop new tasks and pause scheduling |
| POST | /api/projects/{id}/resume | Resume a stopped project |
| PATCH | /api/projects/{id}/settings | auto, interval, call/token/runtime/cost and lane limits, and/or routes |
| GET | /api/projects/{id}/records | q, lane, role, round, verification optional filters |
| POST | /api/projects/{id}/decisions | id and outcome, or lane, action, optional target/title/objective/note for direct decisions |
| GET | /api/projects/{id}/experiments/{id} | Exact source, parameters, digest, and execution result |
| POST | /api/projects/{id}/experiments/{id}/approve | Approve a previously saved source digest |
| GET | /api/projects/{id}/export | Full project history including all records |
| GET | /api/models | Sanitized model capability registry, roles, and default routes |

Project mode is demo or live. Decisions support continue, terminate, merge, split, experiment, literature, escalate, resources, revise and complete. For a suggestion, outcome is approve or reject. Requesting new work schedules it for the next round. Project IDs, lane IDs, decision IDs and experiment IDs are strings. Use an export to retain a portable evidence snapshot.

