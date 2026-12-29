# devdeep

**Self-contained, strictly `$0` deep research as a universal [Agent Skill](https://agentskills.io).**

One standard-library Python engine run gathers live primary evidence across package registries, EOL
schedules, CVE/EPSS/KEV databases, GitHub, Hacker News (with verbatim practitioner quotes), Reddit,
YouTube (with English transcripts), Stack Overflow, Lobste.rs, arXiv, Polymarket, 16 regional developer
and knowledge feeds, and a 452-site worldwide trusted-source registry. The AI model in your current
session reads the dossier, closes any remaining gaps with free tools, and produces a responsive,
offline HTML report.

**Zero paid API keys. Zero hidden LLM calls. Works with any AI model, any agent harness, and any OS.**

---

## Why devdeep

- **Pay only for your AI model:** Every research backend is keyless, local, or self-hosted. Paid API
  keys, LLM credentials, and browser cookies are stripped from every engine subprocess (`cost_usd: 0.0`,
  `llm_calls_by_engine: 0`).
- **Works out of the box (zero installs beyond Python 3.10+):** Runs cleanly using Python's standard
  library alone, and automatically upgrades when optional free local accelerators (SearXNG, self-hosted
  Firecrawl v2, `gh`, `yt-dlp`, `argo-search`, `agent-reach`) are present.
- **Model-, agent-, and harness-agnostic:** Follows the open [Agent Skills](https://agentskills.io)
  specification — works identically in Claude Code, Codex CLI, Gemini CLI, Antigravity, OpenCode,
  Cursor, Pi, GitHub Copilot CLI, T3 Code, or directly from your terminal.
- **Primary-source & anti-hype rigor:** Live registry and GitHub numbers override stale blogs;
  findings are grouped into `CORROBORATED` vs `SINGLE-SOURCE` vs `THIN-EVIDENCE` clusters; recommendations
  are signal-weighted rather than mention-counted; counter-arguments and EOL/CVE risks are surfaced first.
- **Worldwide coverage:** Sweeps 452 curated sources across 8 regions (Europe, Asia, Africa, Oceania,
  Latin America, MENA, Global standards bodies, North America) plus non-English engineering feeds
  (Qiita, Zenn, Juejin, Habr) translated into the user's language.
- **Offline visual reports & local library:** Generates responsive single-file HTML reports (320px
  mobile to 4K desktop, light/dark mode, print-to-PDF, zero external CDNs) and an offline searchable
  library index (`~/Documents/DeepResearch/index.html`) with automatic recall of past related reports.

---

## What a Run Collects

| Layer | Sources (All `$0`) | Setup Required |
|---|---|---|
| **Update-sensitive truth** | 10 package registries (npm, PyPI, crates.io, Go, RubyGems, pub.dev, Packagist, Hex, NuGet, Maven), `endoflife.date`, OSV.dev advisories, FIRST EPSS, CISA KEV, OpenSSF Scorecards (`deps.dev`) | None (keyless) |
| **Code & peers** | GitHub repos, stars, issues, latest releases & peer discovery (`gh` CLI 5,000 req/hr or keyless REST API fallback) | None (optional `gh`) |
| **Community & quotes** | Hacker News stories + **verbatim top comments**, Stack Overflow, Lobste.rs, Polymarket implied `%` odds | None (keyless) |
| **Regional & knowledge feeds** | Qiita, Zenn (Japan), Juejin (China), Habr (Russian), DEV.to, programming.dev (Lemmy), GitLab, Stack Exchange, MDN, Web Platform Baseline, Hugging Face, OpenRouter, Wikipedia, OpenAlex, Europe PMC, arXiv | None (keyless) |
| **Cross-source synthesis** | Native evidence clustering (`CORROBORATED` vs `SINGLE-SOURCE`), multi-entity `--compare` scaffold, local report library recall | None (stdlib) |
| **Local `$0` accelerators** *(optional)* | **SearXNG** (metasearch, Reddit discovery, 452-site worldwide `site:` sweep), **self-hosted Firecrawl v2** (JS page rendering & Reddit hydration), **`yt-dlp`** (YouTube + English transcripts), **`argo-search`**, **`agent-reach`** | Optional auto-detected |

---

## Quick Install

### Option 1: Install via `skills` CLI (recommended)

```bash
npx skills add stabixa/devdeep
```

### Option 2: Clone directly into your agent's skills directory

```bash
git clone https://github.com/stabixa/devdeep.git ~/.agents/skills/devdeep
```

Then symlink (or copy) into any harness skill folder you use (`~/.claude/skills/devdeep`,
`~/.codex/skills/devdeep`, `~/.gemini/config/skills/devdeep`, `~/.config/opencode/skills/devdeep`, etc.).

### Verify Your Environment

```bash
python scripts/devdeep_engine.py --doctor
```

`--doctor` probes every core keyless API and detects any optional local `$0` accelerators on your machine.

---

## Usage

Ask your agent to run `devdeep` / "deep research" on any topic, or invoke the engine directly:

```bash
# Technical deep dive with live package, repo, and EOL checks
python scripts/devdeep_engine.py \
  --topic "Postgres connection pooling" \
  --packages "npm:pg,pypi:psycopg" \
  --products "postgresql" \
  --depth standard \
  --model "your-model-name"

# Head-to-head comparison with balanced per-entity probes
python scripts/devdeep_engine.py \
  --topic "Typesense vs Meilisearch" \
  --compare "Typesense,Meilisearch" \
  --repos "typesense/typesense,meilisearch/meilisearch" \
  --depth standard \
  --open
```

On Windows PowerShell, set `$env:PYTHONUTF8 = "1"` first.

---

## Personalization & Verification

```bash
# Learn your focus packs locally from existing agent chat history (never leaves your machine)
python scripts/build_profile.py

# Probe every registry site and keyless feed
python scripts/verify_sources.py --apis --term postgres

# Run the offline unit, security, and stress test suite
python -m unittest discover -s tests -v
```

The private focus profile (`~/.config/devdeep/profile.json`, see [profile.example.json](profile.example.json))
stores only pack names, weights, and subreddit names — never prompts, project names, or file paths — and
is git-ignored.

---

## Documentation

- [SKILL.md](SKILL.md) — Agent execution contract (Steps 1-6)
- [references/synthesis.md](references/synthesis.md) — Research modes, signal-weighted ranking, pitch-vs-pulse & pre-flight rules
- [references/engines.md](references/engines.md) — Core keyless backends, optional local Docker/CLI setup & troubleshooting
- [references/report-spec.md](references/report-spec.md) — JSON schema for synthesized HTML reports
- [references/sources.md](references/sources.md) — 452-site worldwide registry, 16 domain packs & focus profile guide
- [CONTRIBUTING.md](CONTRIBUTING.md) — How to add trusted sites, packs, feeds, or engine improvements

## License

[MIT](LICENSE)
