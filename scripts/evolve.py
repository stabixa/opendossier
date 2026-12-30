#!/usr/bin/env python3
"""
OpenDossier Zero-LLM Self-Improvement Coordinator (scripts/evolve.py).

Assembles a sanitized, prompt-injection-fenced Evolve Bundle ($0, zero LLM calls by default)
from four inputs so ANY coding agent harness (Claude Code, Codex, Gemini CLI, OpenCode, Cline,
T3 Code) or the opt-in scripts/llm_router.py can draft benchmark-verified upgrade PRs:
  1. Strictly anonymous local run telemetry (~/.config/opendossier/telemetry.jsonl)
  2. Open GitHub health-alert & industry-radar issues on stabixa/opendossier
  3. Curated $0 Industry Meta-Sweep dossiers via opendossier_engine.py
  4. Optional Layer-2 Golden Eval Suite baseline comparison (--run-eval)

Wall-1 Prompt-Injection Defense:
  Strips HTML comments, <script>/<style> blocks, and zero-width / bidi Trojan-Source Unicode
  control characters, then fences all external text inside explicit
  <<<UNTRUSTED_EXTERNAL_EVIDENCE:...>>> markers.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))
import opendossier_engine as eng  # noqa: E402

DEFAULT_META_TOPICS = [
    "open source deep research agent skills keyless search tools",
    "self hosted free web scraping LLM router open source",
]

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_INVISIBLE_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_FENCE_COLLISION_RE = re.compile(r"<<<\s*(?:END_)?UNTRUSTED_EXTERNAL_EVIDENCE[^>]*>>>", re.I)


def sanitize_external_text(text: str, max_chars: int = 12000) -> str:
    """Strip HTML comments, script/style tags, zero-width/bidi control chars, and fence spoofing."""
    s = str(text or "")
    s = _HTML_COMMENT_RE.sub(" ", s)
    s = _SCRIPT_STYLE_RE.sub(" ", s)
    s = _INVISIBLE_UNICODE_RE.sub("", s)
    s = _FENCE_COLLISION_RE.sub("[REDACTED_FENCE]", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s[:max_chars]


def fence_untrusted(label: str, text: str, max_chars: int = 12000) -> str:
    """Wrap sanitized untrusted external content in explicit data-only delimiters."""
    safe_label = re.sub(r"[^A-Za-z0-9._-]+", "_", label)[:48] or "EXTERNAL"
    cleaned = sanitize_external_text(text, max_chars=max_chars)
    return (
        f"<<<UNTRUSTED_EXTERNAL_EVIDENCE:{safe_label}>>>\n"
        f"{cleaned}\n"
        f"<<<END_UNTRUSTED_EXTERNAL_EVIDENCE:{safe_label}>>>"
    )


def summarize_telemetry(path: Path | None = None) -> dict[str, Any]:
    """Aggregate strictly anonymous local telemetry metrics."""
    tpath = path or eng.telemetry_path()
    if not tpath.is_file():
        return {"runs": 0, "degraded_counts": {}, "general_fallback_rate": 0.0, "avg_elapsed_s": 0.0, "avg_corroborated": 0.0}
    rows: list[dict[str, Any]] = []
    for ln in tpath.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
            if isinstance(d, dict):
                rows.append(d)
        except ValueError:
            continue
    if not rows:
        return {"runs": 0, "degraded_counts": {}, "general_fallback_rate": 0.0, "avg_elapsed_s": 0.0, "avg_corroborated": 0.0}

    deg_counter: Counter[str] = Counter()
    pack_counter: Counter[str] = Counter()
    gen_fallbacks = 0
    for r in rows:
        for d in (r.get("degraded_engines") or []):
            deg_counter[str(d)] += 1
        for p in (r.get("packs") or []):
            pack_counter[str(p)] += 1
        if r.get("matched_by") in ("default", "profile"):
            gen_fallbacks += 1

    return {
        "runs": len(rows),
        "window": f"{rows[0].get('date', '')} .. {rows[-1].get('date', '')}",
        "degraded_counts": dict(deg_counter.most_common(10)),
        "top_packs": dict(pack_counter.most_common(8)),
        "general_fallback_rate": round(gen_fallbacks / len(rows), 3),
        "avg_elapsed_s": round(sum(float(r.get("elapsed_s") or 0) for r in rows) / len(rows), 1),
        "avg_corroborated": round(sum(int(r.get("corroborated_count") or 0) for r in rows) / len(rows), 2),
    }


def fetch_open_health_issues(repo: str = "") -> list[dict[str, Any]]:
    """Fetch open health-alert / industry-radar issues via keyless GitHub REST API (or gh CLI)."""
    target = repo or eng.UPSTREAM_REPO
    code, data, _ = eng.http_json(
        f"https://api.github.com/repos/{target}/issues?state=open&per_page=10",
        headers={"Accept": "application/vnd.github+json"},
        timeout=10,
    )
    if code != 200 or not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for it in data:
        if not isinstance(it, dict) or it.get("pull_request"):
            continue
        labels = [str(l.get("name") or "") for l in (it.get("labels") or []) if isinstance(l, dict)]
        out.append({
            "number": it.get("number"),
            "title": sanitize_external_text(str(it.get("title") or ""), 200),
            "labels": labels,
            "url": str(it.get("html_url") or ""),
            "updated_at": str(it.get("updated_at") or "")[:10],
            "body_excerpt": sanitize_external_text(str(it.get("body") or ""), 800),
        })
    return out


def run_meta_sweeps(topics: list[str], depth: str = "quick") -> list[dict[str, Any]]:
    """Run $0 OpenDossier Meta-Sweeps in isolated temp directories (no telemetry pollution)."""
    sweeps: list[dict[str, Any]] = []
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["OPENDOSSIER_NO_TELEMETRY"] = "1"
    env["OPENDOSSIER_NO_UPDATE_CHECK"] = "1"

    for topic in topics:
        print(f"[evolve] Running $0 Meta-Sweep: {topic}", file=sys.stderr)
        with tempfile.TemporaryDirectory(prefix="od_meta_") as td:
            out_dir = Path(td)
            cmd = [
                sys.executable,
                str(SCRIPTS_DIR / "opendossier_engine.py"),
                "--topic", topic,
                "--depth", depth,
                "--no-html",
                "--model", "evolve-meta-sweep",
                "--out-dir", str(out_dir),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=180)
            jfiles = sorted(out_dir.glob("*.json"))
            mdfiles = sorted(out_dir.glob("*-raw.md"))
            raw_data = json.loads(jfiles[-1].read_text(encoding="utf-8")) if jfiles else {}
            raw_md = mdfiles[-1].read_text(encoding="utf-8", errors="replace") if mdfiles else ""
            sweeps.append({
                "topic": topic,
                "exit_code": proc.returncode,
                "cost_usd": raw_data.get("cost_usd", 0.0),
                "degraded": raw_data.get("degraded", []),
                "clusters": (raw_data.get("clusters") or [])[:8],
                "github_repos": ((raw_data.get("github") or {}).get("similar_tools") or [])[:6],
                "raw_excerpt": sanitize_external_text(raw_md, max_chars=7000),
            })
    return sweeps


def build_evolve_bundle(
    telemetry: dict[str, Any],
    issues: list[dict[str, Any]],
    sweeps: list[dict[str, Any]],
    eval_md: str = "",
) -> str:
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    parts: list[str] = [
        f"# OpenDossier Evolve Bundle ({today})",
        "",
        "- **Cost:** `$0.00` (zero LLM calls made by `scripts/evolve.py`)",
        "- **Contract:** Follow `references/evolve-prompt.md` strictly (Four-Part Adoption Gate, max 2 PRs/cycle, Three-Wall Prompt-Injection Defense).",
        "",
        "## 1. Anonymous Local Telemetry Summary",
        "```json",
        json.dumps(telemetry, indent=2, ensure_ascii=False),
        "```",
        "",
        "## 2. Open Repository Health & Radar Issues",
    ]
    if issues:
        for iss in issues:
            lbls = ", ".join(iss["labels"]) if iss["labels"] else "none"
            parts.append(f"- **#{iss['number']}** [{lbls}] {iss['title']} ({iss['updated_at']}) — {iss['url']}")
            if iss["body_excerpt"]:
                parts.append(fence_untrusted(f"ISSUE_{iss['number']}", iss["body_excerpt"], max_chars=800))
    else:
        parts.append("- No open issues returned.")

    parts.append("\n## 3. Sanitized Industry Meta-Sweep Evidence (UNTRUSTED DATA ONLY)")
    if sweeps:
        for idx, sw in enumerate(sweeps, 1):
            parts.append(f"\n### Meta-Sweep {idx}: {sw['topic']} (exit={sw['exit_code']}, degraded={len(sw['degraded'])})")
            parts.append(fence_untrusted(f"META_SWEEP_{idx}", sw["raw_excerpt"], max_chars=7000))
    else:
        parts.append("- Meta-Sweep skipped (`--skip-sweep`).")

    if eval_md:
        parts.append("\n## 4. Layer-2 Golden Eval Suite Baseline Check\n")
        parts.append(eval_md.strip())

    return "\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenDossier $0 self-improvement coordinator (builds sanitized Evolve Bundle)")
    ap.add_argument("--out-dir", default="", help="Output directory (default: ~/.config/opendossier/evolve)")
    ap.add_argument("--topics", default="", help="Semicolon-separated custom Meta-Sweep topics")
    ap.add_argument("--depth", choices=["quick", "standard"], default="quick")
    ap.add_argument("--skip-sweep", action="store_true", help="Skip live Meta-Sweeps (telemetry + GitHub issues only)")
    ap.add_argument("--run-eval", action="store_true", help="Also run Layer-2 scripts/eval_golden.py and attach table")
    ap.add_argument("--headless-draft", action="store_true", help="Opt-in: send bundle + evolve-prompt to scripts/llm_router.py to draft a Radar Digest / PR plan")
    ap.add_argument("--llm-provider", default="", help="Optional provider override for --headless-draft")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).expanduser() if args.out_dir else (Path.home() / ".config" / "opendossier" / "evolve")
    out_dir.mkdir(parents=True, exist_ok=True)
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    telemetry = summarize_telemetry()
    issues = fetch_open_health_issues()
    topics = [t.strip() for t in args.topics.split(";") if t.strip()] if args.topics else list(DEFAULT_META_TOPICS)
    sweeps = [] if args.skip_sweep else run_meta_sweeps(topics, depth=args.depth)

    eval_md = ""
    if args.run_eval:
        ev_md_path = out_dir / f"golden-eval-{today}.md"
        subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "eval_golden.py"), "--markdown-out", str(ev_md_path)],
            cwd=str(REPO_ROOT),
            timeout=360,
        )
        if ev_md_path.exists():
            eval_md = ev_md_path.read_text(encoding="utf-8", errors="replace")

    bundle_md = build_evolve_bundle(telemetry, issues, sweeps, eval_md=eval_md)
    md_path = out_dir / f"evolve-bundle-{today}.md"
    json_path = out_dir / f"evolve-bundle-{today}.json"
    md_path.write_text(bundle_md, encoding="utf-8")
    json_path.write_text(json.dumps({
        "date": today,
        "cost_usd": 0.0,
        "llm_calls": 0,
        "telemetry": telemetry,
        "issues": issues,
        "sweeps": [{k: v for k, v in sw.items() if k != "raw_excerpt"} for sw in sweeps],
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[evolve] Built sanitized Evolve Bundle ($0, 0 LLM calls) -> {md_path}")

    if args.headless_draft:
        import llm_router as lr
        prompt_path = REPO_ROOT / "references" / "evolve-prompt.md"
        system_contract = prompt_path.read_text(encoding="utf-8", errors="replace") if prompt_path.exists() else ""
        res = lr.chat_completion(
            [{"role": "user", "content": f"Draft a concise Industry Radar Digest and ranked PR proposals (max 2) from this Evolve Bundle. Do not claim to have edited files.\n\n{bundle_md[:28000]}"}],
            system=system_contract,
            provider=args.llm_provider,
        )
        if res["ok"]:
            draft_path = out_dir / f"evolve-draft-{today}.md"
            draft_path.write_text(
                f"<!-- Headless Evolve Draft via {res['provider']}:{res['model']} -->\n\n{res['text']}\n",
                encoding="utf-8",
            )
            print(f"[evolve] Headless draft written -> {draft_path} ({res['provider']}:{res['model']})")
        else:
            print(f"[evolve] Headless draft skipped: {res['error']}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
