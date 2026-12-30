#!/usr/bin/env python3
"""
OpenDossier Safe Data Layer Health Monitor & 2-Strike Quarantine Engine ($0, stdlib only).

Probes all registry sites (scripts/sources.json), 16 keyless feeds, and core keyless APIs.
Implements bounded Safe Data Layer automation (docs/self-updating-opendossier-design.md):
  1. Tracks per-domain consecutive DEAD strikes in scripts/source_health.json.
  2. 5% blast-radius circuit breaker: if >5% of sites fail in one run, aborts pruning and
     does not increment strikes (guards against runner/ISP outages).
  3. Quarantines a site from sources.json ONLY after 2 consecutive DEAD runs AND ONLY if
     all registry invariants (>=10 sites/region, >=10 tier 1-2 sites across >=3 regions/pack,
     NA < 35%) still hold after removal.
  4. Never auto-adds new domains (additions strictly require a reviewed PR).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
import opendossier_engine as eng  # noqa: E402
import opendossier_sources as ds  # noqa: E402
import verify_sources as vs  # noqa: E402

DEFAULT_HEALTH_PATH = SCRIPTS_DIR / "source_health.json"
DEFAULT_SOURCES_PATH = SCRIPTS_DIR / "sources.json"

CORE_API_PROBES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("HN Algolia API", "https://hn.algolia.com/api/v1/search?query=postgres&hitsPerPage=1", None),
    ("Stack Overflow API", "https://api.stackexchange.com/2.3/search/advanced?q=postgres&site=stackoverflow&pagesize=1", None),
    ("Lobste.rs", "https://lobste.rs/search?q=postgres&what=stories&order=relevance", None),
    ("endoflife.date", "https://endoflife.date/api/python.json", None),
    ("OSV.dev API", "https://api.osv.dev/v1/query", {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.32.3"}),
    ("Wikipedia API", "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=python&srlimit=1&format=json", None),
    ("arXiv API", "https://export.arxiv.org/api/query?search_query=all:transformer&max_results=1", None),
    ("Polymarket Gamma API", "https://gamma-api.polymarket.com/public-search?q=ai&limit_per_type=1", None),
]


def check_registry_invariants(sites: list[dict[str, Any]], regions: dict[str, Any], packs: dict[str, Any]) -> list[str]:
    """Return list of violated registry invariants (empty means valid)."""
    violations: list[str] = []
    if not sites:
        return ["registry has zero sites"]
    for region in regions:
        cnt = sum(1 for s in sites if s.get("r") == region)
        if cnt < 10:
            violations.append(f"region '{region}' dropped below 10 sites ({cnt})")
    na_cnt = sum(1 for s in sites if s.get("r") == "na")
    if na_cnt / len(sites) >= 0.35:
        violations.append(f"NA region share reached {na_cnt / len(sites):.1%} (>= 35%)")
    for pack in packs:
        p_sites = [s for s in sites if pack in (s.get("p") or []) and int(s.get("t") or 3) <= 2]
        if len(p_sites) < 10:
            violations.append(f"pack '{pack}' dropped below 10 tier 1-2 sites ({len(p_sites)})")
        if len({s.get("r") for s in p_sites}) < 3:
            violations.append(f"pack '{pack}' dropped below 3 distinct regions")
    return violations


def evaluate_quarantine(
    registry: dict[str, Any],
    health_state: dict[str, Any],
    site_rows: list[dict[str, Any]],
    max_dead_ratio: float = 0.05,
    strikes_threshold: int = 2,
    run_date: str = "",
) -> dict[str, Any]:
    """Pure decision function for 2-strike Safe Data Layer quarantine + 5% blast-radius guard."""
    today = run_date or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    total_sites = len(site_rows)
    dead_domains = sorted(r["domain"] for r in site_rows if r.get("status") == "DEAD")
    dead_ratio = (len(dead_domains) / total_sites) if total_sites else 0.0

    prev_strikes: dict[str, int] = dict(health_state.get("strikes") or {})
    if total_sites > 0 and dead_ratio > max_dead_ratio:
        return {
            "date": today,
            "total_sites": total_sites,
            "dead_count": len(dead_domains),
            "dead_ratio": round(dead_ratio, 4),
            "circuit_breaker_tripped": True,
            "new_strikes": prev_strikes,
            "quarantined": [],
            "protected_by_invariant": [],
            "first_strike": [],
            "updated_sites": list(registry["sites"]),
        }

    dead_set = set(dead_domains)
    new_strikes: dict[str, int] = {}
    first_strike: list[str] = []
    candidates: list[str] = []

    for r in site_rows:
        dom = r["domain"]
        if dom in dead_set:
            st = int(prev_strikes.get(dom, 0)) + 1
            new_strikes[dom] = st
            if st >= strikes_threshold:
                candidates.append(dom)
            else:
                first_strike.append(dom)
        # Live sites automatically reset to 0 (omitted from strikes map)

    # Apply quarantine one candidate at a time, preserving all registry invariants
    current_sites = list(registry["sites"])
    quarantined: list[dict[str, Any]] = []
    protected: list[str] = []

    for dom in sorted(candidates):
        proposed = [s for s in current_sites if s["d"] != dom]
        if not check_registry_invariants(proposed, registry["regions"], registry["packs"]):
            removed_entry = next((s for s in current_sites if s["d"] == dom), {"d": dom})
            current_sites = proposed
            quarantined.append(removed_entry)
            new_strikes.pop(dom, None)
        else:
            protected.append(dom)

    return {
        "date": today,
        "total_sites": total_sites,
        "dead_count": len(dead_domains),
        "dead_ratio": round(dead_ratio, 4),
        "circuit_breaker_tripped": False,
        "new_strikes": new_strikes,
        "quarantined": quarantined,
        "protected_by_invariant": protected,
        "first_strike": sorted(first_strike),
        "updated_sites": current_sites,
    }


def probe_core_apis() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name, url, payload in CORE_API_PROBES:
        if payload is not None:
            code, _, err = eng.http_json(url, method="POST", payload=payload, timeout=12)
        else:
            code, _, err = eng.http_text(url, timeout=12)
        results.append({
            "api": name,
            "ok": code == 200,
            "status": "OK" if code == 200 else "FAIL",
            "detail": f"HTTP {code}" if code else err,
        })
    return results


def render_summary_md(decision: dict[str, Any], feeds: list[dict[str, Any]], apis: list[dict[str, Any]]) -> str:
    failed_feeds = [f for f in feeds if f.get("status") == "FAIL"]
    failed_apis = [a for a in apis if not a.get("ok")]
    lines = [
        f"# OpenDossier Weekly Health Report ({decision['date']})",
        "",
        f"- **Registry sites probed:** {decision['total_sites']} (`{decision['dead_count']}` DEAD, `{decision['dead_ratio']:.1%}`)",
        f"- **5% circuit breaker:** {'TRIPPED (no strikes updated, no pruning applied)' if decision['circuit_breaker_tripped'] else 'OK'}",
        f"- **2-strike quarantined & pruned:** {len(decision['quarantined'])}",
        f"- **1-strike watch list:** {len(decision['first_strike'])}",
        f"- **Protected by registry invariants (needs manual replacement PR):** {len(decision['protected_by_invariant'])}",
        f"- **Keyless feeds:** {len(feeds)} checked | {len(failed_feeds)} FAIL",
        f"- **Core keyless APIs:** {len(apis)} checked | {len(failed_apis)} FAIL",
        "",
    ]
    if decision["quarantined"]:
        lines.append("## Quarantined Sites (2 consecutive DEAD runs)")
        for s in decision["quarantined"]:
            lines.append(f"- `{s['d']}` ({s.get('n', '')}, region `{s.get('r', '')}`, tier {s.get('t', '')})")
        lines.append("")
    if decision["protected_by_invariant"]:
        lines.append("## Dead Sites Protected by Registry Invariants (Replacement Needed)")
        for d in decision["protected_by_invariant"]:
            lines.append(f"- `{d}` (2+ DEAD strikes; replace with an active site in the same region/pack via PR)")
        lines.append("")
    if failed_feeds or failed_apis:
        lines.append("## Failed Feeds / Core APIs (Parser or Upstream Drift)")
        for f in failed_feeds:
            lines.append(f"- **Feed FAIL:** `{f['feed']}` ({f['region']}) — {f.get('error', 'unknown error')}")
        for a in failed_apis:
            lines.append(f"- **Core API FAIL:** `{a['api']}` — {a.get('detail', 'unknown error')}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenDossier weekly Safe Data Layer health monitor & 2-strike quarantine")
    ap.add_argument("--apply", action="store_true", help="Write updated source_health.json and prune 2-strike DEAD sites from sources.json")
    ap.add_argument("--skip-sites", action="store_true", help="Skip probing the 452 registry sites (check feeds & core APIs only)")
    ap.add_argument("--term", default="postgres", help="Sample term for keyless feed checks")
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--max-dead-ratio", type=float, default=0.05)
    ap.add_argument("--strikes", type=int, default=2)
    ap.add_argument("--health-file", default=str(DEFAULT_HEALTH_PATH))
    ap.add_argument("--sources-file", default=str(DEFAULT_SOURCES_PATH))
    ap.add_argument("--summary-md", default="", help="Write Markdown health summary to this path")
    ap.add_argument("--json-out", default="", help="Write structured JSON health report to this path")
    args = ap.parse_args()

    sources_path = Path(args.sources_file)
    health_path = Path(args.health_file)
    raw_sources = json.loads(sources_path.read_text(encoding="utf-8"))
    health_state = json.loads(health_path.read_text(encoding="utf-8")) if health_path.exists() else {"strikes": {}, "quarantined_history": []}

    site_rows: list[dict[str, Any]] = []
    if not args.skip_sites:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            site_rows = list(ex.map(lambda s: vs.check_site(s, args.timeout), raw_sources["sites"]))

    feeds = vs.check_feeds(args.term)
    apis = probe_core_apis()
    decision = evaluate_quarantine(
        raw_sources, health_state, site_rows,
        max_dead_ratio=args.max_dead_ratio,
        strikes_threshold=args.strikes,
    )

    if args.apply and not args.skip_sites:
        new_health = {
            "last_run": decision["date"],
            "total_sites": len(decision["updated_sites"]),
            "dead_last_run": decision["dead_count"],
            "circuit_breaker_tripped": decision["circuit_breaker_tripped"],
            "strikes": decision["new_strikes"],
            "quarantined_history": (
                (health_state.get("quarantined_history") or [])
                + [{"date": decision["date"], "domain": s["d"], "region": s.get("r", ""), "name": s.get("n", "")} for s in decision["quarantined"]]
            )[-100:],
        }
        health_path.write_text(json.dumps(new_health, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if decision["quarantined"]:
            updated_reg = dict(raw_sources)
            updated_reg["sites"] = decision["updated_sites"]
            sources_path.write_text(json.dumps(updated_reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary_md = render_summary_md(decision, feeds, apis)
    if args.summary_md:
        Path(args.summary_md).write_text(summary_md, encoding="utf-8")
    if args.json_out:
        payload = {
            "decision": {k: v for k, v in decision.items() if k != "updated_sites"},
            "feeds": feeds,
            "apis": apis,
        }
        Path(args.json_out).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(summary_md)
    has_drift = any(f["status"] == "FAIL" for f in feeds) or any(not a["ok"] for a in apis) or bool(decision["protected_by_invariant"])
    return 2 if has_drift else 0


if __name__ == "__main__":
    raise SystemExit(main())
