# ResearchGenius

**An open-source laboratory for autonomous, collaborative scientific discovery.**

ResearchGenius is a local, human-directed mathematics research workspace. A lead agent proposes independent lanes. Specialists develop hypotheses, inspect arguments, look for counterexamples, and propose experiments. The researcher approves the initial plan and directs the work between rounds.

## Quick start

You need Python 3.11 or newer and a web browser. Use Git to clone the repository, or download and extract the [source ZIP](https://github.com/danish-yaqoob/research-genius/archive/refs/heads/main.zip).

```sh
git clone https://github.com/danish-yaqoob/research-genius.git
cd research-genius
```

From the directory containing this README, start the server.

**Windows (PowerShell)**

```powershell
python --version
python -m app.server
```

If your Python installation uses the Windows launcher, replace `python` with `py -3`.

**macOS or Linux**

```sh
python3 --version
python3 -m app.server
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). The prime gap demo opens with ten lanes, a completed round, and three proposals. The demo works offline with Python's standard library. Press **Ctrl+C** in the terminal to stop the server.

- **Port already in use?** Add `--port 8766` to the launch command and open [http://127.0.0.1:8766](http://127.0.0.1:8766).
- **Where is my data?** The default database is `data/research.sqlite3` inside the repository. Restarting the server reopens it. Use **Export history** for a portable JSON snapshot.
- **Want an empty workspace?** Add `--no-seed --db data/my-research.sqlite3` and use a new database file.
- **Prefer a container?** See [Docker Compose](#docker-compose).

### Try a full round

1. Inspect **Experimental evidence**. The bundled Python sieve found 1,228 adjacent prime pairs up to 10,000. The consecutive primes 7, 11, and 13 give gaps 4 and 2, a counterexample to the demo's deliberately testable monotonicity conjecture.
2. Open **Research lanes**, choose **Modular constraints**, and compare the parity argument with the separate verification and critical review submissions.
3. Open **Decisions**. Approve the proposed sub-lane and termination, then approve or reject the modular-constraints proposal. Decisions are logged with the optional researcher note.
4. Click **Run round**. The demo computes a new finite sample, runs the available lanes, and preserves both rounds in **Round timeline**.
5. Open **Knowledge base** and search for `counterexample`. Use **Export history** for a JSON snapshot containing model tasks, decisions, source code, execution results, and references.

The demo specialist outputs are deterministic simulated reports. The bundled sieve runs in a real Python child process. Demo literature is offline and contains search terms only. You can start a fresh project from the bundled question or use [the integer sequences example](examples/integer-sequences.json). In Demo mode, custom questions use generic scripted methods. Live mode generates question-specific lane plans.

## Scientific motivation

Parallel lanes make assumptions, competing approaches, and dead ends visible. Independent review stages can surface errors early, and a concrete counterexample can eliminate an overly broad hypothesis. The application stores the question, evidence, criticism, and human decision that gave each direction its status.

## Architecture and workflow

ResearchGenius uses Python, an embedded SQLite database with SQL migrations, and a responsive HTML/CSS/JavaScript frontend. The browser uses a same-origin JSON API. Dedicated modules own model routing, scholarly retrieval, and controlled Python execution. Lane workers run in a bounded pool, with a separate scheduler for automatic rounds.

```mermaid
flowchart TD
    Human[Researcher defines question] --> Lead[Lead proposes lanes]
    Lead --> Approval[Researcher approves or revises plan]
    Approval --> Parallel[Parallel lane exploration]
    Parallel --> Evidence[Hypotheses, arguments, literature and experiments]
    Evidence --> Review[Independent proof verification and critical review]
    Review --> Synthesis[Lane synthesis and lead round report]
    Synthesis --> Direction[Researcher approves, rejects or redirects]
    Direction --> Parallel
```

See [Architecture](docs/architecture.md) and [HTTP API](docs/api.md). To capture a screenshot, launch the demo, open the overview in your browser, and use its screenshot feature. Screenshots of lane detail and the decision queue show the evidence and approval paths.

### Lane lifecycle

New lanes start as **Created**. A round moves them through **Exploring**, **Experimenting** when a computation is active, and **Under review**. Review may identify **Promising**, **Blocked**, or **Requires human review** lanes. Approved decisions can mark a lane **Merged**, **Terminated**, or **Completed**. A split creates a child lane and preserves the parent's history. A merged lane remains inspectable and its prior synthesis becomes available to its target.

### Scheduling and limits

Manual rounds are the default. Enable automatic scheduling in **Model settings**. The initial interval is 60 minutes and can be reduced to one minute. The server must remain running. It pauses scheduling at pending decisions, after a researcher pause, or when the round limit is reached. Pausing prevents new tasks from starting. In-flight provider calls use their existing timeouts and may finish.

Project settings cover maximum total lanes, lane concurrency, rounds, calls, tokens, per-call output, runtime, and an optional estimated cost cap. Token and cost reservations are conservative estimates. Actual provider reporting and billing can differ. A cost cap requires prices for routed models and blocks new paid calls when the estimate cannot be made. Budget-exhausted tasks are recorded in the activity stream.

## Live model configuration

1. Copy `models.example.json` to `models.json` with `Copy-Item models.example.json models.json` in PowerShell or `cp models.example.json models.json` on macOS/Linux. Set a model identifier available to you for each alias you use. For a single-model setup, keep one alias and set `routes.lead` to an array containing it. Remove the unused role routes so specialists inherit the lead model.
2. Set the provider's key in the shell where you launch ResearchGenius. For example, use `$env:OPENAI_API_KEY = 'your-key'` in PowerShell or `export OPENAI_API_KEY='your-key'` on macOS/Linux. Use the variable for your provider from the table below. Keep keys out of `models.json` and Git. For Compose, use a local `.env` file based on `.env.example`.
3. Restart the server and open **Model settings**. Confirm your chosen alias is shown as **Endpoint configured**. Create a project in **Live · providers** mode, select that lead alias, and review the generated plan before approving it.
4. To compare models, use comma-separated aliases in **Model settings** for each specialist. Empty role fields inherit the server routes, with the lead as a fallback.

| Adapter | Credentials or configuration |
|---|---|
| OpenAI Chat Completions | `OPENAI_API_KEY` |
| Anthropic Messages | `ANTHROPIC_API_KEY` |
| DeepSeek Chat Completions | `DEEPSEEK_API_KEY` |
| Qwen / Alibaba Model Studio | `DASHSCOPE_API_KEY`, `QWEN_BASE_URL` for your workspace and region |
| Other compatible endpoint | `COMPATIBLE_BASE_URL`, optional `COMPATIBLE_API_KEY` |
| Local compatible inference | `LOCAL_BASE_URL`, optional `LOCAL_API_KEY` |

Registry entries may declare context tokens, tool support, capabilities, strengths, preferences, and input/output cost per million tokens. Settings displays configured endpoint information and keeps credentials server-side. It does not make a connectivity or billing check.

Provider contracts are defined in the [OpenAI Chat Completions reference](https://developers.openai.com/api/reference/chat-completions/overview), [Anthropic Messages reference](https://platform.claude.com/docs/en/api/messages), [DeepSeek API documentation](https://api-docs.deepseek.com/quick_start/agent_integrations/), and [Alibaba Model Studio documentation](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope).

### Scholarly lookup

Live literature agents can propose English, Chinese, and Russian search terms. The application queries Crossref and arXiv, and enables OpenAlex and Semantic Scholar when `OPENALEX_API_KEY` and `SEMANTIC_SCHOLAR_API_KEY` are configured. Set `CROSSREF_MAILTO` to use the Crossref polite pool. It saves bibliographic metadata and URLs from provider responses and deduplicates by DOI or source URL. A retrieved citation supports traceability. Researchers still need to assess relevance and read the source. [Crossref API](https://api.crossref.org/swagger-ui/index.html), [arXiv API manual](https://info.arxiv.org/help/api/user-manual.html), [OpenAlex search](https://help.openalex.org/api/searching/), [Semantic Scholar API](https://api.semanticscholar.org/api-docs/).

### Optional isolated experiments

Live coding agents can propose Python source and JSON parameters. In the interface, open the experiment artifact and review the exact SHA-256 source. The application stages approved artifacts for the next round. A failed experiment keeps its logs or failure message. Start a new artifact when revising source.

To enable execution, build the worker image with Linux containers and run the application directly on a trusted local machine with Docker CLI access:

```sh
docker build -f Dockerfile.worker -t researchgenius-worker:local .
RG_WORKER_IMAGE=researchgenius-worker:local python -m app.server
```

In PowerShell, set `$env:RG_WORKER_IMAGE='researchgenius-worker:local'` before starting Python. The worker has NumPy, SciPy, SymPy, Pandas, and Matplotlib and runs with CPU, memory, process, time, and output limits. It has no network or host mounts. Parameters enter the script as `PARAMS`; use stdout for numerical results. The exact built image ID is recorded. The UI plots the bundled example; generated plots and file attachments require a future artifact export path.

### Docker Compose

```sh
docker compose up --build
```

Docker Compose requires Docker with Linux containers. Open [http://127.0.0.1:8765](http://127.0.0.1:8765) after startup. Use `docker compose down` to stop the service. The named volume preserves your research data. For real provider routes, set `RG_DOCKER_MODEL_CONFIG=./models.json` and supply provider variables via the Compose environment. The Compose service is configured for demo arithmetic and generates reviewable artifacts. Use the standalone workflow above to execute approved generated artifacts. The application container has no Docker socket.

## Extending the platform

- Add a provider in `app/providers.py` by registering its base URL and credential environment variable. For a new protocol, translate `complete()` to text and input/output usage and add adapter contract tests.
- Add a specialist to `ROLES` and `TASKS`, assign its stage in `Workbench.explore()`, and define a deterministic demo response. Keep tool access explicit and record its evidence.
- Add a migration as the next numbered SQL file in `app/migrations/`. Use ordinary project-scoped queries for evidence and write related transitions in one transaction.

## Scientific and deployment limitations

Model outputs are proposals and reviews. Agreement among models is not scientific validation. A finite observation is scoped to its inputs. The platform records speculation, support, contradictions, unresolved findings, and precisely scoped mechanical observations. Formal proof checking with Lean is outside this release.

The supported domain is mathematics. The platform is a single-user local application with no authentication or tenant isolation. Run it on loopback and keep it off the public internet. A shared deployment needs authentication, authorization, queue and worker isolation, and secret management. Treat generated Python as untrusted even with container limits and inspect it before approval.

## Roadmap

- Add an authenticated multi-user deployment, managed workers, and richer queue recovery.
- Add Lean verification with explicit toolchain provenance.
- Add publication-quality experiment artifact export and deeper scholarly provenance.
- Add more scientific workflow types and deterministic, reproducible benchmark projects.

## Contributing

Create a branch, keep changes scoped, and include reproduction steps for workflow changes. Run:

```sh
python -m unittest discover -s tests -v
node --check web/app.js
node --check web/icons.js
```

Test against an empty database and the bundled example. Tests use synthetic transports for provider contracts and loopback for the HTTP integration. GitHub Actions runs the suite on pull requests and pushes.

Released under the [MIT License](LICENSE).

