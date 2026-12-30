# Engines: setup, health checks and fixes

Run `python scripts/opendossier_engine.py --doctor` to inspect every core keyless backend and
optional local `$0` accelerator in one table. Add `--strict-local` if you want missing local
Docker/CLI accelerators to return a non-zero exit code.

Everything here is strictly `$0`: self-hosted, local, or keyless. The engine makes **zero LLM calls**
and removes paid/model API keys and cookies before spawning any subprocess.

## 1. Core Keyless Backends (Zero Setup — Python 3.10+ Stdlib Only)

These run automatically on Linux, macOS, and Windows with no installs, Docker containers, or accounts:

| Backend | What it provides | Transport |
|---|---|---|
| Hacker News Algolia + Items API | Stories + **verbatim top practitioner comments** with direct item URLs | keyless HTTPS |
| GitHub REST API fallback | Repo stars, forks, open issues, latest releases, peer discovery (60 req/hr; auto-upgrades to 5,000 req/hr when `gh` is signed in) | keyless HTTPS |
| Package Registries (10 ecosystems) | Live latest versions, release dates, downloads across npm, PyPI, crates.io, Go, RubyGems, pub.dev, Packagist, Hex, NuGet, Maven | keyless HTTPS |
| `endoflife.date` | Support cycles, LTS flags, EOL & expiring-soon warnings | keyless HTTPS |
| OSV.dev + FIRST EPSS + CISA KEV | Vulnerability advisories per exact version, exploit probability, known-exploited flag | keyless HTTPS |
| `deps.dev` OpenSSF Scorecards | Supply-chain security health scores per repository | keyless HTTPS |
| Stack Overflow & Lobste.rs | Engineering Q&A and curated practitioner links | keyless HTTPS |
| arXiv, OpenAlex, Europe PMC, Wikipedia | Preprints, scholarly literature, biomedical research, and reference context | keyless HTTPS |
| Regional & developer feeds | Qiita & Zenn (Japan), Juejin (China), Habr (Russian), DEV.to, programming.dev (Lemmy), GitLab, Stack Exchange, MDN, Web Platform Baseline, Hugging Face, OpenRouter | keyless HTTPS |
| Polymarket Gamma API | Implied `%` probabilities on active prediction markets matching current-event topics | keyless HTTPS |
| Cross-source clustering & `--compare` | Deduplicated multi-source corroboration tags (`CORROBORATED` / `SINGLE-SOURCE` / `THIN`) and balanced per-entity probes | local stdlib |
| Keyless page reader fallback | Direct HTTPS main-text extraction (with SSRF/private-host redirect protection) when self-hosted Firecrawl is not running | keyless HTTPS |

## 2. Optional Local `$0` Accelerators (Auto-Detected When Installed)

Install any subset to add full JS rendering, worldwide `site:` sweeps, Reddit hydration, and YouTube
transcripts — still strictly `$0`:

| Accelerator | What it adds | Auto-detection / Env Override | Health check |
|---|---|---|---|
| **SearXNG** *(local Docker)* | General metasearch, Reddit thread discovery (`site:reddit.com/r/`), and the 452-site **trusted worldwide sweep**; auto-selects unblocked engines from `/config` | `OPENDOSSIER_SEARXNG_URL` (default `http://127.0.0.1:8888`) | `curl "<url>/config"` |
| **Firecrawl v2** *(self-hosted Docker)* | Full-page JS-rendered Markdown + Reddit thread hydration (`/v2/scrape`, fallback `/v1/scrape`, sent with `X-Firecrawl-Mode: local`) | `OPENDOSSIER_FIRECRAWL_URL`, else `http://127.0.0.1:43127` (local relay) if healthy, else `http://127.0.0.1:3002` | `curl "<url>/health"` |
| **Firecrawl Local Tools** *(optional companion)* | Local search/browser/research helper endpoint | `OPENDOSSIER_FIRECRAWL_TOOLS_URL` (default `http://127.0.0.1:3015`) | `curl "<url>/health"` |
| **`gh` CLI** *(free GitHub login)* | Upgrades GitHub API quota from 60 to 5,000 req/hr | `gh` on `PATH` (signed in) | `gh auth status` |
| **`yt-dlp` CLI** | Keyless YouTube discovery + parallel English WebVTT transcript extraction (`--sub-langs en,en-orig,en-US`) | `yt-dlp` on `PATH` | `yt-dlp --version` |
| **`argo-search` CLI** | Multi-engine engineering web search | `argo-search` on `PATH` | `argo-search --version` |
| **`agent-reach` CLI** | Keyless web search/read & platform companion | `agent-reach` on `PATH` | `agent-reach doctor --text` |
| **OpenSEO Local** *(Step 4 optional)* | Local site audits, crawlability, and SEO analysis | `OPENDOSSIER_OPENSEO_URL` (default `http://127.0.0.1:5187`) | `curl -I "<url>/"` |
| **Desktop GUI tools** *(Step 4 optional)* | Native app/emulator inspection when no URL/API exists (`agent-desktop` accessibility tree; optional local open-source screen agents `localdive`, `divemakeup`, `deskdive`) | Auto-detected on `PATH` by `--doctor` | `python scripts/opendossier_engine.py --doctor` |
| **FreeLLMAPI / Ollama / Frontier API** *(opt-in router)* | Opt-in `--synthesize`, `--second-opinion`, or headless `evolve.py --headless-draft` via `scripts/llm_router.py` (never used in normal `$0` search runs). Supports OpenAI, Claude, Gemini, DeepSeek, GLM, MiniMax, local `FreeLLMAPI` (`127.0.0.1:8319/v1` / `:3031` / `:3001` / `:8318`), and Ollama (`127.0.0.1:11434/v1`) | `OPENDOSSIER_LLM_PROVIDER`, `OPENDOSSIER_LLM_BASE_URL`, `OPENDOSSIER_LLM_API_KEY`, `OPENDOSSIER_FREELMAPI_URL`, `OPENDOSSIER_FREELMAPI_KEY` | `python scripts/llm_router.py --probe` |
| **Custom hook** *(optional)* | External keyless pulse script if explicitly configured | `OPENDOSSIER_LAST30DAYS_SCRIPT` (unset by default; never required) | — |

Optional local Docker Compose (`SearXNG` on `127.0.0.1:8888` + `FreeLLMAPI` on `127.0.0.1:8319`):

```bash
docker compose --env-file ~/.config/opendossier/freellmapi.env -f docker/docker-compose.yml up -d freellmapi
```

## Self-Update, Health & Telemetry

- **Safe self-update:** `python scripts/opendossier_engine.py --update` checks for a clean git working tree, fast-forwards (`git pull --ff-only`), runs Core Charter Tests, and automatically rolls back if tests fail. Disable the cached 24h update check with `OPENDOSSIER_NO_UPDATE_CHECK=1`.
- **Anonymous local telemetry:** `~/.config/opendossier/telemetry.jsonl` records only `{date, depth, packs, matched_by, elapsed_s, degraded_engines, cluster_count, corroborated_count}` (rotated at 500 lines; zero topics, URLs, or paths). Disable with `OPENDOSSIER_NO_TELEMETRY=1`.
- **Weekly Safe Data Layer health:** `python scripts/source_health.py --apply` (and `.github/workflows/health.yml`) enforces 2-strike consecutive `DEAD` quarantine with a 5% run-wide outage circuit breaker and registry invariant checks.
- **Self-improvement & benchmarks:** `python scripts/evolve.py` builds a sanitized `$0` Evolve Bundle; `python scripts/eval_golden.py` runs the 5-topic Layer-2 benchmark suite against `tests/golden_baseline.json`.

## Output & `$0` Verification

Written to `~/Documents/DeepResearch` (or `OPENDOSSIER_SAVE_DIR`, or `--out-dir`):

- `<slug>-<date>-raw.md`: full evidence dossier with rerun command
- `<slug>-<date>.json`: structured payload (`schema: opendossier.raw.v1`)
- `<slug>-<date>.html`: responsive offline visual HTML dossier (zero external CDN requests)
- `index.html`: offline searchable local report library

To verify a run spent `$0`, check the structured JSON: `cost_usd: 0.0`, `llm_calls_by_engine: 0`, and
`credentials_stripped` count.

## Troubleshooting

- **Firecrawl Docker returns 404 or falls back.** Self-hosted Firecrawl v2 exposes `/v2/scrape` on
  port `3002` (or a local relay on `43127`). Ensure the local Firecrawl Docker stack is running or set
  `OPENDOSSIER_FIRECRAWL_URL`. When stopped, OpenDossier automatically falls back to keyless direct fetching.
- **SearXNG slow or noisy on general or `site:` queries.** Some upstream engines (Brave, DuckDuckGo
  HTML, Startpage) rate-limit or CAPTCHA automated queries, while tiny crawlers (`mwmbl`) return
  off-topic results. OpenDossier inspects `/config`, selects `yahoo,bing,wikipedia` for general web
  and `yahoo` for `site:` and Reddit, and filters out results lacking topic terms. Override with
  `OPENDOSSIER_SEARXNG_ENGINES` or `OPENDOSSIER_SEARXNG_SITE_ENGINES`.
- **YouTube transcripts return `0/N`.** Pass `--sub-langs en,en-orig,en-US` (avoid non-English
  defaults that trigger HTTP 429). OpenDossier uses `yt-dlp` directly with an automatic `tv_embedded`
  fallback.
- **GitHub rate limit reached (HTTP 403).** Without `gh`, GitHub's keyless REST API allows 60 req/hr
  per IP. Install `gh` and run `gh auth login` (free) to unlock 5,000 req/hr.
- **Windows encoding.** Set `PYTHONUTF8=1`. Pass CLI JSON arguments via files or argv lists rather
  than shell-escaped strings.
