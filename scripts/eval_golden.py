#!/usr/bin/env python3
"""
OpenDossier Layer-2 Golden Eval Suite ($0, stdlib only).

Runs 5 fixed representative topics locally (including a pure-keyless zero-local simulation)
and compares against tests/golden_baseline.json to prove no upgrade regresses:
  - degraded == 0
  - cost_usd == 0.0 and llm_calls_by_engine == 0
  - corroborated clusters within -10% of baseline
  - wall-clock elapsed_s within +25% (or +15s jitter floor) of baseline

Usage:
  python scripts/eval_golden.py                          # compare against baseline
  python scripts/eval_golden.py --update-baseline        # refresh tests/golden_baseline.json
  python scripts/eval_golden.py --topics code-compare,pure-keyless
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
DEFAULT_BASELINE = REPO_ROOT / "tests" / "golden_baseline.json"

GOLDEN_TOPICS: list[dict[str, Any]] = [
    {
        "id": "code-compare",
        "topic": "Typesense vs Meilisearch self-hosted search",
        "compare": "Typesense,Meilisearch",
        "repos": "typesense/typesense,meilisearch/meilisearch",
        "packages": "npm:typesense,npm:meilisearch",
        "products": "",
        "depth": "quick",
        "pure_keyless": False,
    },
    {
        "id": "pkg-eol-cve",
        "topic": "Postgres connection pooling",
        "compare": "",
        "repos": "",
        "packages": "pypi:psycopg",
        "products": "postgresql",
        "depth": "quick",
        "pure_keyless": False,
    },
    {
        "id": "hardware-noncode",
        "topic": "OpenWrt Wi-Fi 6 router comparison",
        "compare": "",
        "repos": "",
        "packages": "",
        "products": "",
        "depth": "quick",
        "pure_keyless": False,
    },
    {
        "id": "i18n-regional",
        "topic": "Weblate vs Crowdin localization workflow",
        "compare": "Weblate,Crowdin",
        "repos": "",
        "packages": "",
        "products": "",
        "depth": "quick",
        "pure_keyless": False,
    },
    {
        "id": "pure-keyless",
        "topic": "Postgres connection pooling",
        "compare": "",
        "repos": "",
        "packages": "pypi:psycopg",
        "products": "postgresql",
        "depth": "quick",
        "pure_keyless": True,
    },
]


def _run_pure_keyless_case(case: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Run opendossier_engine.main() in-process with all optional local services/CLIs masked out."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import opendossier_engine as eng

    argv = [
        "opendossier_engine.py",
        "--topic", case["topic"],
        "--depth", case["depth"],
        "--model", "golden-eval",
        "--out-dir", str(out_dir),
    ]
    if case.get("packages"):
        argv += ["--packages", case["packages"]]
    if case.get("products"):
        argv += ["--products", case["products"]]

    env_patch = {"OPENDOSSIER_NO_TELEMETRY": "1", "OPENDOSSIER_NO_UPDATE_CHECK": "1"}
    with (
        mock.patch.dict(os.environ, env_patch, clear=False),
        mock.patch.object(eng, "SEARXNG_EXPLICIT", False),
        mock.patch.object(eng, "SEARXNG_URL", "http://127.0.0.1:1"),
        mock.patch.object(eng, "FIRECRAWL_EXPLICIT", False),
        mock.patch.object(eng, "FIRECRAWL_RELAY_URL", "http://127.0.0.1:1"),
        mock.patch.object(eng, "FIRECRAWL_LOCAL_URL", "http://127.0.0.1:1"),
        mock.patch.object(eng, "FIRECRAWL_LOCAL_TOOLS_URL", "http://127.0.0.1:1"),
        mock.patch.object(eng, "find_cmd", return_value=None),
        mock.patch.object(sys, "argv", argv),
    ):
        rc = eng.main()
    return _extract_metrics(case["id"], rc, out_dir)


def _run_subprocess_case(case: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(SCRIPTS_DIR / "opendossier_engine.py"),
        "--topic", case["topic"],
        "--depth", case["depth"],
        "--model", "golden-eval",
        "--out-dir", str(out_dir),
    ]
    for flag in ("compare", "repos", "packages", "products"):
        if case.get(flag):
            cmd += [f"--{flag}", case[flag]]
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["OPENDOSSIER_NO_TELEMETRY"] = "1"
    env["OPENDOSSIER_NO_UPDATE_CHECK"] = "1"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=180)
    return _extract_metrics(case["id"], proc.returncode, out_dir)


def _extract_metrics(case_id: str, exit_code: int, out_dir: Path) -> dict[str, Any]:
    jfiles = sorted(out_dir.glob("*.json"))
    if not jfiles:
        return {
            "id": case_id,
            "exit_code": exit_code,
            "cost_usd": -1.0,
            "llm_calls_by_engine": -1,
            "degraded": ["missing_json_output"],
            "elapsed_s": 0.0,
            "clusters": 0,
            "corroborated": 0,
            "feeds_items": 0,
            "html_ok": False,
        }
    data = json.loads(jfiles[-1].read_text(encoding="utf-8"))
    clusters = data.get("clusters") or []
    corr = sum(1 for c in clusters if c.get("corroboration") == "corroborated")
    html_p = Path(str((data.get("paths") or {}).get("html") or ""))
    return {
        "id": case_id,
        "exit_code": exit_code,
        "schema": data.get("schema", ""),
        "cost_usd": float(data.get("cost_usd", -1.0)),
        "llm_calls_by_engine": int(data.get("llm_calls_by_engine", -1)),
        "degraded": list(data.get("degraded") or []),
        "elapsed_s": float(data.get("elapsed_s") or 0.0),
        "clusters": len(clusters),
        "corroborated": corr,
        "feeds_items": len((data.get("feeds") or {}).get("items") or []),
        "packages": len(data.get("packages") or []),
        "comparison": len(data.get("comparison") or []),
        "html_ok": html_p.is_file() and (out_dir / "index.html").is_file(),
    }


def compare_against_baseline(
    results: list[dict[str, Any]],
    baseline: dict[str, Any],
    cluster_drop_tol: float = 0.10,
    latency_rise_tol: float = 0.25,
) -> tuple[bool, list[dict[str, Any]]]:
    """Evaluate benchmark results against baseline tolerances. Pure function for offline testing."""
    base_map = {r["id"]: r for r in (baseline.get("cases") or []) if isinstance(r, dict) and r.get("id")}
    rows: list[dict[str, Any]] = []
    all_passed = True

    for r in results:
        cid = r["id"]
        b = base_map.get(cid)
        failures: list[str] = []
        if r.get("exit_code") != 0:
            failures.append(f"exit_code={r.get('exit_code')}")
        if r.get("cost_usd") != 0.0:
            failures.append(f"cost_usd={r.get('cost_usd')}")
        if r.get("llm_calls_by_engine") != 0:
            failures.append(f"llm_calls={r.get('llm_calls_by_engine')}")
        if r.get("degraded"):
            failures.append(f"degraded={len(r['degraded'])}")
        if not r.get("html_ok"):
            failures.append("html_missing")

        if b:
            min_clusters = math.floor(int(b.get("clusters") or 0) * (1.0 - cluster_drop_tol))
            if int(r.get("clusters") or 0) < min_clusters:
                failures.append(f"clusters {r.get('clusters')} < floor {min_clusters}")
            base_corr = int(b.get("corroborated") or 0)
            if base_corr >= 2:
                min_corr = max(1, math.floor(base_corr * (1.0 - cluster_drop_tol)))
                if int(r.get("corroborated") or 0) < min_corr:
                    failures.append(f"corroborated {r.get('corroborated')} < floor {min_corr}")
            base_s = float(b.get("elapsed_s") or 0.0)
            if base_s > 0:
                max_s = max(base_s * (1.0 + latency_rise_tol), base_s + 15.0)
                if float(r.get("elapsed_s") or 0.0) > max_s:
                    failures.append(f"elapsed {r.get('elapsed_s')}s > ceiling {max_s:.1f}s")

        passed = not failures
        if not passed:
            all_passed = False
        rows.append({
            "id": cid,
            "passed": passed,
            "failures": failures,
            "current": r,
            "baseline": b,
        })
    return all_passed, rows


def render_markdown_table(rows: list[dict[str, Any]], all_passed: bool) -> str:
    lines = [
        f"### Golden Eval Suite Result: **{'PASS' if all_passed else 'FAIL'}**",
        "",
        "| Case | Status | Cost | Degraded | Clusters (Base) | Corroborated (Base) | Elapsed (Base) | Notes |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        c = row["current"]
        b = row["baseline"] or {}
        cl_s = f"{c['clusters']} ({b.get('clusters', '-')})"
        co_s = f"{c['corroborated']} ({b.get('corroborated', '-')})"
        el_s = f"{c['elapsed_s']}s ({b.get('elapsed_s', '-')}s)" if b else f"{c['elapsed_s']}s"
        notes = "; ".join(row["failures"]) if row["failures"] else "OK"
        lines.append(
            f"| `{row['id']}` | {'PASS' if row['passed'] else 'FAIL'} | `${c['cost_usd']:.2f}` | "
            f"{len(c.get('degraded') or [])} | {cl_s} | {co_s} | {el_s} | {notes} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenDossier Layer-2 Golden Eval Suite ($0)")
    ap.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="Baseline JSON path")
    ap.add_argument("--topics", default="", help="Comma-separated subset of topic IDs to run")
    ap.add_argument("--update-baseline", action="store_true", help="Write measured results into --baseline JSON")
    ap.add_argument("--json-out", default="", help="Write raw eval report JSON")
    ap.add_argument("--markdown-out", default="", help="Write PR-ready Markdown diff table")
    args = ap.parse_args()

    wanted = {t.strip() for t in args.topics.split(",") if t.strip()}
    selected = [c for c in GOLDEN_TOPICS if not wanted or c["id"] in wanted]
    if not selected:
        print(f"No matching golden topics in: {args.topics}", file=sys.stderr)
        return 1

    results: list[dict[str, Any]] = []
    for case in selected:
        print(f"[eval_golden] Running case '{case['id']}': {case['topic']}...", file=sys.stderr)
        with tempfile.TemporaryDirectory(prefix=f"od_eval_{case['id']}_") as td:
            out_dir = Path(td)
            res = _run_pure_keyless_case(case, out_dir) if case.get("pure_keyless") else _run_subprocess_case(case, out_dir)
            results.append(res)

    baseline_path = Path(args.baseline)
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {"cases": []}
    all_passed, rows = compare_against_baseline(results, baseline)

    if args.update_baseline:
        # Preserve untouched baseline cases when running a subset
        merged = {c["id"]: c for c in (baseline.get("cases") or []) if isinstance(c, dict) and c.get("id")}
        for r in results:
            merged[r["id"]] = r
        new_base = {
            "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cases": [merged[c["id"]] for c in GOLDEN_TOPICS if c["id"] in merged],
        }
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(new_base, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[eval_golden] Updated baseline -> {baseline_path}", file=sys.stderr)

    md = render_markdown_table(rows, all_passed)
    if args.markdown_out:
        Path(args.markdown_out).write_text(md, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({"passed": all_passed, "rows": rows}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(md)
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
