<!-- mcp-name: io.github.chaw1/datakeel -->
<p align="center"><img src="web/public/favicon.svg" width="56" height="56" alt="" /></p>
<h1 align="center">Datakeel</h1>
<p align="center"><strong>Verifiable Data &amp; Controlled Action Plane</strong></p>
<p align="center">A local-first workspace to deliver verifiable datasets, trace metrics to evidence, and operate agents with frozen plans, human approval gates and measurable evaluations.</p>

<p align="center">
  <a href="https://pypi.org/project/datakeel/"><img alt="PyPI" src="https://img.shields.io/pypi/v/datakeel?color=2459a8" /></a>
  <a href="https://datakeel.jiawis.com/"><img alt="Website" src="https://img.shields.io/badge/docs-datakeel.jiawis.com-2459a8" /></a>
  <a href="https://github.com/chaw1/datakeel/releases"><img alt="Release" src="https://img.shields.io/github/v/release/chaw1/datakeel?color=2459a8" /></a>
  <a href="https://github.com/chaw1/datakeel/actions/workflows/ci.yml"><img alt="Quality gates" src="https://github.com/chaw1/datakeel/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-2459a8" /></a>
  <a href="LICENSE"><img alt="License Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-536a1c" /></a>
</p>

<p align="center">
  <a href="README.zh.md">简体中文</a> ·
  <a href="https://datakeel.jiawis.com/">Website</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/DATASET_DELIVERY.md">5-min leakage &amp; delivery guide</a> ·
  <a href="docs/DEMO.en.md">Guided tour</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

![Review street photos, spot a missing pedestrian label, check a sales figure and inspect an approval request](docs/images/demo-walkthrough.gif)

*In 18 seconds, follow a street photo from the [review queue](docs/images/ui-evidence-en.png) to its annotations, then check a metric and an approval request. [Photo credits](docs/DEMO_PHOTOS.md)*

Try it yourself in five minutes. [Find the same forklift photo in training and test, then verify the corrected delivery offline](docs/DATASET_DELIVERY.md).

Did the supplier fix the duplicates? Run this example from the v0.30.0 checkout to compare both deliveries and generate a supplier note and an internal checklist.

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl --before docs/samples/recheck-batch-1.jsonl --out recheck-case
```

Both fictional revisions report two leakage pairs, yet the note shows one still present, one new and one no longer present. Send only `recheck-case/return-note.md`; human judgements stay `unknown` in `case.json` until you record them, and exit `0` means compared, not accepted. [Review a resubmission as a case](docs/RECHECK.md#review-a-resubmission-as-a-case) · [First recheck as a receiver](docs/RECHECK_RECEIVER.md)

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). To reproduce the photos above, run this from the repository root. The demo starts the API, worker and web UI with local SQLite and an offline model provider.

```bash
uv sync --locked && uv run datakeel demo
# Web UI:   http://127.0.0.1:8765
# API docs: http://127.0.0.1:8765/api/docs
# Ctrl+C stops both processes.
```

In **Evidence**, click **Find pedestrian annotation gaps** and open `val/quebec-winter/image.jpg`. Three cars have boxes. Can you spot the pedestrian on the left? [Guided tour](docs/DEMO.en.md)

For the latest published version, run `uvx datakeel demo`. Its samples may differ from this checkout.

<details>
<summary>Run the demo and queries from the command line</summary>

```bash
uv run datakeel demo --once
uv run datakeel ask '上个季度华东区零售额是多少' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel ask '退货率为什么上升' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel ask '上个季度营业额是多少' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel export --format openlineage --output events.json
uv run datakeel export --format croissant --output croissant.json
```

Eight street photographs appear at different resolutions in 21 JPEGs. A 22nd file simulates an interrupted upload. Four validation images deliberately omit pedestrian boxes and one lacks the entire annotation file. The marina review, business metrics and knowledge graph use simulated records.

</details>

## Three lanes, one workspace

Start in **Focused view** with 11 core modules. Choose **All modules** to show every sidebar entry; opening an advanced page keeps its entry visible even in Focused view. `⌘K / Ctrl+K` finds objects and modules in either view, and existing deep links stay available.

The workbench lists active queues first. Open a dataset to check its facts, or choose **Evidence** to compare samples. On narrow screens, expand **Filters and sorting** to open a saved slice. Use `J` and `K` in sample details to move between results, then `Esc` to return to the list. If you change the selection after preparing a deletion, follow the plan link to review the original files separately in **Approvals**. In **Annotation workbench**, opening a sample gives the editor the full task area.

| Lane | Start here | Expand when needed |
| --- | --- | --- |
| **Data Delivery & QA** | Workbench, Data library, Evidence, Data quality | Labeling, Quality rules, Catalog, Data assets, Standards, Custom operators |
| **Metrics & Knowledge** | Ask data, Knowledge graph, Ontology | Follow metric answers and graph assertions back to their sources |
| **Agents, Workflows & Ops** | Agent, Approvals, Workflows, Traces | Run records, Memory |

## v0.30.0 · Recheck supplier deliveries

Compare a batch with a saved receipt using `audit --baseline`. Keep the supplier note separate from internal findings with `recheck-case`, then use `recheck-summary` to review multiple rounds and flag conflicting judgments.

[Try two rounds with sample data](docs/RECHECK_RECEIVER.md) · [Download the GitHub release](https://github.com/chaw1/datakeel/releases/tag/v0.30.0)

## More features

- **Official GitHub Action & zero-dep ecosystem interop.** Drop `uses: chaw1/datakeel@v0.30.0` into PRs to audit folders, COCO, YOLO, FiftyOne (`--format fiftyone`), Hugging Face `imagefolder` (`--format hf-imagefolder`), Parquet, or LeRobot v2.1/v3.0 episodes, or verify Ed25519 delivery bundles (`mode: reconcile`), with `GITHUB_STEP_SUMMARY` reports and sticky PR comments. [GitHub Action](docs/GITHUB_ACTION.md) · [Public audit report](docs/PUBLIC_AUDIT_BENCHMARK.md) · [GHCR & Live Demo](docs/LIVE_DEMO.md)

- **MCP 2.0 & Protected Evidence Gateway.** Connect over `streamable-http` (or stdio / legacy SSE), narrow tools with `--profile` and `--dataset`, discover version-pinned evidence via `find_evidence_refs` (`resource_link`) and `get_trace_tree`, or enforce per-user RS256 JWT / RFC 9728 read-only authorization. MCP prepares action plans; approval and execution stay in the Web UI or CLI. [MCP guide](docs/MCP.md) · [Protected MCP](docs/MCP_PROTECTED_EVIDENCE.md)
- **Zero-friction local & CI auditing.** Use an Ollama-compatible loopback endpoint without an API key, or run offline CI gates across folders, Parquet, LeRobot v2.1/v3.0 multi-camera episodes, and stratified corpus-shift drift. Failed quality or leakage gates return a nonzero exit code. [Local models](docs/AGENT.md#local-openai-compatible-models) · [LeRobot audit](docs/EPISODE_AUDIT.md) · [Corpus shift](docs/CORPUS_SHIFT.md)
- **Offline Ed25519 DSSE attestations & EU AI Act drafts.** Sign immutable releases offline as in-toto Statement v1 / DSSE bundles, verify payloads and signatures with streaming `datakeel reconcile --attestation`, and emit EU AI Act Article 53 transparency summary drafts. [Release attestation](docs/RELEASE_EVIDENCE.md)
- **Agent Ops, Flow-Security & research labs.** Inspect OTLP execution trees, cached tokens/cost, Flow-Security capability policies, Conformal routing calibration, DeCoLe label suspicion ranking, SQLWitness metric counterexamples, CHyD faithful spans, and FadeMem decay. Benchmark with `eval-intents`, export redacted `agent export-golden` drafts, and adapt via HITL rejection replanning, Page-Aware Copilot, and `$DATAKEEL_HOME/{agents,workflows}/*.yaml`. [Evaluation guide](docs/EVALUATION.md) · [Flow-Security](docs/FLOW_SECURITY.md)

```bash
# Bring your own dataset (images, COCO, YOLO, FiftyOne, HF imagefolder, Parquet, or LeRobot) into a zero-DB CI gate.
uvx datakeel audit ./my-dataset --fail-on-leakage --fail-under 80
# Offline planner benchmark; no API key or live model needed.
uvx datakeel eval-intents --json
```

With Ollama serving the installed `llama3.2` model and an initialized Datakeel home:

```bash
DATAKEEL_OPENAI_BASE_URL=http://127.0.0.1:11434/v1 uv run datakeel agent chat "List my datasets"
```

Loopback inference defaults to $0 in model accounting, excluding hardware and energy; custom local prices are configurable. The model must support the chat/tool protocol used by your workflow.

## What you can do

| Workflow | What you can verify | Guide |
| --- | --- | --- |
| Detect train/test image leakage & verify delivery | Download the 3-image sample, catch exact/dHash duplicates across splits, save a 2-image corrected version, and verify offline with `datakeel reconcile`. | [5-min leakage & delivery guide](docs/DATASET_DELIVERY.md) |
| Gate PRs with GitHub Action | Drop `uses: chaw1/datakeel@main` into CI to audit CV, FiftyOne, HF `imagefolder`, Parquet, or LeRobot datasets and verify Ed25519 delivery bundles. | [GitHub Action](docs/GITHUB_ACTION.md) · [Public audit report](docs/PUBLIC_AUDIT_BENCHMARK.md) · [Live Demo & GHCR](docs/LIVE_DEMO.md) |
| Review samples | Follow a candidate issue to a caption, annotation, image, or source event. Evidence distinguishes present, absent, and unknown. | [Evidence review](docs/DEMO.en.md#2-review-a-sample-and-create-a-version-2-minutes) |
| Prepare training data | Compare immutable versions, inspect split leakage, and export training sets in COCO, YOLO, Hugging Face, or JSONL formats as applicable. | [Training sets](docs/TRAINING.md) |
| Deliver a dataset | Sign a frozen release plan, download a reproducible package, and verify its manifest with `datakeel reconcile`. | [Dataset releases](docs/RELEASES.md) |
| Explain a business metric | Inspect its definition version, source fields, parameterized SQL, and time range. Ask for a breakdown or follow the metric to its lineage. | [Ask data](docs/ASK.md) |
| Review an Agent proposal | Inspect the affected objects, outbound scope, and cost. The Web UI and CLI handle approval and execution. | [Controlled actions](docs/ACTIONS.md) · [MCP](#mcp-and-models) |

The bilingual UI includes a keyboard-driven evidence review panel, global search with `⌘K / Ctrl+K`, and a contextual Copilot with `⌘J / Ctrl+J`. If you close Copilot or change context while its first conversation is being created, it keeps the unsent draft in this tab. Check the context before sending again. Reloading the page clears drafts. [UI design](docs/design/UI-DIRECTION-B.md)

For labeling production, audio and video processing, LLM dataset checks, knowledge graphs, and semantic catalog imports, use the [documentation hub](docs/README.md) or browse the [documentation site](https://datakeel.jiawis.com/docs/).

## Where Datakeel fits

Datakeel complements data warehouses and training frameworks by uniting three workflows that are usually stitched across separate tools:

| Dimension | Datakeel | Typical point-tool stack |
| --- | --- | --- |
| Deployment footprint | Local-first SQLite + loopback Web UI in two commands; scales to PostgreSQL + S3. | Separate clusters for data catalogs or hosted SaaS accounts for QA and labeling. |
| Visual QA & split leakage | Three-state evidence (`present` / `absent` / `unknown`), visual review, and cross-split dHash / SimHash / exact leakage checks. | Split across separate inspection tools (FiftyOne), labeling UIs (Label Studio), and ad-hoc scripts. |
| Reproducible dataset delivery | Digest-signed release plans, immutable SHA-256 manifests, and offline `datakeel reconcile` verification. | File version trackers (DVC) hash blobs without review sign-off or leakage proofs. |
| Traceable metric Q&A | Registered metric definitions, parameterized SQL, lineage links, and explicit clarification/refusal on ambiguity. | Free-form Text-to-SQL assistants generate unreviewed queries with no metric version binding. |
| Agent & MCP write safety | MCP 2.0 read/prepare gateway over stdio, Streamable HTTP or SSE; irreversible or outbound actions require human sign-off. | Generic database MCP connectors execute writes directly or lack digest-bound approval sheets. |

<details>
<summary>Frequently asked questions</summary>

- **Do I need cloud API keys or a database server to try Datakeel?** No. `uv run datakeel demo` reads the bundled photographs locally and uses SQLite and an offline model provider.
- **How does Datakeel catch train/test split leakage?** It computes exact hashes, 64-bit perceptual dHash, SimHash text fingerprints, and group keys across partitions, shows side-by-side matches for review, and records the checked proof inside the signed release manifest.
- **Can an MCP client delete data or change metrics autonomously?** No. Datakeel's MCP server never exposes approval or execution tools; humans review and sign the frozen plan digest in the Web UI or CLI.
- **Can a small team share one installation?** Yes. Switch to PostgreSQL and S3-compatible object storage behind Caddy or nginx + oauth2-proxy using the [deployment guide](docs/DEPLOYMENT.md).

</details>

## How it fits together

![Datakeel architecture showing API and worker entry points, domain contracts, and storage](docs/images/architecture-overview.svg)

Datakeel runs an API and a fenced worker over SQLite or PostgreSQL and local or S3-compatible storage. File versions have immutable SHA-256 manifests. Lineage rebuilds from append-only events, and external or irreversible actions require a person to approve the exact prepared plan. [Architecture](docs/ARCHITECTURE.md) · [Persistence schema](docs/PERSISTENCE_SCHEMA.md) · [API reference](docs/API_REFERENCE.md)

## MCP and models

Install the official **Agent Skill** in any Agent Skills client (`npx skills add chaw1/datakeel`) or as a Claude Code plugin (`/plugin install datakeel --marketplace chaw1/datakeel`) to expose audited offline `uvx datakeel` commands and human-approval guardrails automatically. [Agent Skill guide](docs/AGENT_SKILL.md)

Read a [dataset handoff](docs/MCP.md) with `datakeel context DATASET_ID` or `datakeel://datasets/{dataset_id}/context`. Try `annotation_quality.dataset_id` from `datakeel demo --once`. The reworked harbor batch still needs its own inspection. Use `--json` for the same version, review evidence and gaps in a script.

Try `datakeel precedents annotation DATASET_ID --code invalid_span` to see which earlier sample was edited and where its inspection was recorded. For an editable draft, `datakeel precedents production PROJECT_ID TASK_ID` shows [independently reviewed edits and unchanged examples](docs/PRODUCTION.md). Both reads leave the current task untouched.

The MCP 2.0 gateway exposes audited reads and action-plan preparation over local stdio, loopback Streamable HTTP (`/mcp`) or legacy SSE. Use the same `DATAKEEL_HOME` as the Web UI to work on the same datasets. [Controlled actions](docs/ACTIONS.md)

<details>
<summary>MCP client configurations</summary>

For a local stdio client such as Claude Desktop (`claude_desktop_config.json`) or Cursor (`.cursor/mcp.json`), replace the absolute paths:

```json
{
  "mcpServers": {
    "datakeel": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/datakeel",
        "run",
        "datakeel",
        "mcp"
      ],
      "env": {
        "DATAKEEL_HOME": "/absolute/path/to/datakeel/.datakeel"
      }
    }
  }
}
```

For the recommended gateway, run `uv run datakeel mcp --transport streamable-http --profile delivery` and connect to `http://127.0.0.1:8766/mcp`. Domain resources, governance prompts and read-only plan/workflow status share the selected scope. [MCP guide](docs/MCP.md)

For a legacy loopback SSE server, run `uv run datakeel mcp --transport sse --host 127.0.0.1 --port 8766`:

```json
{
  "mcpServers": {
    "datakeel": {
      "url": "http://127.0.0.1:8766/sse"
    }
  }
}
```

</details>

Optional real providers use `DATAKEEL_OPENAI_API_KEY` or `DATAKEEL_ANTHROPIC_API_KEY`, with optional `DATAKEEL_OPENAI_BASE_URL` or `DATAKEEL_ANTHROPIC_BASE_URL`. Built-in OpenAI-compatible routing and price tariffs cover OpenAI, **xAI Grok (`https://api.x.ai/v1`, `grok-4.3` / `grok-4.6` / `grok-4.7`)**, DeepSeek, Bailian, and local loopback endpoints. Keep secrets outside the repository and register custom model prices in [the price catalog](contracts/model-prices.yaml).

<details>
<summary>Connect xAI Grok API (OpenAI-compatible, text + visual evidence)</summary>

```bash
export DATAKEEL_OPENAI_API_KEY="$XAI_API_KEY"
export DATAKEEL_OPENAI_BASE_URL="https://api.x.ai/v1"
# Optional: enable tiered grok-4.3 -> grok-4.7 routing with same-provider fallbacks
export DATAKEEL_MODEL_ROUTING_FILE="contracts/routing/models-tiered.example.yaml"
uv run datakeel serve
```

</details>

Export sanitized OTLP/HTTP spans to a collector, Phoenix, or Langfuse with `uv run datakeel export-traces [--conversation-id <id>]`. [Trace export reference](docs/API_REFERENCE.md#opentelemetry-trace-export)

## Deploy and contribute

GitHub Releases carry the wheel, locked requirements, license notices, and SHA-256 checksums. For a shared installation, use the small-team deployment guide for the authenticated reverse proxy and PostgreSQL options. [Release files](https://github.com/chaw1/datakeel/releases) · [Deployment guide](docs/DEPLOYMENT.md) · [SQLite maintenance](docs/DATABASE_MAINTENANCE.md)

<details>
<summary>Run separate processes or build local artifacts</summary>

```bash
uv run datakeel db upgrade
uv run datakeel api --port 8765
# In a second terminal with the same storage and database environment:
uv run datakeel worker
```

A source build uses Python 3.12, uv, Node.js 22, and Rust 1.96. The build commands produce local artifacts.

```bash
make build-wheel
make build-image
docker run --rm -p 127.0.0.1:8765:8765 -v datakeel-data:/data datakeel:local
```

After building the image, Docker Compose can run the API, worker, migration job, and PostgreSQL on a loopback-only binding.

```bash
docker compose up -d
docker compose run --rm api demo --once
```

</details>

<details>
<summary>Run the repository quality gates</summary>

```bash
uv sync --locked
(cd web && npm ci)
uv run pre-commit install
make check
uv run python scripts/check_readme.py
bash scripts/ci-check.sh
```

CI runs gates, tests, and mutation checks on SQLite and PostgreSQL. For test inputs and guardrails, see [Verification](docs/VERIFICATION.md) and [Code standards](docs/CODE_STANDARDS.md).

</details>

[Contributing](CONTRIBUTING.md) · [Support](SUPPORT.md) · [Private security reports](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Citation](CITATION.cff)

Datakeel is licensed under [Apache-2.0](LICENSE). Dependency and bundled font terms are recorded in [Third-party notices](THIRD_PARTY_NOTICES.md) and [Frontend notices](web/public/THIRD-PARTY-LICENSES.txt).
