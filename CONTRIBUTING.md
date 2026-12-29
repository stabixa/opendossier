# Contributing to OpenDossier

Contributions are welcome — new trusted primary sources across underrepresented regions, new keyless
public feeds, parser/renderer fixes, and cross-platform improvements.

## Hard Rules

1. **Strictly `$0` and zero hidden LLM calls.** Every backend in `scripts/` must work without paid API
   keys, paid tiers, or model calls. Never introduce credentials that bypass `clean_env()`.
2. **Python 3.10+ standard library only.** Keep runtime scripts free of third-party `pip` dependencies
   so anyone can clone and run immediately.
3. **Model-, agent-, and OS-agnostic.** Do not hardcode harness-specific tools, personal machine paths,
   or OS-only shell assumptions in `SKILL.md`, `references/`, or `scripts/`.
4. **Offline, XSS-safe dossiers.** Generated HTML dossiers and `index.html` must work completely offline
   with zero external CDN requests and properly escaped content / sanitized URLs.
5. **Public repo hygiene.** Never commit personal profiles (`profile.json`), local research outputs,
   secrets, or personal machine paths.

## Adding Trusted Sites or Packs

1. Edit `scripts/sources.json` (see schema and inclusion criteria in [references/sources.md](references/sources.md)).
   - Prefer tier 1 primary docs, standards bodies, national CERTs, regulators, or tier 2 engineering blogs.
   - Keep sites grouped by region and preserve regional balance (no single region above 35% of sites).
2. Verify live reachability:
   ```bash
   python scripts/verify_sources.py --sites --region <region>
   ```
3. Run the full offline test suite:
   ```bash
   python -m py_compile scripts/*.py
   python -m unittest discover -s tests -v
   ```

## Submitting a Pull Request

- Keep changes focused and include offline unit tests in `tests/` for new parsers, clustering,
  rendering, or security guards.
- Confirm GitHub Actions CI passes on both Python 3.10 and 3.13.
