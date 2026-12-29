#!/usr/bin/env python3
"""Build a local focus profile from your own agent chat history, so OpenDossier leans toward what you work on.

    python scripts/build_profile.py                       # scan known agent history folders
    python scripts/build_profile.py --history "~/logs/**/*.jsonl" --dry-run

The profile holds only pack names, weights and subreddit names. Prompts, project names and file paths
never leave the history files, and the profile itself stays on this machine (default
~/.config/opendossier/profile.json, or the path in OPENDOSSIER_PROFILE). Standard library only.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opendossier_sources as ds  # noqa: E402

DEFAULT_GLOBS = [
    "~/.claude/projects/*/*.jsonl",        # Claude Code
    "~/.codex/sessions/**/*.jsonl",        # Codex CLI
    "~/.gemini/tmp/*/chats/*.json",        # Gemini CLI
    "~/.local/share/opencode/storage/message/**/*.json",  # opencode (JSON store)
]
OPENCODE_DB = "~/.local/share/opencode/opencode.db"         # opencode (SQLite store)
T3_STATEV2_DB = "~/.t3/userdata/statev2.sqlite"             # T3 Code (SQLite store)
ANTIGRAVITY_SUMMARY_GLOB = "~/.t3/userdata/providers/antigravity/*/antigravity-acp/conversation_summaries.db"
MIN_HITS = 2          # distinct pack keywords a session must mention to count for that pack
MIN_WEIGHT = 0.06     # share of sessions a pack needs to become a focus pack
MAX_FOCUS = 8
MAX_FILE_BYTES = 40_000_000
MAX_SESSION_CHARS = 24_000


def user_texts(node: Any) -> Iterator[str]:
    """Yield the text of every user-authored message found anywhere in a parsed JSON value."""
    if isinstance(node, list):
        for x in node:
            yield from user_texts(x)
    elif isinstance(node, dict):
        if node.get("isMeta") or node.get("isSidechain"):
            return
        if node.get("role") == "user":
            content = node.get("content") if "content" in node else node.get("text") or node.get("parts")
            for text in _flatten(content):
                if text and not text.lstrip().startswith(("<", "This session is being continued")):
                    yield text
            return
        for v in node.values():
            if isinstance(v, (dict, list)):
                yield from user_texts(v)


def _flatten(content: Any) -> Iterator[str]:
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, str):
                yield part
            elif isinstance(part, dict) and part.get("type") in (None, "text", "input_text") and isinstance(part.get("text"), str):
                yield part["text"]


def session_text(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    chunks: list[str] = []
    if path.suffix == ".jsonl":
        for line in raw.splitlines():
            if '"user"' not in line:
                continue
            try:
                chunks.extend(user_texts(json.loads(line)))
            except ValueError:
                continue
    else:
        try:
            chunks.extend(user_texts(json.loads(raw)))
        except ValueError:
            return ""
    return " ".join(chunks).lower()


def opencode_db_texts(db: str = OPENCODE_DB) -> list[str]:
    """One lower-cased string of user prompts per session in opencode's SQLite store, opened read-only."""
    path = Path(db).expanduser()
    if not path.is_file():
        return []
    by_session: dict[str, list[str]] = {}
    try:
        con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            for sid, data in con.execute("SELECT session_id, data FROM session_message WHERE type = 'user'"):
                text = json.loads(data).get("text")
                if isinstance(text, str):
                    by_session.setdefault(sid, []).append(text)
        finally:
            con.close()
    except (sqlite3.Error, ValueError, AttributeError):
        return []
    return [" ".join(parts).lower() for parts in by_session.values()]


def t3_db_texts(db: str = T3_STATEV2_DB) -> list[str]:
    """One lower-cased string per human top-level thread in T3 Code's SQLite store, opened read-only."""
    path = Path(db).expanduser()
    if not path.is_file():
        return []
    by_thread: dict[str, list[str]] = {}
    try:
        con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            projects: dict[str, str] = {}
            try:
                for pid, title in con.execute("SELECT project_id, title FROM projection_projects"):
                    if pid and title:
                        projects[str(pid)] = str(title)
            except sqlite3.Error:
                pass
            human_ids: set[str] = set()
            for tid, pid, title, payload_json in con.execute(
                "SELECT thread_id, project_id, title, payload_json FROM orchestration_v2_projection_threads "
                "WHERE deleted_at IS NULL AND thread_id NOT LIKE 'thread:subagent:%' AND thread_id NOT LIKE 'thread:delegated-task:%'"
            ):
                try:
                    meta = json.loads(payload_json or "{}")
                except ValueError:
                    meta = {}
                if meta.get("parentThreadId") or meta.get("createdBy") == "agent":
                    continue
                t_str = str(title or "").strip()
                if not t_str:
                    continue
                human_ids.add(str(tid))
                proj = projects.get(str(pid), "")
                parts = [t_str]
                if proj and proj.lower() != "no project":
                    parts.insert(0, proj)
                by_thread[str(tid)] = parts
            if human_ids:
                ids_list = sorted(human_ids)
                for i in range(0, len(ids_list), 200):
                    chunk = ids_list[i:i + 200]
                    ph = ",".join("?" for _ in chunk)
                    for tid, text in con.execute(
                        f"SELECT thread_id, search_text FROM orchestration_v2_projection_messages "
                        f"WHERE thread_id IN ({ph}) AND role = 'user' AND search_text IS NOT NULL",
                        chunk,
                    ):
                        sid = str(tid)
                        if isinstance(text, str):
                            t = text.strip()
                            if t and not t.startswith("<") and "signed-in antigravity subscription" not in t.lower():
                                by_thread[sid].append(t[:2000])
        finally:
            con.close()
    except (sqlite3.Error, ValueError, AttributeError):
        return []
    return [" ".join(parts).lower() for parts in by_thread.values() if parts]


def antigravity_summary_texts(pattern: str = ANTIGRAVITY_SUMMARY_GLOB) -> list[str]:
    """One lower-cased string per Antigravity conversation summary, skipping automated worker prompts."""
    out: list[str] = []
    for raw in glob.glob(os.path.expanduser(pattern)):
        path = Path(raw)
        if not path.is_file():
            continue
        try:
            con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
            try:
                for title, preview in con.execute("SELECT title, preview FROM conversation_summaries"):
                    blob = f"{title or ''} {str(preview or '')[:400]}".strip()
                    low = blob.lower()
                    if not blob or "signed-in antigravity subscription" in low or low.startswith("translate one "):
                        continue
                    out.append(low)
            finally:
                con.close()
        except (sqlite3.Error, ValueError, AttributeError):
            continue
    return out


def build(paths: list[Path], texts: list[str] | None = None) -> dict[str, Any]:
    import re
    packs = {k: v for k, v in ds.load_registry(profile={})["packs"].items() if v["kw"]}
    compiled = {
        name: re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(kw) for kw in sorted(pack["kw"], key=len, reverse=True)) + r")(?![a-z0-9])")
        for name, pack in packs.items()
    }
    counts = dict.fromkeys(packs, 0)
    sessions = 0
    for text in [session_text(p) for p in paths] + (texts or []):
        if not text:
            continue
        sessions += 1
        padded = " " + " ".join(text[:MAX_SESSION_CHARS].split()) + " "
        for name, pat in compiled.items():
            matched = set(pat.findall(padded))
            if len(matched) >= MIN_HITS:
                counts[name] += 1
    weights = {k: round(c / sessions, 3) for k, c in counts.items() if sessions and c}
    focus = [k for k in sorted(weights, key=lambda k: -weights[k]) if weights[k] >= MIN_WEIGHT][:MAX_FOCUS]
    return {"focus_packs": focus, "pack_weights": weights, "subreddits": ds.subreddits_for(focus + ["general"], {}, 8),
            "sessions_scanned": sessions, "generated": time.strftime("%Y-%m-%d")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--history", action="append", default=[], help="extra glob of chat-history files (repeatable)")
    ap.add_argument("--out", default="", help="profile path (default: OPENDOSSIER_PROFILE or ~/.config/opendossier/profile.json)")
    ap.add_argument("--dry-run", action="store_true", help="print the profile without writing it")
    args = ap.parse_args()

    files: list[Path] = []
    for pattern in DEFAULT_GLOBS + args.history:
        files.extend(Path(f) for f in glob.glob(os.path.expanduser(pattern), recursive=True))
    files = sorted({f for f in files if f.is_file()})
    db_texts = opencode_db_texts() + t3_db_texts() + antigravity_summary_texts()
    if not files and not db_texts:
        print("No chat history found. Pass --history with a glob of your agent's session files.", file=sys.stderr)
        return 1

    profile = build(files, db_texts)
    out = Path(args.out).expanduser() if args.out else ds.profile_path()
    if out.exists():  # keep hand-written additions
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
            if "extra_sites" in old:
                profile["extra_sites"] = old["extra_sites"]
        except ValueError:
            pass
    print(json.dumps(profile, indent=2))
    if not args.dry_run:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        print(f"\nWrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
