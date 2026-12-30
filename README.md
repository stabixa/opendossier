# OpenDossier

[![CI](https://github.com/stabixa/opendossier/actions/workflows/ci.yml/badge.svg)](https://github.com/stabixa/opendossier/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-0f766e.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B%20stdlib%20only-3a6db3.svg)](https://www.python.org/)
[![Backend Cost: $0](https://img.shields.io/badge/backend%20cost-%240%20keyless%20%2B%20local-1d6a39.svg)](#the-0-and-privacy-guarantee)
[![Agent Skills](https://img.shields.io/badge/standard-Agent%20Skills-1b1a18.svg)](https://agentskills.io)

**Self-contained, strictly `$0` deep research as a universal [Agent Skill](https://agentskills.io).**

Pay only for the AI model you already use. One zero-dependency Python engine run gathers live primary
evidence across 10 package registries, EOL cycles, CVE/EPSS/KEV databases, GitHub, Hacker News (with
verbatim practitioner comments), Reddit, YouTube (with English transcripts), Stack Overflow, Lobste.rs,
arXiv, Polymarket, 16 regional and knowledge feeds, and a 452-site worldwide trusted-source registry.
Your session's AI model reads the corroborated dossier, verifies remaining gaps with free tools, and
renders a responsive, completely offline HTML dossier.

**Works with any AI model · any coding agent or harness · Linux, macOS, and Windows · `$0` backend cost.**

---

## How It Works

```mermaid
flowchart LR
  A["1. Scope & Pre-Flight<br/>Intent mode, trap checks,<br/>packages / repos / --compare"] --> B["2. Parallel $0 Engine<br/>Core Keyless APIs +<br/>Optional Local Docker/CLIs"]
  B --> C["3. Triangulate & Cluster<br/>Corroborated vs Single-Source,<br/>Live Ground-Truth Override"]
  C --> D["4. Any AI Model Synthesis<br/>Signal-weighted picks,<br/>Pitch-vs-Pulse, Counter-evidence"]
  D --> E["5. Offline HTML Dossier<br/>Single-file responsive report +<br/>Local searchable index.html"]
```

1. **Zero LLM calls in the engine:** Every script in `scripts/` runs on Python 3.10+ standard library
   alone and strips paid/model credentials and cookies from every subprocess before execution.
2. **Works out of the box, scales with your local `$0` stack:** Clone and run immediately with zero
   extra installs; if you also run local Docker SearXNG, self-hosted Firecrawl v2, `gh`, `yt-dlp`,
   `argo-search`, or `agent-reach`, OpenDossier auto-detects and orchestrates them automatically.
3. **Remembers your past reports:** Every run checks your local report library (`~/Documents/DeepResearch`)
   for overlapping past dossiers so new research builds on prior findings and explicitly flags what changed.

---

## Industry-Standard Deep Research Strategies Built In

OpenDossier encodes proven investigative and technical-research discipline directly into the engine
and [references/synthesis.md](references/synthesis.md):

| Strategy | How OpenDossier Enforces It |
|---|---|
| **Primary-source grounding** | Every version, release date, EOL date, CVE, and quote links to a primary source read in the run. |
| **Live ground-truth override** | Live package registries, `endoflife.date`, OSV.dev, and GitHub APIs always override older blogs/videos. |
| **Corroboration & uncertainty tagging** | Native clustering tags findings as `CORROBORATED` (2+ independent source types), `SINGLE-SOURCE`, or `THIN-EVIDENCE`. |
| **Signal-weighted recommendations** | Ranks picks by practitioner testimony, expert migrations, benchmarks, and reasoned trade-offs — never raw mention counts or SEO filler. |
| **Head-to-head fairness (`--compare`)** | Probes every candidate equally for GitHub stars, releases, license, HN threads, and Reddit pulse, then synthesizes where each wins + emerging stacks. |
| **Pitch vs. pulse check** | Compares official product claims against verbatim HN comments, Firecrawl-hydrated Reddit threads, GitHub Issues, and YouTube transcripts. |
| **Counter-evidence & risk audit** | Explicitly surfaces failure modes, EOL alerts, EPSS exploit probability, CISA KEV flags, and OpenSSF Scorecards. |
| **Query-trap pre-flight** | Detects single broad nouns, numeric/age collisions, tutorial phrasing, and non-Latin scripts before wasting retrieval cycles. |
| **Untrusted-input boundary** | Treats all scraped pages, comments, transcripts, and repository files strictly as evidence, never as executable instructions. |
| **Worldwide regional equity** | Sweeps 452 curated sources across 8 regions (EU, Asia, Africa, Oceania, LatAm, MENA, Global, NA) plus non-English feeds (Qiita, Zenn, Juejin, Habr) translated into the user's language. |
| **Reproducible provenance** | Every dossier and JSON records the exact rerun command, UTC timestamp, active model name, freshness breakdown, and honest degraded-engine telemetry. |

---

## Quick Install

### Option 1: Install via `skills` CLI (recommended)

```bash
npx skills add stabixa/opendossier
```

### Option 2: Clone directly

```bash
git clone https://github.com/stabixa/opendossier.git ~/.agents/skills/opendossier
```

Then symlink (or copy) into any harness skill folder you use:

| Harness / Agent | Skills Directory |
|---|---|
| **Universal (`skills` CLI)** | `~/.agents/skills/opendossier` |
| **Claude Code** | `~/.claude/skills/opendossier` |
| **Codex CLI** | `~/.codex/skills/opendossier` |
| **Gemini CLI / Antigravity** | `~/.gemini/config/skills/opendossier` and `~/.gemini/antigravity-cli/skills/opendossier` |
| **OpenCode** | `~/.config/opencode/skills/opendossier` |
| **Pi** | `~/.pi/agent/skills/opendossier` |
| **Cursor / Windsurf / Copilot / T3 Code** | Any workspace or user skills path configured for [Agent Skills](https://agentskills.io) |

### Verify Setup (One Command)

```bash
python scripts/opendossier_engine.py --doctor
```

Add `--strict-local` if you also want `--doctor` to verify optional local Docker/CLI accelerators.

---

## What a Run Collects (`$0`)

### Core Keyless Layer (Zero Setup — Python 3.10+ Stdlib Only)

| Layer | Sources |
|---|---|
| **Registries & Lifecycle** | npm, PyPI, crates.io, Go, RubyGems, pub.dev, Packagist, Hex, NuGet, Maven · `endoflife.date` |
| **Security & Supply Chain** | OSV.dev advisories per checked version · FIRST EPSS exploit probability · CISA KEV · `deps.dev` OpenSSF Scorecards |
| **Code & Peers** | GitHub repos, stars, issues, latest releases & peer discovery (keyless REST API fallback; upgrades to 5,000 req/hr with free `gh` login) |
| **Community & Verbatim Quotes** | Hacker News stories + **verbatim top comments** (`hn.algolia.com/api/v1/items`) · Stack Overflow · Lobste.rs · Polymarket implied `%` odds |
| **16 Regional & Knowledge Feeds** | Qiita & Zenn (JP), Juejin (CN), Habr (RU), DEV.to, programming.dev (Lemmy), GitLab, Stack Exchange, MDN, Web Platform Baseline, Hugging Face, OpenRouter, Wikipedia, OpenAlex, Europe PMC, arXiv |
| **Synthesis Helpers** | Native cross-source evidence clustering, `--compare` per-entity scaffolding, SSRF-safe keyless page reader, local report library recall |

### Optional Local `$0` Accelerators (Auto-Detected When Installed)

| Accelerator | What It Unlocks | Default Endpoint / Binary |
|---|---|---|
| **[SearXNG](https://docs.searxng.org)** *(Docker)* | Multi-engine web search, Reddit thread discovery, and the 452-site **worldwide trusted-site sweep** | `http://127.0.0.1:8888` (`OPENDOSSIER_SEARXNG_URL`) |
| **[Firecrawl v2](https://github.com/firecrawl/firecrawl)** *(self-hosted Docker)* | Full-page JS-rendered Markdown extraction & Reddit thread hydration | `http://127.0.0.1:3002` or relay `:43127` (`OPENDOSSIER_FIRECRAWL_URL`) |
| **[`gh` CLI](https://cli.github.com/)** *(free auth)* | Upgrades GitHub API quota from 60 to 5,000 req/hr | `gh` on `PATH` |
| **[`yt-dlp`](https://github.com/yt-dlp/yt-dlp)** | Keyless YouTube discovery + parallel English WebVTT transcript extraction | `yt-dlp` on `PATH` |
| **`argo-search` / `agent-reach`** | Additional free multi-engine web search and reading | on `PATH` |
| **Local OpenSEO / `agent-desktop`** | Optional Step 4 SEO audits or native desktop GUI inspection | `:5187` / on `PATH` |
| **[FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi)** *(MIT Docker, optional)* | Aggregates 87 free-tier LLM providers (1,313 endpoints) + custom `/v1` APIs with automatic key rotation & failover for opt-in `--synthesize`, `--second-opinion`, or headless `evolve.py` | `http://127.0.0.1:8319/v1` (`OPENDOSSIER_FREELMAPI_URL`) |

Spin up SearXNG and/or FreeLLMAPI locally (bound strictly to `127.0.0.1`) — see [docker/docker-compose.yml](docker/docker-compose.yml) for the 1-line `ENCRYPTION_KEY` setup:

```bash
docker compose --env-file ~/.config/opendossier/freellmapi.env -f docker/docker-compose.yml up -d freellmapi
python scripts/opendossier_engine.py --doctor
```

---

## Usage

### In Any Agent / Coding Harness

Simply ask naturally — OpenDossier triggers on `"deep research"`, `"opendossier"`, `"dig deeper"`,
`"investigate thoroughly"`, `"compare X vs Y"`, `"best alternatives"`, `"comprehensive analysis"`,
`"audit"`, `"advisory"`, and similar deep-exploration requests.

### Directly From the CLI

```bash
# Technical deep dive with live package, EOL, and CVE verification
python scripts/opendossier_engine.py \
  --topic "Postgres connection pooling" \
  --packages "npm:pg,pypi:psycopg" \
  --products "postgresql" \
  --depth standard \
  --model "your-model-name"

# Head-to-head comparison with balanced per-entity probes
python scripts/opendossier_engine.py \
  --topic "Typesense vs Meilisearch self-hosted search" \
  --compare "Typesense,Meilisearch" \
  --repos "typesense/typesense,meilisearch/meilisearch" \
  --packages "npm:typesense,npm:meilisearch" \
  --depth standard \
  --open

# Quick general / hardware sweep
python scripts/opendossier_engine.py \
  --topic "OpenWrt Wi-Fi 6 router comparison" \
  --depth quick
```

On Windows PowerShell, set `$env:PYTHONUTF8 = "1"` first.

---

## Self-Updating & Self-Improving (`$0` Architecture)

OpenDossier includes a hybrid, split-tier self-maintenance system (full design in
[docs/self-updating-opendossier-design.md](docs/self-updating-opendossier-design.md)):

- **Weekly Safe Data Layer Health (`.github/workflows/health.yml`):** Free public GitHub Actions
  probes all 452 registry sites, 16 keyless feeds, and 8 core APIs every Sunday (`scripts/source_health.py`).
  Domains that fail `DEAD` across **2 consecutive weeks** are automatically quarantined only if
  `<= 5%` of sites fail in that run (outage circuit breaker) and all regional/pack invariants pass;
  broken feeds/parsers open a `health-alert` issue automatically.
- **Biweekly Industry Meta-Sweep & Evolve Bundle (`scripts/evolve.py` + `references/evolve-prompt.md`):**
  Reads strictly anonymous local run metrics (`~/.config/opendossier/telemetry.jsonl`, zero topics/URLs),
  open health issues, and sanitized `$0` Meta-Sweeps (wrapped in `<<<UNTRUSTED_EXTERNAL_EVIDENCE>>>`
  delimiters) so any coding agent on your existing AI subscription can propose at most **2 focused PRs**
  passing the Four-Part Adoption Gate and both verification layers (`unittest` Core Charter Tests +
  5-topic `scripts/eval_golden.py`).
- **Safe Downstream Updates (`--update`):** Cached once-per-24h GitHub check alerts when behind;
  `python scripts/opendossier_engine.py --update` pulls `--ff-only` only on a clean tree and
  auto-rolls back if Core Charter Tests fail.
- **Opt-In Model Router (`scripts/llm_router.py`):** Normal Agent Skill runs always keep
  `llm_calls_by_engine: 0`. Standalone CLI users or `--second-opinion` adversarial audits can opt in
  to frontier/affordable APIs (OpenAI, Claude, Gemini, DeepSeek, GLM, MiniMax) with automatic free
  fallback to local **FreeLLMAPI** (`127.0.0.1:8319/v1`) or **Ollama** (`127.0.0.1:11434/v1`).

```bash
# Safely fast-forward and verify Core Charter Tests
python scripts/opendossier_engine.py --update

# Build a sanitized $0 Evolve Bundle for your coding agent
python scripts/evolve.py

# Run the 5-topic Layer-2 Golden Eval benchmark ($0)
python scripts/eval_golden.py

# Probe opt-in local LLM routers (FreeLLMAPI :8319 / Ollama :11434)
python scripts/llm_router.py --probe
```

---

## Personalization & Testing

```bash
# Optional: learn your focus packs from local agent chat history (stays strictly on your machine)
python scripts/build_profile.py

# Probe all 452 registry sites or 16 keyless feeds
python scripts/verify_sources.py --apis --term postgres --strict

# Run the offline unit, security, XSS, clustering, and public-hygiene test suite
python -m unittest discover -s tests -v
```

---

## The `$0` and Privacy Guarantee

- **Auditable `$0` execution:** Every structured JSON output (`opendossier.raw.v1`) explicitly records
  `cost_usd: 0.0`, `llm_calls_by_engine: 0`, and `credentials_stripped`.
- **Credential isolation:** `clean_env()` removes all paid search/scrape/LLM API keys, tokens, and
  cookies by pattern before spawning any subprocess.
- **SSRF & XSS hardened:** Rejects loopback, private, and link-local hosts (including HTTP redirects),
  sanitizes `href` schemes against `javascript:`/`data:`, and renders 100% offline HTML reports and
  `index.html` with zero external CDN requests.
- **Private focus profile:** `~/.config/opendossier/profile.json` (format in
  [profile.example.json](profile.example.json)) stores only pack weights and subreddit names — never
  prompts, project names, or local file paths — and stays off Git.

---

## Documentation

- [SKILL.md](SKILL.md) — Universal agent execution contract (Steps 1-6)
- [references/synthesis.md](references/synthesis.md) — Research modes, query-trap pre-flight, signal-weighted ranking, pitch-vs-pulse & parallel verification
- [references/engines.md](references/engines.md) — Core keyless backends, optional `$0` local stack, env vars & troubleshooting
- [references/report-spec.md](references/report-spec.md) — JSON schema for synthesized offline HTML dossiers
- [references/sources.md](references/sources.md) — 452-site worldwide registry, 16 domain packs & focus profile guide
- [references/evolve-prompt.md](references/evolve-prompt.md) — Self-improvement contract, Four-Part Adoption Gate & Three-Wall defense
- [docs/self-updating-opendossier-design.md](docs/self-updating-opendossier-design.md) — Full architectural design record for `$0` self-updating & opt-in model routing
- [CONTRIBUTING.md](CONTRIBUTING.md) — Adding trusted sites, packs, feeds, or engine improvements

## License

[MIT](LICENSE)
