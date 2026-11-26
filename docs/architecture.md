# Architecture

ResearchGenius is a single-researcher mathematics workspace. The browser uses same-origin JSON endpoints served by Python. The Python standard library and an embedded SQLite database make the demonstration launchable offline. The application separates HTTP routing, persistence, orchestration, model adapters, scholarly lookup, and execution.

## Data model

- Projects own constraints, limits, scheduling state, and model route overrides.
- Lanes belong to a project and can reference a parent or merge target.
- Rounds belong to a project and store run state, timestamps, and synthesis.
- Records link an agent, lane, and round to the input, output, usage, and verification label. A task key prevents duplicate work within a round.
- Decisions link a suggested action to its round and lane. A human action is atomic with the lane update and audit entry.
- Experiments link a code artifact, parameters, source digest, environment, and execution output to a lane and round. Generated source requires human approval before the optional container worker runs it.
- Model usage reservations track attempts, limits, and provider-reported usage separately from estimates.

## Workflow

Planning proposes independent lanes and pauses for approval. The orchestrator claims one round atomically, explores lanes in a bounded thread pool, and lets two reviewers inspect exploration outputs independently. A lane synthesis identifies evidence and gaps. The lead synthesizes across lanes and proposes human decisions. The scheduler uses the same claim path and pauses at pending decisions. A stop flag prevents new reservations and cancels workflow progression. On a process restart, interrupted work stays in history and a new round can be started.

## API and browser

The API contract is in [api.md](api.md). The browser has an overview with project selection and round controls, a lane graph and drill-down, searchable evidence, timeline and activity views, a decision queue, and model routing. Components consume the same stored records through project-scoped endpoints. The browser polls active runs for changes.

## Boundaries

Ship a single local server process. SQLite transactions serialize writes and round claims. Network calls have timeouts and bounded retries. Demo arithmetic runs a bundled, bounded Python program in a child process. The optional Docker worker has no network, drops capabilities, and enforces CPU, memory, process, output, and time limits. The API container does not mount the Docker socket. See the README for trust assumptions and scope.

