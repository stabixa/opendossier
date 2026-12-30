#!/usr/bin/env python3
"""
OpenDossier engine: self-contained, strictly $0 parallel multi-backend deep research orchestrator. No model calls.

Core keyless backends (Python 3.10+ stdlib only, zero installs required):
  Hacker News (+ top verbatim comments), GitHub REST API fallback, Stack Overflow, Lobste.rs,
  10 package registries + endoflife.date, OSV.dev + EPSS + CISA KEV + OpenSSF Scorecards, arXiv,
  Polymarket (keyless Gamma odds), direct-fetch page reader, cross-source evidence clustering,
  multi-entity comparison scaffolding (--compare), and 16 regional/knowledge feeds in opendossier_sources.py.

Optional local $0 accelerators (auto-detected when installed/running):
  SearXNG (general metasearch, Reddit discovery, worldwide trusted-site sweep), Local Docker Firecrawl v2
  (+ local-tools browser/search), GitHub CLI (gh, 5,000 req/hr), yt-dlp (YouTube + English transcripts),
  argo-search, agent-reach, and optional user-configured hooks.

Writes into the report library (default ~/Documents/DeepResearch, or OPENDOSSIER_SAVE_DIR / --out-dir):
  <slug>-<YYYY-MM-DD>-raw.md   evidence dossier
  <slug>-<YYYY-MM-DD>.json     structured payload (schema opendossier.raw.v1)
  <slug>-<YYYY-MM-DD>.html     baseline responsive report
  index.html                   offline searchable report library

Paid API keys, model credentials and browser cookies are never used.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import gzip
import html
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

NOW_UTC = dt.datetime.now(dt.timezone.utc)
TODAY_STR = NOW_UTC.strftime("%Y-%m-%d")
CUTOFF_7D = NOW_UTC - dt.timedelta(days=7)
CUTOFF_30D = NOW_UTC - dt.timedelta(days=30)
CUTOFF_90D = NOW_UTC - dt.timedelta(days=90)

SEARXNG_EXPLICIT = bool(os.environ.get("OPENDOSSIER_SEARXNG_URL") or os.environ.get("DEVDEEP_SEARXNG_URL") or os.environ.get("SDR_SEARXNG_URL"))
SEARXNG_URL = os.environ.get("OPENDOSSIER_SEARXNG_URL") or os.environ.get("DEVDEEP_SEARXNG_URL") or os.environ.get("SDR_SEARXNG_URL") or "http://127.0.0.1:8888"
FIRECRAWL_RELAY_URL = "http://127.0.0.1:43127"
FIRECRAWL_EXPLICIT = bool(os.environ.get("OPENDOSSIER_FIRECRAWL_URL") or os.environ.get("DEVDEEP_FIRECRAWL_URL") or os.environ.get("SDR_FIRECRAWL_URL"))
FIRECRAWL_LOCAL_URL = os.environ.get("OPENDOSSIER_FIRECRAWL_URL") or os.environ.get("DEVDEEP_FIRECRAWL_URL") or os.environ.get("SDR_FIRECRAWL_URL") or "http://127.0.0.1:3002"
FIRECRAWL_LOCAL_TOOLS_URL = os.environ.get("OPENDOSSIER_FIRECRAWL_TOOLS_URL") or os.environ.get("DEVDEEP_FIRECRAWL_TOOLS_URL") or "http://127.0.0.1:3015"
OPENSEO_LOCAL_URL = os.environ.get("OPENDOSSIER_OPENSEO_URL") or os.environ.get("DEVDEEP_OPENSEO_URL") or "http://127.0.0.1:5187"
_LAST30DAYS_ENV = (os.environ.get("OPENDOSSIER_LAST30DAYS_SCRIPT") or os.environ.get("DEVDEEP_LAST30DAYS_SCRIPT") or os.environ.get("SDR_LAST30DAYS_SCRIPT") or "").strip()
LAST30DAYS_SCRIPT = Path(_LAST30DAYS_ENV).expanduser() if _LAST30DAYS_ENV else None
SAVE_ROOT = Path(
    os.environ.get("OPENDOSSIER_SAVE_DIR")
    or os.environ.get("DEVDEEP_SAVE_DIR")
    or os.environ.get("SDR_SAVE_DIR")
    or str(Path.home() / "Documents" / "DeepResearch")
)

USER_AGENT = "opendossier/1.0 (+local-free-orchestrator)"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import opendossier_sources as ds  # noqa: E402  (trusted worldwide registry, feeds, recall)

STOP_WORDS = {
    "the", "and", "for", "with", "from", "into", "that", "this", "what", "when", "where",
    "how", "why", "best", "latest", "deep", "research", "compare", "comparison", "versus",
    "vs", "guide", "tutorial", "review", "2024", "2025", "2026", "2027", "use", "using",
}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s[:72] or "research"


def core_query(topic: str, max_words: int = 3) -> str:
    tokens = [t for t in re.findall(r"[A-Za-z0-9._+#/-]+", topic) if len(t) > 1]
    meaningful = [t for t in tokens if t.lower() not in STOP_WORDS]
    picked = meaningful[:max_words] if meaningful else tokens[:max_words]
    return " ".join(picked) or topic.strip()


def domain_of(url: str) -> str:
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def is_public_host(host: str) -> bool:
    """False for loopback, private, link-local and single-label hosts, which are never public evidence."""
    host = (host or "").lower().rstrip(".")
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa"))


def canonical_url(url: str) -> str:
    try:
        p = urllib.parse.urlparse(url.strip())
        if p.scheme not in ("http", "https") or not p.netloc or not is_public_host(p.hostname or ""):
            return ""
        qs = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=False)
            if not k.lower().startswith(("utm_", "fbclid", "gclid", "mc_")) and k.lower() not in ("ref", "source")
        ]
        path = p.path.rstrip("/") or "/"
        return urllib.parse.urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", urllib.parse.urlencode(qs), ""))
    except Exception:
        return url.strip()


def parse_iso_date(val: Any) -> dt.datetime | None:
    if not val or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        try:
            return dt.datetime.fromtimestamp(float(val), tz=dt.timezone.utc)
        except Exception:
            return None
    s = str(val).strip()
    if not s or s.lower() in ("true", "false", "none", "null"):
        return None
    s = s.replace("Z", "+00:00")
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            d = dt.datetime.strptime(s[:26], fmt)
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            return d.astimezone(dt.timezone.utc)
        except Exception:
            pass
    try:
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", s)
        if m:
            try:
                return dt.datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
            except Exception:
                return None
    return None


def http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 15,
) -> tuple[int, Any, str]:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            text = raw.decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(text), ""
            except Exception:
                return resp.status, text, ""
    except urllib.error.HTTPError as e:
        return e.code, None, f"HTTP {e.code}"
    except Exception as e:
        return 0, None, str(e)[:120]


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse a redirect that leaves the public web (loopback, private or link-local targets)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not canonical_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-public host refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_PUBLIC_OPENER = urllib.request.build_opener(_PublicRedirects)


def http_text(url: str, headers: dict[str, str] | None = None, timeout: int = 15) -> tuple[int, str, str]:
    """GET a public page as text. Redirects to non-public hosts are refused."""
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    try:
        with _PUBLIC_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return resp.status, raw.decode("utf-8", errors="replace"), ""
    except urllib.error.HTTPError as e:
        return e.code, "", f"HTTP {e.code}"
    except Exception as e:
        return 0, "", str(e)[:120]


_SECRET_ENV_RE = re.compile(
    r"(API_KEY|APIKEY|_KEY$|_TOKEN|TOKEN_|SECRET|PASSWORD|PASSWD|COOKIE|SESSION|_BASE_URL|API_BASE|"
    r"ACCESS_KEY|PRIVATE_KEY|CREDENTIAL|BEARER|_DSN)",
    re.I,
)
_SECRET_ENV_EXACT = {"AUTH_TOKEN", "CT0", "BSKY_APP_PASSWORD", "BSKY_HANDLE", "LAST30DAYS_API_BASE"}
# Free, local-account credentials that do not spend money (gh: 5,000 req/hr on the user's own login).
GH_FREE_KEYS = ("GITHUB_TOKEN", "GH_TOKEN")


def clean_env(keep: tuple[str, ...] = (), **extra: str) -> dict[str, str]:
    """Subprocess env with every paid/secret credential removed (strict $0 + no hidden LLM calls).

    Denylist-by-pattern instead of a fixed list, so newly added keys (Gemini, Groq, OpenRouter,
    Jina, Exa, Firecrawl cloud, X cookies, proxy keys, ...) can never leak into an engine.
    """
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if k in keep:
            env[k] = v
            continue
        if ku in _SECRET_ENV_EXACT or _SECRET_ENV_RE.search(ku):
            continue
        env[k] = v
    env["PYTHONUTF8"] = "1"
    env.update(extra)
    return env


def stripped_credential_names() -> list[str]:
    base = set(os.environ)
    kept = set(clean_env(keep=GH_FREE_KEYS))
    return sorted(k for k in base - kept)


def find_cmd(*names: str) -> str | None:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def resolve_firecrawl_url() -> tuple[str, bool]:
    """Return (base_url, is_healthy) for local Docker Firecrawl.

    Prefers explicit env override, else local relay (43127) if healthy, else Docker gateway (3002).
    """
    explicit = os.environ.get("OPENDOSSIER_FIRECRAWL_URL") or os.environ.get("DEVDEEP_FIRECRAWL_URL") or os.environ.get("SDR_FIRECRAWL_URL")
    if explicit:
        base = explicit.rstrip("/")
        code, data, _ = http_json(f"{base}/health", timeout=3)
        ok = code == 200 and (not isinstance(data, dict) or data.get("localHealthy", True))
        if not ok:
            # Older self-hosted Firecrawl images serve 200 on / rather than /health
            c2, _, _ = http_text(f"{base}/", timeout=3)
            ok = 200 <= c2 < 500
        return base, ok
    code, data, _ = http_json(f"{FIRECRAWL_RELAY_URL}/health", timeout=3)
    if code == 200 and isinstance(data, dict) and data.get("localHealthy") and data.get("localOnly", True):
        return FIRECRAWL_RELAY_URL, True
    base = FIRECRAWL_LOCAL_URL.rstrip("/")
    c2, _, _ = http_text(f"{base}/", timeout=2)
    return base, (200 <= c2 < 500)


def detect_searxng_engines() -> tuple[bool, str, str]:
    """Probe SearXNG /config once. Returns (reachable, general_engines, site_engines)."""
    env_gen = (os.environ.get("OPENDOSSIER_SEARXNG_ENGINES") or os.environ.get("DEVDEEP_SEARXNG_ENGINES") or "").strip()
    env_site = (os.environ.get("OPENDOSSIER_SEARXNG_SITE_ENGINES") or os.environ.get("DEVDEEP_SEARXNG_SITE_ENGINES") or "").strip()
    code, data, _ = http_json(f"{SEARXNG_URL.rstrip('/')}/config", timeout=4)
    if code != 200 or not isinstance(data, dict):
        return False, env_gen, env_site
    if env_gen or env_site:
        return True, env_gen, env_site
    enabled = {str(e.get("name") or "").lower() for e in (data.get("engines") or []) if isinstance(e, dict) and e.get("enabled", True)}
    # Avoid rate-limited/CAPTCHA upstreams (brave, duckduckgo, startpage) and noisy tiny crawlers (mwmbl)
    preferred_gen = [e for e in ("yahoo", "bing", "wikipedia") if e in enabled]
    gen = ",".join(preferred_gen) if preferred_gen else ""
    site = "yahoo" if "yahoo" in enabled else ""
    return True, gen, site


def diagnose_query_traps(topic: str) -> list[str]:
    """Identify query patterns that commonly degrade search recall or signal quality."""
    notes: list[str] = []
    t = (topic or "").strip()
    if not t:
        return notes
    if any(ord(ch) > 127 for ch in t) and not re.search(r"[A-Za-z]{3,}", t):
        notes.append("Non-Latin script query: English-dominant registries/sweeps may have lower recall; regional feeds and web search carry primary weight.")
    words = [w for w in re.findall(r"[A-Za-z0-9._+#/-]+", t) if w.lower() not in STOP_WORDS]
    if len(words) == 1 and len(words[0]) <= 12 and not any(c in words[0] for c in "./_-@"):
        notes.append(f"Single broad noun ('{words[0]}'): results span a wide surface; add a facet, version, or comparison target for sharper signal.")
    if re.search(r"\b\d{2}\s*(?:year|yr)s?\s*old\b", t, re.I):
        notes.append("Demographic/age phrase detected: literal age numbers can collide with unrelated topics; focus on hobbies, use case, or constraints.")
    return notes


def firecrawl_v2_scrape(url: str, fc_base: str, timeout_s: int = 45) -> tuple[dict[str, Any] | None, str]:
    """Scrape a URL through local Docker Firecrawl (/v2/scrape first, /v1/scrape fallback for older installs)."""
    payload = {"url": url, "formats": ["markdown"], "onlyMainContent": True, "timeout": min(40000, timeout_s * 1000)}
    headers = {"X-Firecrawl-Mode": "local"}
    code, data, err = http_json(f"{fc_base}/v2/scrape", method="POST", payload=payload, headers=headers, timeout=timeout_s)
    if code == 404:
        code, data, err = http_json(f"{fc_base}/v1/scrape", method="POST", payload=payload, headers=headers, timeout=timeout_s)
    if code == 200 and isinstance(data, dict) and data.get("success"):
        md = clean_markdown(((data.get("data") or {}).get("markdown") or ""))
        meta = (data.get("data") or {}).get("metadata") or {}
        if len(md) >= 150:
            return {
                "url": url,
                "domain": domain_of(url),
                "title": (meta.get("title") or "").strip(),
                "backend": "firecrawl-docker-local",
                "chars": len(md),
                "excerpt": md[:1800],
            }, ""
        return None, "short markdown"
    return None, err or f"HTTP {code}"


def firecrawl_local_tools_call(tool: str, arguments: dict[str, Any], timeout_s: int = 25) -> tuple[bool, Any, str]:
    """Call local Docker Firecrawl companion tool on 127.0.0.1:3015 (zero paid credits)."""
    code, data, err = http_json(
        f"{FIRECRAWL_LOCAL_TOOLS_URL.rstrip('/')}/local/v1/call",
        method="POST",
        payload={"tool": tool, "arguments": arguments},
        timeout=timeout_s,
    )
    if code == 200 and isinstance(data, dict) and data.get("success"):
        return True, data.get("data"), ""
    msg = (data.get("error") if isinstance(data, dict) else "") or err or f"HTTP {code}"
    return False, None, str(msg)[:140]


def clean_vtt_text(vtt_raw: str, max_chars: int = 2200) -> str:
    """Turn a WebVTT / SRT subtitle file into compact, deduplicated plain prose."""
    lines: list[str] = []
    last = ""
    for raw_ln in vtt_raw.splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith(("WEBVTT", "Kind:", "Language:", "NOTE", "STYLE")):
            continue
        if "-->" in ln or ln.isdigit():
            continue
        ln = re.sub(r"<[^>]+>", "", ln)
        ln = html.unescape(re.sub(r"\s+", " ", ln)).strip()
        if not ln or ln == last or (last and ln in last):
            continue
        if last and last in ln and len(ln) > len(last):
            lines[-1] = ln
            last = ln
            continue
        lines.append(ln)
        last = ln
    text = " ".join(lines)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def fetch_youtube_transcripts(videos: list[dict[str, Any]], max_videos: int = 3) -> int:
    """Fetch English captions for top YouTube videos locally via yt-dlp ($0 keyless, no zh-Hans 429 trap)."""
    yt_bin = find_cmd("yt-dlp.exe", "yt-dlp")
    if not yt_bin or not videos:
        return 0
    targets = [v for v in videos if v.get("url") and "youtube.com/watch" in v["url"]][:max_videos]
    if not targets:
        return 0

    def _one(vid: dict[str, Any]) -> bool:
        url = vid["url"]
        with tempfile.TemporaryDirectory(prefix="opendossier_yt_") as td:
            out_tpl = str(Path(td) / "cap")
            attempts = [
                [yt_bin, "--no-warnings", "--skip-download", "--write-auto-sub", "--write-sub",
                 "--sub-langs", "en,en-orig,en-US", "--sub-format", "vtt/srt/best", "-o", out_tpl, url],
                [yt_bin, "--no-warnings", "--skip-download", "--write-auto-sub", "--write-sub",
                 "--extractor-args", "youtube:player_client=tv_embedded",
                 "--sub-langs", "en,en-orig", "--sub-format", "vtt/srt/best", "-o", out_tpl, url],
            ]
            for cmd in attempts:
                try:
                    subprocess.run(cmd, capture_output=True, timeout=22, env=clean_env())
                    sub_files = sorted(
                        [p for p in Path(td).glob("cap*") if p.suffix.lower() in (".vtt", ".srt", ".ttml") and p.stat().st_size > 100],
                        key=lambda p: ("en-orig" not in p.name, p.name),
                    )
                    if sub_files:
                        cleaned = clean_vtt_text(sub_files[0].read_text(encoding="utf-8", errors="replace"))
                        if len(cleaned) >= 120:
                            vid["transcript"] = cleaned
                            return True
                except Exception:
                    continue
        return False

    count = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for ok in ex.map(_one, targets):
            if ok:
                count += 1
    return count


def safe_future(fut: concurrent.futures.Future | None, fallback: dict[str, Any]) -> dict[str, Any]:
    if fut is None:
        return fallback
    try:
        return fut.result()
    except Exception as e:
        res = dict(fallback)
        res["error"] = f"executor error: {str(e)[:140]}"
        return res


def run_last30days(
    topic: str,
    subreddits: list[str],
    repos: list[str],
    depth: str,
    save_dir: Path,
) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "last30days",
        "ok": False,
        "elapsed_s": 0.0,
        "error": "",
        "stats": {},
        "quotes": [],
        "clusters_excerpt": "",
        "raw_file": "",
        "footer": "",
    }
    if LAST30DAYS_SCRIPT is None or not LAST30DAYS_SCRIPT.exists():
        out["error"] = "not configured"
        return out

    # Strictly $0 clean mode: blank LAST30DAYS_CONFIG_DIR prevents reading paid keys.
    # Avoid duplicating github/arxiv/youtube here (OpenDossier runs faster native engines for all three,
    # and --deep with 5 --github-repo + YouTube retries caused 240s timeouts).
    env = clean_env(
        keep=GH_FREE_KEYS,
        LAST30DAYS_CONFIG_DIR="",
        LAST30DAYS_SKIP_KEYCHAIN="1",
        LAST30DAYS_NO_BROWSER_COOKIES="1",
        LAST30DAYS_SEARXNG_URL=SEARXNG_URL,
    )

    sources = ["reddit", "hackernews", "devto"]
    plan = {
        "intent": "opinion",
        "freshness_mode": "balanced_recent",
        "cluster_mode": "debate",
        "subqueries": [
            {
                "label": "primary",
                "search_query": topic,
                "ranking_query": f"What are practitioners and engineers saying about {topic}, including latest versions, benchmarks, issues, and alternatives?",
                "sources": sources,
                "weight": 1.0,
            }
        ],
    }

    def _build_cmd(quick_mode: bool) -> list[str]:
        cmd = [
            sys.executable,
            str(LAST30DAYS_SCRIPT),
            topic,
            "--emit=compact",
            "--register=dev",
            "--web-backend=keyless",
            "--no-browser-cookies",
            f"--save-dir={save_dir}",
            "--save-suffix=l30d",
            "--search=" + ",".join(sources),
        ]
        if quick_mode:
            cmd.append("--quick")
        if subreddits:
            cmd.append("--subreddits=" + ",".join(subreddits[:3]))
        cmd += ["--plan", "-"]
        return cmd

    attempts = [(True, 75)] if depth == "quick" else [(False, 105), (True, 55)]
    proc = None
    last_err = ""
    for quick_mode, timeout in attempts:
        try:
            proc = subprocess.run(
                _build_cmd(quick_mode),
                input=json.dumps(plan).encode("utf-8"),
                capture_output=True,
                env=env,
                timeout=timeout,
            )
            if proc.returncode == 0:
                break
            last_err = (proc.stderr.decode("utf-8", errors="replace").strip() or proc.stdout.decode("utf-8", errors="replace").strip())[-300:]
        except subprocess.TimeoutExpired:
            last_err = f"timeout after {timeout}s"
            proc = None
            continue
        except Exception as e:
            last_err = str(e)[:200]
            proc = None
            break

    out["elapsed_s"] = round(time.time() - t0, 1)
    if proc is None:
        out["error"] = last_err or "last30days failed"
        return out

    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    combined = stdout + "\n" + stderr

    m_save = re.search(r"Saved output to (.+\.md)", combined)
    if m_save:
        out["raw_file"] = m_save.group(1).strip()

    m_footer = re.search(r"```text\s*(.*?✅ All agents reported back!.*?)```", stdout, re.S)
    if m_footer:
        out["footer"] = m_footer.group(1).strip()

    stats: dict[str, Any] = {}
    m_red = re.search(r"Reddit:\s*(\d+)\s*threads?(?:\s*[│|]\s*([\d,]+)\s*upvotes?)?(?:\s*[│|]\s*([\d,]+)\s*comments?)?", stdout)
    if m_red:
        stats["reddit_threads"] = int(m_red.group(1))
        stats["reddit_upvotes"] = int((m_red.group(2) or "0").replace(",", ""))
        stats["reddit_comments"] = int((m_red.group(3) or "0").replace(",", ""))
    m_yt = re.search(r"YouTube:\s*(\d+)\s*videos?(?:\s*[│|]\s*([\d,]+)\s*views?)?(?:\s*[│|]\s*(\d+)/(\d+)\s*with transcripts)?", stdout)
    if m_yt:
        stats["youtube_videos"] = int(m_yt.group(1))
        stats["youtube_views"] = int((m_yt.group(2) or "0").replace(",", ""))
        stats["youtube_transcripts"] = int(m_yt.group(3) or "0")
    m_hn = re.search(r"HN:\s*(\d+)\s*stories?(?:\s*[│|]\s*([\d,]+)\s*points?)?(?:\s*[│|]\s*([\d,]+)\s*comments?)?", stdout)
    if m_hn:
        stats["hn_stories"] = int(m_hn.group(1))
        stats["hn_points"] = int((m_hn.group(2) or "0").replace(",", ""))
        stats["hn_comments"] = int((m_hn.group(3) or "0").replace(",", ""))
    m_dev = re.search(r"dev\.to:\s*(\d+)\s*articles?(?:\s*[│|]\s*([\d,]+)\s*reactions?)?(?:\s*[│|]\s*([\d,]+)\s*comments?)?", stdout)
    if m_dev:
        stats["devto_articles"] = int(m_dev.group(1))
        stats["devto_reactions"] = int((m_dev.group(2) or "0").replace(",", ""))
        stats["devto_comments"] = int((m_dev.group(3) or "0").replace(",", ""))
    m_arx = re.search(r"arXiv:\s*(\d+)\s*papers?", stdout)
    if m_arx:
        stats["arxiv_papers"] = int(m_arx.group(1))
    m_voices = re.search(r"Top voices:\s*(.+)", stdout)
    if m_voices:
        stats["top_voices"] = [v.strip() for v in m_voices.group(1).split(",") if v.strip()]

    m_comm = re.search(r"## Top Community Comments\s*\n(.*?)(?:\n## |\n<!-- END)", stdout, re.S)
    if m_comm:
        out["quotes"] = [ln.strip() for ln in m_comm.group(1).splitlines() if ln.strip().startswith("- ")][:8]

    m_cl = re.search(r"## Ranked Evidence Clusters\s*\n(.*?)(?:\n## Stats|\n<!-- END)", stdout, re.S)
    if m_cl:
        out["clusters_excerpt"] = m_cl.group(1).strip()[:5000]

    out["stats"] = stats
    out["ok"] = proc.returncode == 0
    if not out["ok"]:
        out["error"] = last_err or (stderr.strip() or stdout.strip())[-300:]
    return out


def run_argo_search(topic: str, depth: str) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {"engine": "argo", "ok": False, "available": False, "elapsed_s": 0.0, "items": [], "engines_used": [], "error": ""}
    argo_bin = find_cmd("argo-search.cmd", "argo-search", "argo")
    if not argo_bin:
        out["error"] = "argo-search not installed (optional)"
        return out
    out["available"] = True
    payload = {"query": topic, "mode": "fast"}
    env = clean_env()
    try:
        proc = subprocess.run(
            [argo_bin, "call", "argo_search", json.dumps(payload)],
            capture_output=True,
            timeout=60,
            env=env,
        )
        stdout = proc.stdout.decode("utf-8", errors="replace").strip()
        idx = stdout.find("{")
        if idx != -1:
            envelope = json.loads(stdout[idx:])
            if isinstance(envelope.get("content"), list) and envelope["content"]:
                inner_txt = envelope["content"][0].get("text") or "{}"
                data = json.loads(inner_txt)
            else:
                data = envelope
            out["engines_used"] = data.get("engines_used", [])
            seen: set[str] = set()
            for r in data.get("results", [])[:12]:
                u = canonical_url(r.get("url") or "")
                if not u or u in seen:
                    continue
                seen.add(u)
                out["items"].append({
                    "title": (r.get("title") or "").strip(),
                    "url": u,
                    "domain": domain_of(u),
                    "snippet": (r.get("snippet") or "")[:240].strip(),
                    "source": r.get("source") or "argo",
                    "date": str(r.get("date") or r.get("published_at") or "")[:10],
                })
            out["ok"] = len(out["items"]) > 0
        else:
            out["error"] = (proc.stderr.decode("utf-8", errors="replace") or stdout)[:200]
    except Exception as e:
        out["error"] = str(e)[:200]
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def _yt_dlp_search(topic: str, limit: int) -> list[dict[str, Any]]:
    """Keyless YouTube discovery using yt-dlp directly (no agent-reach cooldowns or rate-limit locks)."""
    yt_bin = find_cmd("yt-dlp.exe", "yt-dlp")
    if not yt_bin:
        return []
    q_attempts = [topic]
    q_short = core_query(topic, max_words=4)
    if q_short and q_short.lower() != topic.lower():
        q_attempts.append(q_short)
    for q_try in q_attempts:
        try:
            p = subprocess.run(
                [yt_bin, "--no-warnings", "--flat-playlist", "--dump-json", f"ytsearch{limit}:{q_try}"],
                capture_output=True,
                timeout=30,
                env=clean_env(),
            )
            items: list[dict[str, Any]] = []
            for ln in p.stdout.decode("utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if not ln.startswith("{"):
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                vid_id = str(d.get("id") or "").strip()
                url = d.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")
                if not url:
                    continue
                raw_date = str(d.get("upload_date") or "")
                iso_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 and raw_date.isdigit() else raw_date[:10]
                items.append({
                    "title": str(d.get("title") or "").strip(),
                    "url": url,
                    "domain": "youtube.com",
                    "author": str(d.get("channel") or d.get("uploader") or "").strip(),
                    "date": iso_date,
                    "text": str(d.get("description") or "")[:320].strip(),
                    "views": int(d.get("view_count") or 0),
                })
            if items:
                return items[:limit]
        except Exception:
            continue
    return []


def run_agent_reach(topic: str, depth: str, fc_base: str = "", fc_healthy: bool = False) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "agent-reach",
        "ok": False,
        "available": False,
        "elapsed_s": 0.0,
        "youtube": [],
        "youtube_transcripts": 0,
        "reddit": [],
        "web": [],
        "errors": [],
    }
    ar_bin = find_cmd("agent-reach.exe", "agent-reach")
    yt_bin = find_cmd("yt-dlp.exe", "yt-dlp")
    if not ar_bin and not yt_bin:
        return out
    out["available"] = True
    limit_n = 4 if depth == "quick" else 6
    limit = str(limit_n)

    def _call(name: str, cmd: list[str]) -> tuple[str, list[dict[str, Any]], str]:
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=40, env=clean_env())
            txt = p.stdout.decode("utf-8", errors="replace").strip()
            idx = txt.find("{")
            if idx == -1:
                return name, [], "non-json output"
            d = json.loads(txt[idx:])
            if not d.get("ok"):
                err = (d.get("error") or {}).get("code", "failed")
                return name, [], str(err)
            items = []
            for it in d.get("items", []):
                raw = it.get("raw") or {}
                u = (it.get("url") or "").strip()
                items.append({
                    "title": (it.get("title") or "").strip(),
                    "url": u,
                    "domain": domain_of(u),
                    "author": it.get("author") or "",
                    "date": str(it.get("published_at") or "")[:10],
                    "text": (it.get("text") or "")[:320].strip(),
                    "views": int(raw.get("view_count") or 0),
                })
            return name, items, ""
        except Exception as e:
            return name, [], str(e)[:120]

    # Run yt-dlp directly for YouTube (avoids agent-reach internal rate-limit cooldowns)
    # in parallel with agent-reach web search.
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        fut_yt = ex.submit(_yt_dlp_search, topic, limit_n)
        fut_web = ex.submit(_call, "web", [ar_bin, "web", "search", topic, "--limit", limit]) if ar_bin else None
        out["youtube"] = fut_yt.result()
        if fut_web is not None:
            try:
                _, web_items, web_err = fut_web.result()
                out["web"] = web_items
                if web_err:
                    out["errors"].append(f"web:{web_err}")
            except Exception as e:
                out["errors"].append(f"web:{str(e)[:120]}")

    # If yt-dlp wasn't available or returned empty, fall back to agent-reach youtube search
    if not out["youtube"] and ar_bin:
        _, yt_items, yt_err = _call("youtube", [ar_bin, "youtube", "search", topic, "--limit", limit])
        out["youtube"] = yt_items
        if yt_err and not yt_items:
            out["errors"].append(f"youtube:{yt_err}")

    # If agent-reach web (Exa public) hit RATE_LIMITED, fail over cleanly to local Firecrawl /v2/search
    if not out["web"] and fc_healthy and any("RATE_LIMITED" in e for e in out["errors"]):
        fc_url = fc_base.rstrip("/")
        code_fc, data_fc, _ = http_json(
            f"{fc_url}/v2/search",
            method="POST",
            payload={"query": topic, "limit": limit_n},
            headers={"X-Firecrawl-Mode": "local"},
            timeout=20,
        )
        if code_fc == 200 and isinstance(data_fc, dict) and data_fc.get("success"):
            web_rows = ((data_fc.get("data") or {}).get("web") or []) if isinstance(data_fc.get("data"), dict) else []
            for r in web_rows[:limit_n]:
                u = canonical_url(r.get("url") or "")
                if u:
                    out["web"].append({
                        "title": (r.get("title") or "").strip(),
                        "url": u,
                        "domain": domain_of(u),
                        "author": "",
                        "date": "",
                        "text": (r.get("description") or "")[:320].strip(),
                        "views": 0,
                    })
            if out["web"]:
                out["errors"] = [e for e in out["errors"] if not e.startswith("web:")]

    # Always extract real English transcripts for top videos locally via yt-dlp ($0 keyless)
    if out["youtube"]:
        max_tr = 2 if depth == "quick" else (3 if depth == "standard" else 4)
        out["youtube_transcripts"] = fetch_youtube_transcripts(out["youtube"], max_videos=max_tr)

    out["ok"] = any(len(out[k]) > 0 for k in ("youtube", "web"))
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def _clean_reddit_markdown(md: str) -> str:
    """Strip Reddit header/app-banner noise from Firecrawl-scraped thread markdown."""
    lines = []
    for raw in md.splitlines():
        ln = raw.strip()
        if not ln:
            continue
        low = ln.lower()
        if any(skip in low for skip in (
            "go to ", "applink.reddit.com", "open menu", "log in", "get app", "reddit rules",
            "privacy policy", "user agreement", "create your account", "skip to main content",
            "styles.redditmedia.com", "expand user menu", "sign up",
        )):
            continue
        if ln.startswith("[![") and "redditmedia.com" in ln:
            continue
        lines.append(ln)
    return "\n".join(lines)[:1400]


def run_reddit_search(
    topic: str,
    subreddits: list[str],
    depth: str,
    site_engines: str = "",
    fc_base: str = "",
) -> dict[str, Any]:
    """Keyless Reddit discovery via local SearXNG (site-capable engines) + Local Firecrawl thread hydration."""
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "reddit-local",
        "ok": False,
        "reachable": False,
        "elapsed_s": 0.0,
        "items": [],
        "hydrated": 0,
        "error": "",
    }
    core = core_query(topic, max_words=3)
    terms = ds.tokens_of(topic, 6)
    generic_terms = {"open-source", "opensource", "open", "source", "alternatives", "alternative", "free", "local", "tool", "tools", "specs", "specifications", "price", "prices", "review"}
    anchor_terms = [t for t in terms if t not in generic_terms and len(t) >= 3][:3]
    queries = [f"{core} site:reddit.com/r/"]
    for sub in subreddits[:2]:
        queries.append(f"{core} site:reddit.com/r/{sub}")

    seen: set[str] = set()
    items: list[dict[str, Any]] = []

    def _collect_from_rows(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            u = canonical_url(r.get("url") or "")
            if not u or u in seen:
                continue
            dom = domain_of(u)
            if dom != "reddit.com" and not dom.endswith(".reddit.com"):
                continue
            title = html.unescape(str(r.get("title") or "")).strip()
            snippet = html.unescape(str(r.get("content") or r.get("description") or "")).strip()
            blob = f"{title} {snippet} {u}".lower()
            if terms and not ds._has_term(blob, terms, min(2, len(terms))):
                continue
            if len(anchor_terms) >= 2 and not any(t in blob for t in anchor_terms[1:]):
                # Require at least one specific product/subject term beyond just a broad vendor name like "openai"
                if anchor_terms[0] in ("openai", "google", "microsoft", "apple", "meta", "amazon"):
                    continue
            seen.add(u)
            m_sub = re.search(r"reddit\.com/r/([^/]+)", u, re.I)
            items.append({
                "title": title or u,
                "url": u,
                "domain": "reddit.com",
                "subreddit": f"r/{m_sub.group(1)}" if m_sub else "reddit",
                "is_thread": "/comments/" in u,
                "date": str(r.get("publishedDate") or "")[:10],
                "text": snippet[:320],
                "excerpt": "",
            })

    for q in queries:
        params: dict[str, str] = {"q": q, "format": "json"}
        if site_engines:
            params["engines"] = site_engines
        code, data, _ = http_json(f"{SEARXNG_URL.rstrip('/')}/search?" + urllib.parse.urlencode(params), timeout=15)
        if code == 200 and isinstance(data, dict):
            out["reachable"] = True
            _collect_from_rows(data.get("results") or [])
        if len(items) >= 8:
            break

    # Backup via Local Firecrawl companion search (127.0.0.1:3015) if SearXNG found < 3 threads
    if len([i for i in items if i["is_thread"]]) < 2:
        ok_fc, data_fc, _ = firecrawl_local_tools_call(
            "firecrawl_local_search",
            {"query": core, "limit": 6, "domains": ["reddit.com"]},
            timeout_s=20,
        )
        if ok_fc and isinstance(data_fc, dict):
            out["reachable"] = True
            _collect_from_rows(data_fc.get("results") or [])

    # Put actual /comments/ discussion threads ahead of bare subreddit hubs
    items.sort(key=lambda x: (not x["is_thread"], x["date"] == ""), reverse=False)
    items = items[:8]

    # Hydrate top 1-2 comment threads through local Docker Firecrawl /v2/scrape ($0)
    if fc_base:
        max_hyd = 1 if depth == "quick" else 2
        thread_targets = [it for it in items if it["is_thread"]][:max_hyd]
        for it in thread_targets:
            scraped, _ = firecrawl_v2_scrape(it["url"], fc_base, timeout_s=30)
            if scraped and scraped.get("excerpt"):
                cleaned = _clean_reddit_markdown(scraped["excerpt"])
                if len(cleaned) >= 120:
                    it["excerpt"] = cleaned
                    out["hydrated"] += 1

    out["items"] = items
    out["ok"] = len(items) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def run_searxng(topic: str, depth: str, angle: str = "benchmark release migration", engines: str = "", fc_base: str = "", fc_healthy: bool = False) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {"engine": "searxng", "ok": False, "elapsed_s": 0.0, "items": [], "domains": [], "error": ""}
    core = core_query(topic, max_words=3)
    queries = [
        {"q": topic, "format": "json"},
        {"q": f"{core} {angle}", "format": "json"},
    ]
    if depth == "deep":
        queries.append({"q": f"{core} alternatives comparison production", "format": "json"})

    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    topic_terms = ds.tokens_of(topic, 6)
    for idx_q, base_params in enumerate(queries):
        params = dict(base_params)
        if engines:
            params["engines"] = engines
        url = f"{SEARXNG_URL.rstrip('/')}/search?" + urllib.parse.urlencode(params)
        code, data, err = http_json(url, timeout=20)
        # If explicit engines returned nothing, retry once without engines filter for portability
        if engines and (code != 200 or not isinstance(data, dict) or not data.get("results")):
            url2 = f"{SEARXNG_URL.rstrip('/')}/search?" + urllib.parse.urlencode(base_params)
            code, data, err = http_json(url2, timeout=20)
        if code == 200 and isinstance(data, dict):
            for r in data.get("results", [])[:20]:
                u = canonical_url(r.get("url") or "")
                if not u or u in seen:
                    continue
                title = (r.get("title") or "").strip()
                snippet = (r.get("content") or "")[:260].strip()
                if topic_terms:
                    hay = f"{title} {snippet} {u}".lower()
                    if not ds._has_term(hay, topic_terms, 1):
                        continue
                seen.add(u)
                items.append({
                    "title": title,
                    "url": u,
                    "domain": domain_of(u),
                    "snippet": snippet,
                    "date": str(r.get("publishedDate") or "")[:10],
                    "engines": r.get("engines") or [r.get("engine") or "searxng"],
                    "recent_query": idx_q == 1,
                })
        elif err:
            errors.append(err)

    # Backup through Local Firecrawl /v2/search if SearXNG returned 0 and local Firecrawl is healthy
    if not items and fc_healthy and fc_base:
        code_fc, data_fc, _ = http_json(
            f"{fc_base.rstrip('/')}/v2/search",
            method="POST",
            payload={"query": topic, "limit": 8},
            headers={"X-Firecrawl-Mode": "local"},
            timeout=25,
        )
        if code_fc == 200 and isinstance(data_fc, dict) and data_fc.get("success"):
            web_rows = ((data_fc.get("data") or {}).get("web") or []) if isinstance(data_fc.get("data"), dict) else []
            for r in web_rows:
                u = canonical_url(r.get("url") or "")
                if not u or u in seen:
                    continue
                seen.add(u)
                items.append({
                    "title": (r.get("title") or "").strip(),
                    "url": u,
                    "domain": domain_of(u),
                    "snippet": (r.get("description") or "")[:260].strip(),
                    "date": "",
                    "engines": ["firecrawl-v2-search"],
                    "recent_query": False,
                })

    out["items"] = items[:25]
    out["domains"] = [d for d, _ in Counter(i["domain"] for i in items if i["domain"]).most_common(10)]
    out["ok"] = len(items) > 0
    if not out["ok"] and errors:
        out["error"] = "; ".join(errors)
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def clean_markdown(md: str) -> str:
    md = re.sub(r"!\[[^\]]*\]\(data:image/[^)]+\)", "", md)
    md = re.sub(r"data:image/[a-zA-Z0-9+/=%;,._-]+", "", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


_DROP_BLOCKS_RE = re.compile(
    r"<(script|style|noscript|svg|nav|header|footer|form|aside|iframe)\b[^>]*>.*?</\1\s*>", re.I | re.S
)
_BLOCK_TAG_RE = re.compile(r"</?(p|div|section|article|li|ul|ol|h[1-6]|br|tr|table|blockquote|pre)\b[^>]*>", re.I)


def direct_fetch_text(url: str) -> tuple[str, str]:
    """Keyless GET + crude main-text extraction. Returns (title, text)."""
    code, body, _ = http_text(url, timeout=15)
    if code != 200 or not body or "<" not in body[:2000]:
        return "", ""
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
    main = re.search(r"<(main|article)\b[^>]*>(.*?)</\1>", body, re.I | re.S)
    chunk = main.group(2) if main else body
    chunk = _DROP_BLOCKS_RE.sub(" ", chunk)
    chunk = _BLOCK_TAG_RE.sub("\n", chunk)
    chunk = re.sub(r"<[^>]+>", " ", chunk)
    text = html.unescape(chunk)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if len(ln) > 40]  # drop menu crumbs
    return title, "\n".join(lines)


def run_local_firecrawl_scrape(candidate_urls: list[str], max_pages: int = 4, fc_base: str = "", fc_healthy: bool = True) -> dict[str, Any]:
    t0 = time.time()
    fc_url = fc_base.rstrip("/") if fc_base else ""
    out: dict[str, Any] = {
        "engine": "firecrawl-local",
        "ok": False,
        "elapsed_s": 0.0,
        "endpoint": fc_url,
        "pages": [],
        "local_pages": 0,
        "fallback_pages": 0,
        "errors": [],
    }
    skip_domains = {
        "reddit.com", "old.reddit.com", "x.com", "twitter.com", "youtube.com",
        "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "linkedin.com",
    }
    picked: list[str] = []
    seen_dom: set[str] = set()
    for raw_u in candidate_urls:
        u = canonical_url(raw_u)
        if not u:
            continue
        dom = domain_of(u)
        if not dom or dom in skip_domains or any(dom.endswith("." + s) for s in skip_domains):
            continue
        if dom in seen_dom:
            continue
        seen_dom.add(dom)
        picked.append(u)
        if len(picked) >= max_pages:
            break

    ar_bin = find_cmd("agent-reach.exe", "agent-reach")

    def _scrape_one(url: str) -> dict[str, Any] | None:
        err = "firecrawl not running"
        if fc_healthy and fc_url:
            scraped, err = firecrawl_v2_scrape(url, fc_url, timeout_s=55)
            if scraped:
                return scraped
        if ar_bin:
            try:
                p = subprocess.run(
                    [ar_bin, "web", "read", url],
                    capture_output=True,
                    timeout=25,
                    env=clean_env(),
                )
                txt = p.stdout.decode("utf-8", errors="replace").strip()
                idx = txt.find("{")
                if idx != -1:
                    d = json.loads(txt[idx:])
                    items = d.get("items") or []
                    if d.get("ok") and items and len(items[0].get("text") or "") >= 200:
                        body = items[0]["text"]
                        return {
                            "url": url,
                            "domain": domain_of(url),
                            "title": (items[0].get("title") or "").strip(),
                            "backend": f"agent-reach/{d.get('backend', 'jina')}",
                            "chars": len(body),
                            "excerpt": body[:1800],
                        }
            except Exception:
                pass
        # Last resort: plain keyless HTTP GET + stdlib HTML-to-text (no JS rendering).
        title, body = direct_fetch_text(url)
        if len(body) >= 300:
            return {
                "url": url,
                "domain": domain_of(url),
                "title": title,
                "backend": "direct-fetch",
                "chars": len(body),
                "excerpt": body[:1800],
            }
        out["errors"].append(f"{domain_of(url)}:{err}")
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for f in [ex.submit(_scrape_one, u) for u in picked]:
            try:
                res = f.result()
                if res:
                    if res["backend"] == "firecrawl-docker-local":
                        out["local_pages"] += 1
                    else:
                        out["fallback_pages"] += 1
                    out["pages"].append(res)
            except Exception as e:
                out["errors"].append(str(e)[:120])

    out["ok"] = len(out["pages"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def run_github_telemetry(topic: str, explicit_repos: list[str]) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "github",
        "ok": False,
        "reachable": False,
        "backend": "none",
        "elapsed_s": 0.0,
        "repos": [],
        "similar_tools": [],
        "total_stars": 0,
        "total_open_issues": 0,
        "error": "",
    }
    gh_bin = find_cmd("gh.exe", "gh")
    use_gh = False
    if gh_bin:
        try:
            chk = subprocess.run(
                [gh_bin, "auth", "status"],
                capture_output=True, timeout=6, env=clean_env(keep=GH_FREE_KEYS),
            )
            use_gh = chk.returncode == 0
        except Exception:
            use_gh = False

    out["backend"] = "gh-cli" if use_gh else "github-rest-keyless"

    def _gh(path: str, params: dict[str, str] | None = None) -> Any:
        if use_gh and gh_bin:
            cmd = [gh_bin, "api", path, "-X", "GET"]
            if params:
                for k, v in params.items():
                    cmd += ["-f", f"{k}={v}"]
            try:
                p = subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=20, env=clean_env(keep=GH_FREE_KEYS),
                )
                if p.returncode == 0:
                    return json.loads(p.stdout)
            except Exception:
                pass
        # Keyless GitHub REST API fallback (60 req/hr free unauthenticated quota)
        qs = ("?" + urllib.parse.urlencode(params)) if params else ""
        url = f"https://api.github.com/{path.lstrip('/')}{qs}"
        code, data, _ = http_json(url, headers={"Accept": "application/vnd.github+json"}, timeout=12)
        if code == 200 and isinstance(data, (dict, list)):
            return data
        return None

    def _enrich_repo(full_name: str, base_obj: dict[str, Any] | None = None) -> dict[str, Any] | None:
        meta = base_obj or _gh(f"repos/{full_name}")
        if not isinstance(meta, dict) or not meta.get("full_name"):
            return None
        rel = _gh(f"repos/{meta['full_name']}/releases/latest")
        latest_tag = rel.get("tag_name") if isinstance(rel, dict) else ""
        latest_date = (rel.get("published_at") or "")[:10] if isinstance(rel, dict) else ""
        rel_notes = (rel.get("body") or "")[:360].replace("\r", " ").replace("\n", " ").strip() if isinstance(rel, dict) else ""
        return {
            "repo": meta["full_name"],
            "url": meta.get("html_url") or f"https://github.com/{meta['full_name']}",
            "stars": int(meta.get("stargazers_count") or 0),
            "forks": int(meta.get("forks_count") or 0),
            "open_issues": int(meta.get("open_issues_count") or 0),
            "pushed_at": (meta.get("pushed_at") or "")[:10],
            "language": meta.get("language") or "-",
            "license": (meta.get("license") or {}).get("spdx_id") or "-",
            "topics": (meta.get("topics") or [])[:6],
            "homepage": (meta.get("homepage") or "").strip(),
            "description": (meta.get("description") or "")[:180].strip(),
            "latest_release": latest_tag,
            "latest_release_date": latest_date,
            "release_notes_excerpt": rel_notes,
        }

    q1 = core_query(topic, max_words=4)
    search_data = _gh("search/repositories", {"q": q1, "sort": "stars", "order": "desc", "per_page": "8"})
    if isinstance(search_data, dict):
        out["reachable"] = True
    discovered = search_data.get("items", []) if isinstance(search_data, dict) else []
    if len(discovered) < 4:
        q2 = core_query(topic, max_words=2)
        if q2 != q1:
            more = _gh("search/repositories", {"q": q2, "sort": "stars", "order": "desc", "per_page": "8"})
            if isinstance(more, dict):
                discovered.extend(more.get("items", []))

    seen: set[str] = set()
    targets: list[tuple[str, dict[str, Any] | None]] = []
    for rp in explicit_repos[:6]:
        if rp not in seen:
            seen.add(rp)
            targets.append((rp, None))
    for it in discovered:
        fn = it.get("full_name")
        if fn and fn not in seen:
            seen.add(fn)
            targets.append((fn, it))
        if len(targets) >= 8:
            break

    enriched: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        for f in [ex.submit(_enrich_repo, fn, obj) for fn, obj in targets]:
            try:
                r = f.result()
                if r:
                    enriched.append(r)
            except Exception:
                pass

    if len(enriched) < 6 and enriched:
        generic_topics = {"javascript", "typescript", "python", "rust", "go", "cli", "tool", "library", "framework", "open-source"}
        peer_topic = ""
        for r in enriched[:3]:
            for tp in r.get("topics", []):
                if tp.lower() not in generic_topics:
                    peer_topic = tp
                    break
            if peer_topic:
                break
        if peer_topic:
            peer_data = _gh("search/repositories", {"q": f"topic:{peer_topic}", "sort": "stars", "order": "desc", "per_page": "6"})
            if isinstance(peer_data, dict):
                peer_targets = []
                for it in peer_data.get("items", []):
                    fn = it.get("full_name")
                    if fn and fn not in seen:
                        seen.add(fn)
                        peer_targets.append((fn, it))
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                    for f in [ex.submit(_enrich_repo, fn, obj) for fn, obj in peer_targets[:4]]:
                        try:
                            r = f.result()
                            if r:
                                enriched.append(r)
                        except Exception:
                            pass

    enriched.sort(key=lambda x: x["stars"], reverse=True)
    out["repos"] = enriched[:6]
    out["similar_tools"] = enriched[:10]
    out["total_stars"] = sum(r["stars"] for r in out["repos"])
    out["total_open_issues"] = sum(r["open_issues"] for r in out["repos"])
    out["ok"] = len(enriched) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def _clean_hn_html(raw_html: str) -> str:
    txt = re.sub(r"<p\s*/?>", " ", raw_html or "", flags=re.I)
    txt = re.sub(r"<pre><code>.*?</code></pre>", " [code] ", txt, flags=re.I | re.S)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(re.sub(r"\s+", " ", txt)).strip()
    return txt


def fetch_hn_comments(stories: list[dict[str, Any]], max_stories: int = 4, max_quotes: int = 6) -> list[dict[str, Any]]:
    """Fetch high-signal verbatim practitioner quotes from top HN stories via keyless Algolia items API."""
    targets = [s for s in stories if s.get("id") and int(s.get("comments") or 0) >= 3][:max_stories]
    if not targets:
        return []

    def _one_story(st: dict[str, Any]) -> list[dict[str, Any]]:
        code, data, _ = http_json(f"https://hn.algolia.com/api/v1/items/{st['id']}", timeout=10)
        if code != 200 or not isinstance(data, dict):
            return []
        found: list[dict[str, Any]] = []
        for child in (data.get("children") or [])[:12]:
            if not isinstance(child, dict):
                continue
            author = str(child.get("author") or "").strip()
            cid = str(child.get("id") or "").strip()
            body = _clean_hn_html(str(child.get("text") or ""))
            if not cid or not author or len(body) < 80:
                continue
            low = body.lower()
            if low.startswith(("[dead]", "[flagged]", "[delayed]")) or "http" in low[:25]:
                continue
            replies = len(child.get("children") or [])
            score = min(len(body), 420) / 100.0 + replies * 1.5
            found.append({
                "source": "Hacker News",
                "author": author,
                "story_title": st.get("title") or "",
                "url": f"https://news.ycombinator.com/item?id={cid}",
                "date": str(child.get("created_at") or st.get("date") or "")[:10],
                "text": body[:340] + ("…" if len(body) > 340 else ""),
                "replies": replies,
                "_score": score,
            })
        found.sort(key=lambda x: x["_score"], reverse=True)
        return found[:2]

    quotes: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for batch in ex.map(_one_story, targets):
            quotes.extend(batch)
    quotes.sort(key=lambda x: x.get("_score", 0), reverse=True)
    for q in quotes:
        q.pop("_score", None)
    return quotes[:max_quotes]


def run_hn_algolia(topic: str) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "hackernews", "ok": False, "reachable": False, "elapsed_s": 0.0,
        "items": [], "quotes": [], "points": 0, "comments": 0,
    }
    ts_30d = int(CUTOFF_30D.timestamp())
    q_primary = core_query(topic, max_words=3)
    q_fallback = core_query(topic, max_words=2)
    urls = [
        "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": q_primary, "tags": "story", "hitsPerPage": 12, "numericFilters": f"created_at_i>{ts_30d}"}),
        "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": q_primary, "tags": "story", "hitsPerPage": 10}),
    ]
    if q_fallback != q_primary:
        urls.append("https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": q_fallback, "tags": "story", "hitsPerPage": 8}))
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for u in urls:
        code, data, _ = http_json(u, timeout=12)
        if code == 200 and isinstance(data, dict):
            out["reachable"] = True
            for h in data.get("hits", []):
                oid = str(h.get("objectID") or "")
                if not oid or oid in seen:
                    continue
                seen.add(oid)
                pts = int(h.get("points") or 0)
                cmts = int(h.get("num_comments") or 0)
                items.append({
                    "id": oid,
                    "title": (h.get("title") or "").strip(),
                    "url": f"https://news.ycombinator.com/item?id={oid}",
                    "external_url": h.get("url") or "",
                    "author": h.get("author") or "",
                    "points": pts,
                    "comments": cmts,
                    "date": (h.get("created_at") or "")[:10],
                })
        if len(items) >= 12 and u == urls[1]:
            break
    items.sort(key=lambda x: (x["date"] >= CUTOFF_30D.strftime("%Y-%m-%d"), x["points"]), reverse=True)
    out["items"] = items[:15]
    out["quotes"] = fetch_hn_comments(out["items"], max_stories=4, max_quotes=6)
    out["points"] = sum(i["points"] for i in out["items"])
    out["comments"] = sum(i["comments"] for i in out["items"])
    out["ok"] = len(out["items"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def run_polymarket(topic: str) -> dict[str, Any]:
    """Keyless Polymarket Gamma public-search for relevant prediction/event markets (implied % only)."""
    t0 = time.time()
    out: dict[str, Any] = {"engine": "polymarket", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": []}
    q = core_query(topic, max_words=3)
    terms = ds.tokens_of(topic, 6)
    if not q or len(terms) < 1:
        out["reachable"] = True
        return out
    url = "https://gamma-api.polymarket.com/public-search?" + urllib.parse.urlencode({"q": q, "limit_per_type": 6})
    code, data, _ = http_json(url, timeout=10)
    if code == 200 and isinstance(data, dict):
        out["reachable"] = True
        events = data.get("events") or []
        req_match = min(2, len(terms))
        for ev in events:
            if not isinstance(ev, dict):
                continue
            title = str(ev.get("title") or "").strip()
            slug = str(ev.get("slug") or "").strip()
            if not title or not slug:
                continue
            markets = ev.get("markets") or []
            active_mkts = [m for m in markets if isinstance(m, dict) and not m.get("closed")]
            if not active_mkts:
                continue
            blob = f"{title} " + " ".join(str(m.get("question") or "") for m in active_mkts[:3])
            if not ds._has_term(blob.lower(), terms, req_match):
                continue
            odds: list[str] = []
            for m in active_mkts[:3]:
                q_txt = str(m.get("groupItemTitle") or m.get("question") or "").strip()
                raw_prices = m.get("outcomePrices")
                try:
                    prices = json.loads(raw_prices) if isinstance(raw_prices, str) else (raw_prices or [])
                    yes_p = round(float(prices[0]) * 100) if prices else None
                except Exception:
                    yes_p = None
                if yes_p is not None and 0 <= yes_p <= 100:
                    odds.append(f"{q_txt[:42]}: {yes_p}%" if len(active_mkts) > 1 else f"Yes {yes_p}% / No {100 - yes_p}%")
            if not odds:
                continue
            out["items"].append({
                "title": title,
                "url": f"https://polymarket.com/event/{slug}",
                "odds": "; ".join(odds[:3]),
                "end_date": str(ev.get("endDate") or "")[:10],
                "date": TODAY_STR,
            })
            if len(out["items"]) >= 4:
                break
    out["ok"] = len(out["items"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def build_evidence_clusters(
    topic: str,
    gh: dict[str, Any],
    hn: dict[str, Any],
    red: dict[str, Any],
    ar: dict[str, Any],
    so: dict[str, Any],
    lob: dict[str, Any],
    web_items: list[dict[str, Any]],
    sweep: dict[str, Any],
    feeds: dict[str, Any],
    arx: dict[str, Any],
    poly: dict[str, Any],
) -> list[dict[str, Any]]:
    """Group findings across independent source families and tag corroboration vs single-source uncertainty."""
    topic_terms = set(ds.tokens_of(topic, 8))
    records: list[dict[str, Any]] = []

    def _add(fam: str, title: str, url: str, date: str = "", tier: int = 3, weight: float = 1.0, key_hint: str = "") -> None:
        u = canonical_url(url) if url else ""
        if not title and not u:
            return
        records.append({
            "family": fam, "title": title.strip()[:140], "url": u,
            "date": (date or "")[:10], "tier": tier, "weight": weight, "key_hint": key_hint.lower().strip(),
        })

    for r in gh.get("similar_tools", [])[:10]:
        _add("github", f"{r['repo']} ({r['stars']:,}★)", r["url"], r.get("pushed_at", ""), tier=1, weight=2.5, key_hint=r["repo"])
    for it in hn.get("items", [])[:12]:
        ext = canonical_url(it.get("external_url") or "")
        hint = re.sub(r"^https?://github\.com/([^/]+/[^/]+).*$", r"\1", ext) if "github.com/" in ext else ""
        _add("hackernews", it["title"], it["url"], it.get("date", ""), tier=2, weight=1.6 + min(it.get("points", 0), 300) / 200.0, key_hint=hint or ext)
    for it in red.get("items", [])[:8]:
        _add("reddit", it["title"], it["url"], it.get("date", ""), tier=3, weight=1.4 if it.get("excerpt") else 1.0)
    for it in ar.get("youtube", [])[:6]:
        _add("youtube", it["title"], it["url"], it.get("date", ""), tier=3, weight=1.4 if it.get("transcript") else 0.9)
    for it in lob.get("items", [])[:6]:
        ext = canonical_url(it.get("external_url") or "")
        _add("lobsters", it["title"], it["url"], it.get("date", ""), tier=2, weight=1.4, key_hint=ext)
    for it in so.get("items", [])[:6]:
        _add("stackoverflow", it["title"], it["url"], it.get("date", ""), tier=2, weight=1.2)
    for it in sweep.get("items", [])[:18]:
        _add("trusted", it["title"], it["url"], it.get("date", ""), tier=int(it.get("tier") or 1), weight=2.2 if it.get("tier") == 1 else 1.6)
    for it in feeds.get("items", [])[:18]:
        _add("regional", it["title"], it["url"], it.get("date", ""), tier=3, weight=1.2)
    for it in web_items[:15]:
        info = ds.trust_info(it["url"])
        _add("web", it["title"], it["url"], it.get("date", ""), tier=int(info["t"]) if info else 3, weight=1.5 if info else 0.9)
    for it in arx.get("items", [])[:5]:
        _add("arxiv", it["title"], it["url"], it.get("date", ""), tier=1, weight=1.8)
    for it in poly.get("items", [])[:4]:
        _add("polymarket", f"{it['title']} ({it['odds']})", it["url"], it.get("date", ""), tier=3, weight=1.2)

    clusters: list[dict[str, Any]] = []
    for rec in records:
        toks = [w for w in ds.tokens_of(rec["title"], 10) if w not in topic_terms and len(w) >= 3]
        tok_set = set(toks)
        placed = False
        for cl in clusters:
            # Match by explicit shared URL/repo key or >= 2 distinctive non-topic tokens
            same_key = bool(rec["key_hint"] and rec["key_hint"] in cl["keys"]) or bool(rec["url"] and rec["url"] in cl["urls"])
            shared_toks = tok_set & cl["tokens"]
            if same_key or len(shared_toks) >= 2:
                cl["items"].append(rec)
                cl["families"].add(rec["family"])
                cl["tier"] = min(cl["tier"], rec["tier"])
                cl["score"] += rec["weight"]
                if rec["url"]:
                    cl["urls"].add(rec["url"])
                if rec["key_hint"]:
                    cl["keys"].add(rec["key_hint"])
                cl["tokens"] |= tok_set
                if rec["date"] > cl["latest_date"]:
                    cl["latest_date"] = rec["date"]
                placed = True
                break
        if not placed:
            clusters.append({
                "label": rec["title"],
                "items": [rec],
                "families": {rec["family"]},
                "tier": rec["tier"],
                "score": rec["weight"],
                "urls": {rec["url"]} if rec["url"] else set(),
                "keys": {rec["key_hint"]} if rec["key_hint"] else set(),
                "tokens": set(tok_set),
                "latest_date": rec["date"],
            })

    out_clusters: list[dict[str, Any]] = []
    for cl in clusters:
        fams = sorted(cl["families"])
        if len(fams) >= 2:
            status = "corroborated"
        elif cl["tier"] <= 2 or cl["score"] >= 1.5:
            status = "single-source"
        else:
            status = "thin-evidence"
        # Pick best representative title (prefer tier 1/github/trusted)
        best = sorted(cl["items"], key=lambda x: (x["tier"], -x["weight"]))[0]
        seen_u: set[str] = set()
        refs: list[dict[str, str]] = []
        for it in sorted(cl["items"], key=lambda x: (x["tier"], -x["weight"])):
            if it["url"] and it["url"] not in seen_u:
                seen_u.add(it["url"])
                refs.append({"source": it["family"], "title": it["title"][:90], "url": it["url"], "date": it["date"]})
            if len(refs) >= 3:
                break
        out_clusters.append({
            "label": best["title"],
            "corroboration": status,
            "source_types": fams,
            "source_count": len(fams),
            "item_count": len(cl["items"]),
            "tier": cl["tier"],
            "latest_date": cl["latest_date"],
            "score": round(cl["score"] + len(fams) * 1.5, 2),
            "refs": refs,
        })

    out_clusters.sort(key=lambda c: (c["source_count"] >= 2, c["score"], -c["tier"], c["latest_date"]), reverse=True)
    return out_clusters[:10]


def run_entity_comparison(
    entities: list[str],
    gh_repos: list[dict[str, Any]],
    searx_healthy: bool,
    site_engines: str = "",
) -> list[dict[str, Any]]:
    """Run balanced per-entity ground-truth probes when --compare is specified."""
    if not entities:
        return []
    gh_bin = find_cmd("gh.exe", "gh")
    use_gh = False
    if gh_bin:
        try:
            use_gh = subprocess.run([gh_bin, "auth", "status"], capture_output=True, timeout=5, env=clean_env(keep=GH_FREE_KEYS)).returncode == 0
        except Exception:
            use_gh = False

    def _probe_entity(ent: str) -> dict[str, Any]:
        low = ent.lower().strip()
        row: dict[str, Any] = {
            "entity": ent.strip(),
            "repo": "",
            "repo_url": "",
            "stars": 0,
            "license": "-",
            "latest_release": "",
            "pushed_at": "",
            "hn_hits": 0,
            "hn_top_url": "",
            "reddit_hits": 0,
            "reddit_top_url": "",
        }
        # Reuse already-fetched GitHub repos if name matches cleanly
        matched_repo = next(
            (r for r in gh_repos if low in r.get("repo", "").lower().split("/")[-1] or low == r.get("repo", "").lower()),
            None,
        )
        if not matched_repo:
            if "/" in ent and " " not in ent:
                if use_gh and gh_bin:
                    p = subprocess.run([gh_bin, "api", f"repos/{ent}"], capture_output=True, text=True, timeout=12, env=clean_env(keep=GH_FREE_KEYS))
                    if p.returncode == 0:
                        try:
                            matched_repo = json.loads(p.stdout)
                        except ValueError:
                            pass
                if not matched_repo:
                    c, d, _ = http_json(f"https://api.github.com/repos/{ent}", headers={"Accept": "application/vnd.github+json"}, timeout=10)
                    if c == 200 and isinstance(d, dict):
                        matched_repo = d
            else:
                q_params = {"q": ent, "sort": "stars", "order": "desc", "per_page": "3"}
                data = None
                if use_gh and gh_bin:
                    p = subprocess.run(
                        [gh_bin, "api", "search/repositories", "-X", "GET", "-f", f"q={ent}", "-f", "sort=stars", "-f", "order=desc", "-f", "per_page=3"],
                        capture_output=True, text=True, timeout=12, env=clean_env(keep=GH_FREE_KEYS),
                    )
                    if p.returncode == 0:
                        try:
                            data = json.loads(p.stdout)
                        except ValueError:
                            pass
                if not data:
                    c, d, _ = http_json(
                        "https://api.github.com/search/repositories?" + urllib.parse.urlencode(q_params),
                        headers={"Accept": "application/vnd.github+json"}, timeout=10,
                    )
                    if c == 200 and isinstance(d, dict):
                        data = d
                if isinstance(data, dict) and data.get("items"):
                    matched_repo = data["items"][0]

        if isinstance(matched_repo, dict):
            row["repo"] = matched_repo.get("repo") or matched_repo.get("full_name") or ""
            row["repo_url"] = matched_repo.get("url") if str(matched_repo.get("url", "")).startswith("https://github.com/") else (matched_repo.get("html_url") or "")
            row["stars"] = int(matched_repo.get("stars") if "stars" in matched_repo else (matched_repo.get("stargazers_count") or 0))
            lic = matched_repo.get("license")
            row["license"] = (lic.get("spdx_id") if isinstance(lic, dict) else lic) or "-"
            row["latest_release"] = matched_repo.get("latest_release") or ""
            row["pushed_at"] = str(matched_repo.get("pushed_at") or "")[:10]

        # Keyless HN check per entity
        c_hn, d_hn, _ = http_json(
            "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": ent, "tags": "story", "hitsPerPage": 5}),
            timeout=10,
        )
        if c_hn == 200 and isinstance(d_hn, dict):
            hits = d_hn.get("hits") or []
            row["hn_hits"] = int(d_hn.get("nbHits") or len(hits))
            if hits:
                oid = hits[0].get("objectID")
                if oid:
                    row["hn_top_url"] = f"https://news.ycombinator.com/item?id={oid}"

        # Optional local SearXNG Reddit count per entity
        if searx_healthy:
            params: dict[str, str] = {"q": f"{ent} site:reddit.com/r/", "format": "json"}
            if site_engines:
                params["engines"] = site_engines
            c_r, d_r, _ = http_json(f"{SEARXNG_URL.rstrip('/')}/search?" + urllib.parse.urlencode(params), timeout=12)
            if c_r == 200 and isinstance(d_r, dict):
                r_rows = [r for r in (d_r.get("results") or []) if "reddit.com/r/" in str(r.get("url") or "")]
                row["reddit_hits"] = len(r_rows)
                if r_rows:
                    row["reddit_top_url"] = canonical_url(r_rows[0].get("url") or "")
        return row

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        return list(ex.map(_probe_entity, entities[:5]))


def run_stackoverflow(topic: str) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {"engine": "stackoverflow", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "votes": 0}
    queries = [core_query(topic, max_words=3)]
    q2 = core_query(topic, max_words=2)
    if q2 not in queries:
        queries.append(q2)
    for q_try in queries:
        url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode({
            "order": "desc",
            "sort": "relevance",
            "q": q_try,
            "site": "stackoverflow",
            "pagesize": 8,
        })
        code, data, _ = http_json(url, timeout=12)
        if code == 200 and isinstance(data, dict):
            out["reachable"] = True
            if data.get("items"):
                for q in data.get("items", []):
                    d_obj = parse_iso_date(q.get("last_activity_date"))
                    out["items"].append({
                        "title": html.unescape(q.get("title") or ""),
                        "url": q.get("link") or "",
                        "score": int(q.get("score") or 0),
                        "answers": int(q.get("answer_count") or 0),
                        "answered": bool(q.get("is_answered")),
                        "tags": q.get("tags") or [],
                        "date": d_obj.strftime("%Y-%m-%d") if d_obj else "",
                    })
                break
    out["votes"] = sum(i["score"] for i in out["items"])
    out["ok"] = len(out["items"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def parse_lobsters_html(body: str, limit: int = 8) -> list[dict[str, Any]]:
    """Parse Lobste.rs search HTML cleanly even when nested tag <li> items exist inside each story."""
    items: list[dict[str, Any]] = []
    blocks = re.split(r'<div[^>]*class="story_liner[^"]*"[^>]*>', body)[1:]
    for b in blocks[:limit]:
        m_title = re.search(r'<a[^>]*class="u-url"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m_title:
            continue
        m_score = re.search(r'class="upvoter"[^>]*>(\d+)</a>|<div class="score">(\d+)</div>', b, re.S)
        m_disc = re.search(r'href="(/s/[a-zA-Z0-9]+(?:/[^"]*)?)"[^>]*>(.*?)</a>', b, re.S)
        m_cmt_num = re.search(r'(\d+)\s*comments?', m_disc.group(2) if m_disc else "", re.I)
        m_date = re.search(r'(?:datetime|title)="(\d{4}-\d{2}-\d{2})', b)
        score = int((m_score.group(1) or m_score.group(2)) if m_score else 0)
        ext_url = html.unescape(m_title.group(1))
        cmt_url = ("https://lobste.rs" + m_disc.group(1)) if m_disc else ext_url
        items.append({
            "title": html.unescape(re.sub(r"<[^>]+>", "", m_title.group(2))).strip(),
            "url": cmt_url,
            "external_url": ext_url,
            "score": score,
            "comments": int(m_cmt_num.group(1)) if m_cmt_num else 0,
            "date": m_date.group(1) if m_date else "",
        })
    return items


def run_lobsters(topic: str) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {"engine": "lobsters", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "votes": 0}
    queries = [core_query(topic, max_words=3)]
    q2 = core_query(topic, max_words=2)
    if q2 not in queries:
        queries.append(q2)
    for q_try in queries:
        url = "https://lobste.rs/search?" + urllib.parse.urlencode({"q": q_try, "what": "stories", "order": "relevance"})
        code, body, _ = http_text(url, timeout=12)
        if code == 200 and body:
            out["reachable"] = True
            parsed = parse_lobsters_html(body, limit=8)
            if parsed:
                out["items"] = parsed
                break
    out["votes"] = sum(i["score"] for i in out["items"])
    out["ok"] = len(out["items"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def compute_eol_status(eol_raw: Any) -> tuple[str, int | None]:
    if isinstance(eol_raw, bool):
        return ("eol" if eol_raw else "active"), None
    s = str(eol_raw or "").strip()
    if s.lower() == "true":
        return "eol", -1
    if s.lower() == "false":
        return "active", None
    d = parse_iso_date(s)
    if not d:
        return "unknown", None
    days = (d.date() - NOW_UTC.date()).days
    if days < 0:
        return "eol", days
    if days <= 180:
        return "expiring", days
    return "active", days


def run_registries_eol_osv(packages: list[str], products: list[str]) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {
        "engine": "registries-eol-osv",
        "ok": False,
        "elapsed_s": 0.0,
        "packages": [],
        "eol": [],
        "eol_alerts": [],
        "advisories": [],
        "errors": [],
    }

    def _check_pkg(spec: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        if ":" in spec:
            eco, name = spec.split(":", 1)
        else:
            eco, name = "npm", spec
        eco = eco.strip().lower()
        name = name.strip()
        if not name:
            return None, []

        pkg_info: dict[str, Any] | None = None
        osv_eco = ""

        if eco in ("npm", "node", "js", "ts"):
            osv_eco = "npm"
            code, data, _ = http_json(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@/')}", timeout=12)
            if code == 200 and isinstance(data, dict):
                latest = (data.get("dist-tags") or {}).get("latest") or ""
                rel_date = ((data.get("time") or {}).get(latest) or "")[:10]
                _, dl_data, _ = http_json(f"https://api.npmjs.org/downloads/point/last-month/{urllib.parse.quote(name, safe='@/')}", timeout=8)
                downloads = int(dl_data.get("downloads") or 0) if isinstance(dl_data, dict) else 0
                pkg_info = {
                    "ecosystem": "npm",
                    "name": name,
                    "latest_version": latest,
                    "release_date": rel_date,
                    "monthly_downloads": downloads,
                    "license": str(data.get("license") or "-"),
                    "url": f"https://www.npmjs.com/package/{name}",
                }
        elif eco in ("pypi", "py", "python", "pip"):
            osv_eco = "PyPI"
            code, data, _ = http_json(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json", timeout=12)
            if code == 200 and isinstance(data, dict):
                info = data.get("info") or {}
                ver = info.get("version") or ""
                files = (data.get("releases") or {}).get(ver) or []
                rel_date = (files[-1].get("upload_time_iso_8601") or "")[:10] if files else ""
                pkg_info = {
                    "ecosystem": "PyPI",
                    "name": name,
                    "latest_version": ver,
                    "release_date": rel_date,
                    "requires_python": info.get("requires_python") or "",
                    "license": (info.get("license_expression") or info.get("license") or "-")[:40],
                    "url": f"https://pypi.org/project/{name}/",
                }
        elif eco in ("cargo", "crates", "rust"):
            osv_eco = "crates.io"
            code, data, _ = http_json(f"https://crates.io/api/v1/crates/{urllib.parse.quote(name)}", timeout=12)
            if code == 200 and isinstance(data, dict):
                c = data.get("crate") or {}
                pkg_info = {
                    "ecosystem": "crates.io",
                    "name": name,
                    "latest_version": c.get("newest_version") or c.get("max_stable_version") or "",
                    "release_date": (c.get("updated_at") or "")[:10],
                    "recent_downloads": int(c.get("recent_downloads") or 0),
                    "url": f"https://crates.io/crates/{name}",
                }
        elif eco in ("go", "golang"):
            osv_eco = "Go"
            escaped = re.sub(r"[A-Z]", lambda m: "!" + m.group().lower(), name)  # Go module proxy case-encoding
            code, data, _ = http_json(f"https://proxy.golang.org/{escaped}/@latest", timeout=12)
            if code == 200 and isinstance(data, dict):
                pkg_info = {
                    "ecosystem": "Go",
                    "name": name,
                    "latest_version": data.get("Version") or "",
                    "release_date": (data.get("Time") or "")[:10],
                    "license": "-",
                    "url": f"https://pkg.go.dev/{name}",
                }

        elif eco in ("gem", "rubygems", "ruby"):
            osv_eco = "RubyGems"
            code, data, _ = http_json(f"https://rubygems.org/api/v1/gems/{urllib.parse.quote(name)}.json", timeout=12)
            if code == 200 and isinstance(data, dict):
                pkg_info = {
                    "ecosystem": "RubyGems",
                    "name": name,
                    "latest_version": data.get("version") or "",
                    "release_date": (data.get("version_created_at") or "")[:10],
                    "license": ", ".join(data.get("licenses") or []) or "-",
                    "url": f"https://rubygems.org/gems/{name}",
                }
        elif eco in ("pub", "dart", "flutter"):
            osv_eco = "Pub"
            code, data, _ = http_json(f"https://pub.dev/api/packages/{urllib.parse.quote(name)}", timeout=12)
            if code == 200 and isinstance(data, dict):
                latest = data.get("latest") or {}
                pkg_info = {
                    "ecosystem": "Pub",
                    "name": name,
                    "latest_version": latest.get("version") or "",
                    "release_date": (latest.get("published") or "")[:10],
                    "license": "-",
                    "url": f"https://pub.dev/packages/{name}",
                }
        elif eco in ("packagist", "composer", "php"):
            osv_eco = "Packagist"
            code, data, _ = http_json(f"https://repo.packagist.org/p2/{urllib.parse.quote(name, safe='/')}.json", timeout=12)
            if code == 200 and isinstance(data, dict):
                rels = (data.get("packages") or {}).get(name) or []
                if rels:
                    lic = rels[0].get("license") or []
                    pkg_info = {
                        "ecosystem": "Packagist",
                        "name": name,
                        "latest_version": str(rels[0].get("version") or "").lstrip("v"),
                        "release_date": (rels[0].get("time") or "")[:10],
                        "license": ", ".join(lic) if isinstance(lic, list) else str(lic or "-"),
                        "url": f"https://packagist.org/packages/{name}",
                    }
        elif eco in ("hex", "elixir", "erlang"):
            osv_eco = "Hex"
            code, data, _ = http_json(f"https://hex.pm/api/packages/{urllib.parse.quote(name)}", timeout=12)
            if code == 200 and isinstance(data, dict):
                rels = data.get("releases") or []
                latest = data.get("latest_stable_version") or data.get("latest_version") or ""
                rel_date = next((r.get("inserted_at") or "" for r in rels if r.get("version") == latest), "")[:10]
                pkg_info = {
                    "ecosystem": "Hex",
                    "name": name,
                    "latest_version": latest,
                    "release_date": rel_date,
                    "license": ", ".join((data.get("meta") or {}).get("licenses") or []) or "-",
                    "url": f"https://hex.pm/packages/{name}",
                }
        elif eco in ("nuget", "dotnet", "maven", "java", "gradle"):
            system, osv_eco = ("nuget", "NuGet") if eco in ("nuget", "dotnet") else ("maven", "Maven")
            code, data, _ = http_json(f"https://api.deps.dev/v3/systems/{system}/packages/{urllib.parse.quote(name, safe='')}", timeout=12)
            if code == 200 and isinstance(data, dict):
                vers = data.get("versions") or []
                cur = next((v for v in vers if v.get("isDefault")), vers[-1] if vers else None)
                if cur:
                    page = f"https://www.nuget.org/packages/{name}" if system == "nuget" else f"https://central.sonatype.com/artifact/{name.replace(':', '/')}"
                    pkg_info = {
                        "ecosystem": osv_eco,
                        "name": name,
                        "latest_version": (cur.get("versionKey") or {}).get("version") or "",
                        "release_date": (cur.get("publishedAt") or "")[:10],
                        "license": "-",
                        "url": page,
                    }

        advs: list[dict[str, Any]] = []
        if osv_eco:
            q_payload: dict[str, Any] = {"package": {"name": name, "ecosystem": osv_eco}}
            if pkg_info and pkg_info.get("latest_version"):
                q_payload["version"] = pkg_info["latest_version"]
            code, osv_data, _ = http_json("https://api.osv.dev/v1/query", method="POST", payload=q_payload, timeout=12)
            if code == 200 and isinstance(osv_data, dict):
                for v in (osv_data.get("vulns") or [])[:5]:
                    advs.append({
                        "package": f"{osv_eco}:{name}",
                        "version_checked": q_payload.get("version", "all"),
                        "id": v.get("id") or "",
                        "aliases": (v.get("aliases") or [])[:3],
                        "modified": (v.get("modified") or "")[:10],
                        "summary": (v.get("summary") or "")[:180],
                        "url": f"https://osv.dev/vulnerability/{v.get('id', '')}",
                    })
            else:  # an unanswered query is not a clean result
                out["errors"].append(f"OSV lookup failed for {osv_eco}:{name}")
        return pkg_info, advs

    def _check_eol(product: str) -> dict[str, Any] | None:
        slug = product.strip().lower()
        if not slug:
            return None
        code, data, _ = http_json(f"https://endoflife.date/api/{urllib.parse.quote(slug)}.json", timeout=10)
        if code == 200 and isinstance(data, list) and data:
            cycles = []
            for cyc in data[:5]:
                eol_raw = cyc.get("eol", "")
                status, days_left = compute_eol_status(eol_raw)
                cycles.append({
                    "cycle": str(cyc.get("cycle", "")),
                    "latest": str(cyc.get("latest", "")),
                    "releaseDate": str(cyc.get("releaseDate", "")),
                    "eol": str(eol_raw),
                    "lts": bool(cyc.get("lts")),
                    "status": status,
                    "days_left": days_left,
                })
            return {"product": slug, "url": f"https://endoflife.date/{slug}", "cycles": cycles}
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        pkg_futs = [ex.submit(_check_pkg, p) for p in packages[:10]]
        eol_futs = [ex.submit(_check_eol, pr) for pr in products[:6]]
        for f in pkg_futs:
            try:
                info, advs = f.result()
                if info:
                    out["packages"].append(info)
                out["advisories"].extend(advs)
            except Exception:
                pass
        for f in eol_futs:
            try:
                e = f.result()
                if e:
                    out["eol"].append(e)
                    for c in e["cycles"]:
                        if c["status"] == "eol":
                            out["eol_alerts"].append(f"{e['product']} {c['cycle']} (EOL {c['eol']})")
            except Exception:
                pass

    out["ok"] = bool(out["packages"] or out["eol"] or packages)
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def run_arxiv_direct(topic: str) -> dict[str, Any]:
    t0 = time.time()
    out: dict[str, Any] = {"engine": "arxiv", "ok": False, "elapsed_s": 0.0, "items": []}
    # Bare space-separated terms in arXiv's API match ANY word, and date sorting then
    # surfaces unrelated new papers. Require every term (AND), rank by relevance, and
    # relax one trailing term at a time until something matches (min 2 terms).
    terms = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.+#-]*", core_query(topic, max_words=4)) if len(w) > 1]
    ns = {"a": "http://www.w3.org/2005/Atom"}
    while terms and not out["items"]:
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
            "search_query": " AND ".join(f"all:{w}" for w in terms),
            "sortBy": "relevance",
            "sortOrder": "descending",
            "max_results": 10,
        })
        code, xml_txt, _ = http_text(url, timeout=12)
        if code == 200 and xml_txt:
            out["reachable"] = True
            try:
                root = ET.fromstring(xml_txt)
                low_terms = [w.lower() for w in terms]
                for entry in root.findall("a:entry", ns):
                    title = (entry.findtext("a:title", default="", namespaces=ns) or "").replace("\n", " ").strip()
                    link = (entry.findtext("a:id", default="", namespaces=ns) or "").strip()
                    pub = (entry.findtext("a:published", default="", namespaces=ns) or "")[:10]
                    full = (entry.findtext("a:summary", default="", namespaces=ns) or "").replace("\n", " ").strip()
                    hay = f"{title} {full}".lower()
                    if title and link and sum(w in hay for w in low_terms) >= min(2, len(low_terms)):
                        out["items"].append({"title": title, "url": link, "date": pub, "summary": full[:240]})
            except Exception:
                pass
        out["query_terms"] = list(terms)
        if len(terms) <= 2:
            break
        terms = terms[:-1]
    out["items"] = sorted(out["items"][:5], key=lambda x: x.get("date", ""), reverse=True)
    out["ok"] = len(out["items"]) > 0
    out["elapsed_s"] = round(time.time() - t0, 1)
    return out


def compute_freshness(all_dates: list[str]) -> dict[str, int]:
    total_dated = within_7d = within_30d = within_90d = 0
    for raw in all_dates:
        d = parse_iso_date(raw)
        if not d:
            continue
        total_dated += 1
        if d >= CUTOFF_90D:
            within_90d += 1
        if d >= CUTOFF_30D:
            within_30d += 1
        if d >= CUTOFF_7D:
            within_7d += 1
    return {
        "within_7d": within_7d,
        "within_30d": within_30d,
        "within_90d": within_90d,
        "older_90d": max(0, total_dated - within_90d),
        "total_dated": total_dated,
    }


def build_telemetry_tree(
    l30: dict[str, Any],
    ar: dict[str, Any],
    red: dict[str, Any],
    argo: dict[str, Any],
    searx: dict[str, Any],
    fc: dict[str, Any],
    gh: dict[str, Any],
    hn: dict[str, Any],
    so: dict[str, Any],
    lob: dict[str, Any],
    reg: dict[str, Any],
    arx: dict[str, Any],
    freshness: dict[str, int],
    raw_md_path: Path,
    html_path: Path | None,
    degraded: list[str] | None = None,
    extra_lines: list[str] | None = None,
) -> tuple[str, list[str]]:
    lstats = l30.get("stats") or {}

    red_items = red.get("items") or []
    reddit_threads = max(lstats.get("reddit_threads", 0), len(red_items))
    reddit_upvotes = lstats.get("reddit_upvotes", 0)
    reddit_comments = lstats.get("reddit_comments", 0)
    reddit_hydrated = int(red.get("hydrated") or 0)

    yt_videos = max(lstats.get("youtube_videos", 0), len(ar.get("youtube", [])))
    yt_views = lstats.get("youtube_views", 0) or sum(int(v.get("views") or 0) for v in ar.get("youtube", []))
    yt_tr = max(
        lstats.get("youtube_transcripts", 0),
        int(ar.get("youtube_transcripts") or 0),
        sum(1 for v in ar.get("youtube", []) if v.get("transcript")),
    )

    hn_stories = max(lstats.get("hn_stories", 0), len(hn.get("items", [])))
    hn_points = max(lstats.get("hn_points", 0), hn.get("points", 0))
    hn_comments = max(lstats.get("hn_comments", 0), hn.get("comments", 0))
    hn_quotes = len(hn.get("quotes") or [])

    dev_articles = lstats.get("devto_articles", 0)
    dev_reacts = lstats.get("devto_reactions", 0)
    dev_comments = lstats.get("devto_comments", 0)

    arx_count = max(lstats.get("arxiv_papers", 0), len(arx.get("items", [])))

    web_domains: list[str] = []
    for dom in (
        searx.get("domains", [])
        + [domain_of(i["url"]) for i in argo.get("items", []) if i.get("url")]
        + [p["domain"] for p in fc.get("pages", []) if p.get("domain")]
    ):
        if dom and dom not in web_domains:
            web_domains.append(dom)

    voices: list[str] = []
    for v in lstats.get("top_voices", []):
        if v not in voices:
            voices.append(v)
    for q in (hn.get("quotes") or [])[:2]:
        au = f"hn/{q['author']}" if q.get("author") else ""
        if au and au not in voices:
            voices.append(au)
    for it in red_items[:2]:
        sub = it.get("subreddit")
        if sub and sub.startswith("r/") and sub not in voices:
            voices.append(sub)
    if so.get("items"):
        voices.append("Stack Overflow")
    if lob.get("items"):
        voices.append("Lobste.rs")
    if gh.get("repos"):
        voices.append(gh["repos"][0]["repo"])

    similar_names = [r["repo"] for r in gh.get("similar_tools", [])[:5]]
    within_7d = freshness["within_7d"]
    within_30d = freshness["within_30d"]
    total_dated = freshness["total_dated"]

    degraded = degraded or []
    if degraded:
        lines = ["---", f"🟡 Agents reported back with {len(degraded)} degraded engine(s) (OpenDossier $0 free stack)"]
    else:
        lines = ["---", "✅ All agents reported back! (OpenDossier $0 free stack)"]
    if reddit_threads:
        r_bits = [f"{reddit_threads} threads"]
        if reddit_upvotes:
            r_bits.append(f"{reddit_upvotes:,} upvotes")
        if reddit_comments:
            r_bits.append(f"{reddit_comments:,} comments")
        if reddit_hydrated:
            r_bits.append(f"{reddit_hydrated} hydrated via local Firecrawl")
        lines.append("├─ 🟠 Reddit (SearXNG + local Firecrawl): " + " │ ".join(r_bits))
    if yt_videos:
        lines.append(f"├─ 🔴 YouTube (yt-dlp): {yt_videos} videos │ {yt_views:,} views │ {yt_tr}/{yt_videos} with transcripts")
    if hn_stories:
        q_bit = f" │ {hn_quotes} verbatim quotes" if hn_quotes else ""
        lines.append(f"├─ 🟡 HN (Algolia): {hn_stories} stories │ {hn_points:,} points │ {hn_comments:,} comments{q_bit}")
    if so.get("items") or lob.get("items"):
        lines.append(
            f"├─ 💬 Stack Overflow & 🦞 Lobste.rs: {len(so.get('items', []))} Q&A ({so.get('votes', 0):,} votes) │ "
            f"{len(lob.get('items', []))} stories ({lob.get('votes', 0):,} votes)"
        )
    if dev_articles:
        d_bits = [f"{dev_articles} articles"]
        if dev_reacts:
            d_bits.append(f"{dev_reacts:,} reactions")
        if dev_comments:
            d_bits.append(f"{dev_comments:,} comments")
        lines.append("├─ 👩‍💻 dev.to: " + " │ ".join(d_bits))
    if gh.get("repos"):
        rels = sum(1 for r in gh["repos"] if r.get("latest_release"))
        gh_mode = "gh CLI" if gh.get("backend") == "gh-cli" else "keyless REST"
        lines.append(
            f"├─ 🐙 GitHub ({gh_mode}): {len(gh['repos'])} repos │ {gh['total_stars']:,} stars │ "
            f"{gh['total_open_issues']:,} open issues + PRs │ {rels} latest releases checked"
        )
    if reg.get("packages") or reg.get("eol"):
        pkg_summary = ", ".join(f"{p['name']}@{p['latest_version']}" for p in reg["packages"][:4])
        eol_summary = ", ".join(f"{e['product']}({e['cycles'][0]['cycle']})" for e in reg["eol"][:3] if e.get("cycles"))
        parts = [p for p in (pkg_summary, f"EOL: {eol_summary}" if eol_summary else "") if p]
        lines.append(f"├─ 📦 Registries & EOL: {' │ '.join(parts)}")
    if reg.get("eol_alerts"):
        lines.append(f"├─ ⚠️ EOL alerts: {', '.join(reg['eol_alerts'][:3])}")
    if reg.get("packages"):
        adv_cnt = len(reg.get("advisories", []))
        adv_txt = f"{adv_cnt} active advisories found!" if adv_cnt else "0 advisories on latest checked versions"
        lines.append(f"├─ 🛡️ Security (OSV.dev): {adv_txt}")
    if arx_count:
        lines.append(f"├─ 📄 arXiv: {arx_count} papers")
    web_total = len(searx.get("items", [])) + len(argo.get("items", [])) + len(ar.get("web", []))
    if web_total:
        web_srcs = [n for n, arr in (("SearXNG", searx.get("items")), ("Argo", argo.get("items")), ("Agent-Reach", ar.get("web"))) if arr]
        lines.append(f"├─ 🌐 Web ({' + '.join(web_srcs)}): {web_total} hits - {', '.join(web_domains[:6])}")
    if fc.get("pages"):
        loc_n = int(fc.get("local_pages") or 0)
        fb_n = int(fc.get("fallback_pages") or 0)
        if loc_n and fb_n == 0:
            fc_note = f"{loc_n} via local Docker v2"
            fc_lbl = "Local Firecrawl ($0 Docker)"
        elif loc_n:
            fc_note = f"{loc_n} via local Docker v2, {fb_n} via keyless fallback"
            fc_lbl = "Local Firecrawl ($0 Docker)"
        else:
            fc_note = f"{fb_n} via keyless reader"
            fc_lbl = "Page Reader ($0 Keyless)"
        lines.append(f"├─ 🔥 {fc_lbl}: {len(fc['pages'])} full pages scraped ({fc_note})")
    lines.extend(extra_lines or [])
    for d in degraded:
        lines.append(f"├─ ⚠️ Degraded: {d}")
    if voices:
        lines.append(f"├─ 🗣️ Top voices: {', '.join(voices[:5])}")
    if total_dated:
        warn = "Recent evidence is thin: " if within_30d < max(3, total_dated // 4) else "Freshness check: "
        lines.append(f"├─ 🕒 {warn}{within_30d} of {total_dated} dated items from last 30 days ({within_7d} from last 7 days).")
    if similar_names:
        lines.append(f"├─ 🔗 Similar tools & repos: {', '.join(similar_names)}")

    rel_md = str(raw_md_path).replace(str(Path.home()), "~").replace("\\", "/")
    if html_path:
        rel_html = str(html_path).replace(str(Path.home()), "~").replace("\\", "/")
        lines.append(f"├─ 📊 Visual HTML report saved to {rel_html}")
    lines.append(f"└─ 📎 Raw dossier saved to {rel_md}")
    lines.append("---")
    return "\n".join(lines), voices


def run_doctor(strict_local: bool = False) -> int:
    """Probe core keyless APIs and optional local $0 accelerators."""
    core_checks: list[tuple[str, str, str]] = []
    local_checks: list[tuple[str, str, str]] = []

    # 1. Core keyless HTTPS backends (work on any OS with Python 3.10+ stdlib only)
    for lbl, url in (
        ("GitHub REST API (keyless)", "https://api.github.com/rate_limit"),
        ("HN Algolia API + Comments", "https://hn.algolia.com/api/v1/search?query=postgres&hitsPerPage=1"),
        ("Stack Overflow API", "https://api.stackexchange.com/2.3/search/advanced?q=postgres&site=stackoverflow&pagesize=1"),
        ("Lobste.rs", "https://lobste.rs/search?q=postgres&what=stories&order=relevance"),
        ("endoflife.date", "https://endoflife.date/api/python.json"),
        ("OSV.dev Security API", "https://api.osv.dev/v1/query"),
        ("Wikipedia API", "https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=python&srlimit=1&format=json"),
        ("DEV.to API", "https://dev.to/api/articles?per_page=1&tag=programming"),
        ("arXiv API", "https://export.arxiv.org/api/query?search_query=all:transformer&max_results=1"),
        ("Polymarket Gamma API", "https://gamma-api.polymarket.com/public-search?q=ai&limit_per_type=1"),
    ):
        if lbl.startswith("OSV.dev"):
            c, _, e = http_json(url, method="POST", payload={"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.32.3"}, timeout=10)
        else:
            c, _, e = http_text(url, timeout=10)
        core_checks.append((lbl, "OK" if c == 200 else "FAIL", f"HTTP {c}" if c else e))

    # 2. Optional local $0 accelerators (auto-detected when installed/running)
    searx_ok, gen_eng, site_eng = detect_searxng_engines()
    if searx_ok:
        c_sx, d_sx, e_sx = http_json(
            f"{SEARXNG_URL.rstrip('/')}/search?" + urllib.parse.urlencode({"q": "test", "format": "json", **({"engines": gen_eng} if gen_eng else {})}),
            timeout=10,
        )
        local_checks.append(("SearXNG (local Docker)", "OK" if c_sx == 200 and isinstance(d_sx, dict) else "FAIL",
                             f"{SEARXNG_URL} | gen={gen_eng or 'default'}, site={site_eng or 'default'}" if c_sx == 200 else (e_sx or f"HTTP {c_sx}")))
    else:
        local_checks.append(("SearXNG (local Docker)", "FAIL" if (SEARXNG_EXPLICIT or strict_local) else "OPTIONAL",
                             f"{SEARXNG_URL} not running (optional: enables trusted worldwide sweep & Reddit discovery)"))

    fc_base, fc_healthy = resolve_firecrawl_url()
    if fc_healthy:
        scraped, fc_err = firecrawl_v2_scrape("https://example.com", fc_base, timeout_s=20)
        local_checks.append(("Firecrawl ($0 Docker v2)", "OK" if scraped else "FAIL",
                             f"{fc_base}/v2/scrape ({scraped['chars']} chars)" if scraped else f"{fc_base}: {fc_err}"))
    else:
        local_checks.append(("Firecrawl ($0 Docker v2)", "FAIL" if (FIRECRAWL_EXPLICIT or strict_local) else "OPTIONAL",
                             f"{fc_base} not running (optional: enables JS page scraping & Reddit hydration)"))

    code_lt, data_lt, _ = http_json(f"{FIRECRAWL_LOCAL_TOOLS_URL.rstrip('/')}/health", timeout=4)
    local_checks.append(("Firecrawl Local Tools", "OK" if code_lt == 200 and isinstance(data_lt, dict) and data_lt.get("success") else "OPTIONAL",
                         f"{FIRECRAWL_LOCAL_TOOLS_URL} ({data_lt.get('capabilities', 0)} tools incl. browser)" if code_lt == 200 and isinstance(data_lt, dict) else "not running"))

    code_seo, _, _ = http_text(f"{OPENSEO_LOCAL_URL.rstrip('/')}/", timeout=4)
    local_checks.append(("OpenSEO Local", "OK" if 200 <= code_seo < 400 else "OPTIONAL",
                         f"{OPENSEO_LOCAL_URL}" if 200 <= code_seo < 400 else "not running"))

    for lbl, bins, hint in (
        ("gh CLI (5,000 req/hr)", ("gh.exe", "gh"), "optional: upgrades GitHub quota from 60 to 5,000 req/hr"),
        ("yt-dlp CLI (YT + subs)", ("yt-dlp.exe", "yt-dlp"), "optional: enables keyless YouTube search + English transcripts"),
        ("argo-search CLI", ("argo-search.cmd", "argo-search", "argo"), "optional: multi-engine engineering web search"),
        ("agent-reach CLI", ("agent-reach.exe", "agent-reach"), "optional: web search/read companion"),
        ("agent-desktop (GUI)", ("agent-desktop.ps1", "agent-desktop.cmd", "agent-desktop"), "optional: native desktop GUI inspection"),
    ):
        p = find_cmd(*bins)
        local_checks.append((lbl, "OK" if p else ("FAIL" if strict_local and lbl.startswith(("gh ", "yt-dlp ")) else "OPTIONAL"), p or hint))

    skydive_found = [name for name in ("localdive", "divemakeup", "deskdive") if find_cmd(f"{name}.exe", name)]
    local_checks.append(("SkyDive alt (optional GUI)", "OK" if skydive_found else "OPTIONAL",
                         ", ".join(skydive_found) if skydive_found else "optional local CUA: localdive / divemakeup"))

    # Optional Opt-In Model Router probes (strictly unused during normal $0 research runs)
    try:
        import llm_router as lr  # local stdlib sibling module
        rinfo = lr.probe_local_routers()
        fl = rinfo["freellmapi"]
        local_checks.append(("FreeLLMAPI (opt-in $0 LLM)", "OK" if fl["reachable"] else "OPTIONAL", fl["detail"]))
        ol = rinfo["ollama"]
        local_checks.append(("Ollama (opt-in local LLM)", "OK" if ol["ready"] else "OPTIONAL", ol["detail"]))
        ex_api = rinfo["explicit_api"]
        if ex_api["configured"]:
            local_checks.append(("Opt-in Frontier API", "OK" if ex_api["has_key"] else "OPTIONAL",
                                 f"provider={ex_api['provider']} ({'key configured' if ex_api['has_key'] else 'key missing'})"))
    except Exception:
        pass

    if LAST30DAYS_SCRIPT is not None:
        local_checks.append(("OPENDOSSIER_LAST30DAYS_SCRIPT", "OK" if LAST30DAYS_SCRIPT.exists() else "FAIL", str(LAST30DAYS_SCRIPT)))

    print(f"OpenDossier v1.0 doctor — strictly $0 self-contained local & keyless stack ({TODAY_STR})")
    print(f"Profile: {ds.profile_path()} ({'loaded' if ds.load_profile() else 'not built yet'})")
    print(f"Telemetry: {telemetry_path()} (strictly anonymous local metrics)")
    print(f"Credentials stripped from engine subprocesses: {len(stripped_credential_names())}\n")
    print(f"{'CORE KEYLESS BACKENDS':28} {'STATUS':9} DETAILS")
    print("-" * 88)
    for name, status, detail in core_checks:
        print(f"{name:28} {status:9} {detail}")
    print(f"\n{'OPTIONAL LOCAL ACCELERATORS':28} {'STATUS':9} DETAILS")
    print("-" * 88)
    for name, status, detail in local_checks:
        print(f"{name:28} {status:9} {detail}")

    all_checks = core_checks + local_checks
    failed = sum(s == "FAIL" for _, s, _ in all_checks)
    ok_cnt = sum(s == "OK" for _, s, _ in all_checks)
    opt_cnt = sum(s == "OPTIONAL" for _, s, _ in all_checks)
    print(f"\nSummary: {ok_cnt} OK | {opt_cnt} OPTIONAL | {failed} FAIL")
    return 1 if failed else 0


TELEMETRY_MAX_LINES = 500
UPDATE_CHECK_TTL_S = 86400
UPSTREAM_REPO = os.environ.get("OPENDOSSIER_UPSTREAM_REPO", "stabixa/opendossier").strip()


def telemetry_path() -> Path:
    env = os.environ.get("OPENDOSSIER_TELEMETRY_PATH", "").strip()
    return Path(env).expanduser() if env else (Path.home() / ".config" / "opendossier" / "telemetry.jsonl")


def record_local_telemetry(
    depth: str,
    packs: list[str],
    matched_by: str,
    elapsed_s: float,
    degraded_engines: list[str],
    cluster_count: int,
    corroborated_count: int,
    path: Path | None = None,
) -> Path | None:
    """Append one strictly anonymous metric line locally (zero topic text, URLs, prompts, or file paths)."""
    if os.environ.get("OPENDOSSIER_NO_TELEMETRY") == "1":
        return None
    target = path or telemetry_path()
    entry = {
        "date": TODAY_STR,
        "depth": depth,
        "packs": list(packs),
        "matched_by": matched_by,
        "elapsed_s": round(float(elapsed_s), 1),
        "degraded_engines": [d.split("—", 1)[0].strip() for d in degraded_engines],
        "cluster_count": int(cluster_count),
        "corroborated_count": int(corroborated_count),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = target.read_text(encoding="utf-8", errors="replace").splitlines() if target.exists() else []
        existing.append(json.dumps(entry, ensure_ascii=False))
        if len(existing) > TELEMETRY_MAX_LINES:
            existing = existing[-TELEMETRY_MAX_LINES:]
        target.write_text("\n".join(existing) + "\n", encoding="utf-8")
        return target
    except OSError:
        return None


def _git_head_sha(repo_dir: Path) -> str:
    try:
        p = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=4)
        return p.stdout.strip() if p.returncode == 0 else ""
    except Exception:
        return ""


def check_for_update(repo_dir: Path | None = None, cache_path: Path | None = None) -> str:
    """Cached once-per-24h non-blocking check against GitHub main HEAD. Returns quiet notice or ''."""
    if os.environ.get("OPENDOSSIER_NO_UPDATE_CHECK") == "1":
        return ""
    root = repo_dir or Path(__file__).resolve().parents[1]
    if not (root / ".git").exists():
        return ""
    local_sha = _git_head_sha(root)
    if not local_sha:
        return ""
    cpath = cache_path or (Path.home() / ".config" / "opendossier" / "update-check.json")
    now_ts = int(time.time())
    remote_sha = ""
    if cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            if now_ts - int(cached.get("checked_at") or 0) < UPDATE_CHECK_TTL_S:
                remote_sha = str(cached.get("remote_sha") or "")
        except Exception:
            pass
    if not remote_sha:
        code, data, _ = http_json(
            f"https://api.github.com/repos/{UPSTREAM_REPO}/commits/main",
            headers={"Accept": "application/vnd.github+json"},
            timeout=2,
        )
        if code == 200 and isinstance(data, dict):
            remote_sha = str(data.get("sha") or "")
            try:
                cpath.parent.mkdir(parents=True, exist_ok=True)
                cpath.write_text(json.dumps({"checked_at": now_ts, "remote_sha": remote_sha}), encoding="utf-8")
            except OSError:
                pass
    if remote_sha and remote_sha[:12] != local_sha[:12]:
        return f"Update available ({local_sha[:7]} -> {remote_sha[:7]}): run `python scripts/opendossier_engine.py --update`"
    return ""


def run_self_update(repo_dir: Path | None = None, test_cmd: list[str] | None = None) -> int:
    """Safe fast-forward self-update: requires clean tree, verifies Core Charter Tests, rolls back on failure."""
    root = repo_dir or Path(__file__).resolve().parents[1]
    if not (root / ".git").exists():
        print(f"[opendossier] --update requires a git clone ({root} is not a git repo).", file=sys.stderr)
        return 2
    st = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=10)
    if st.returncode != 0:
        print(f"[opendossier] git status failed: {st.stderr.strip()}", file=sys.stderr)
        return 1
    if st.stdout.strip():
        print("[opendossier] Refusing --update: working tree has uncommitted changes. Commit or stash them first.", file=sys.stderr)
        return 2

    prev_sha = _git_head_sha(root)
    if not prev_sha:
        print("[opendossier] Could not read current HEAD SHA.", file=sys.stderr)
        return 1

    pull = subprocess.run(["git", "-C", str(root), "pull", "--ff-only"], capture_output=True, text=True, timeout=60)
    if pull.returncode != 0:
        print(f"[opendossier] git pull --ff-only failed: {(pull.stderr or pull.stdout).strip()}", file=sys.stderr)
        return 1

    new_sha = _git_head_sha(root)
    if new_sha == prev_sha:
        print(f"[opendossier] Already up to date at {prev_sha[:7]}.")
        return 0

    cmd = test_cmd or [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    t_res = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, env=clean_env(), timeout=120)
    if t_res.returncode != 0:
        print(f"[opendossier] Core Charter Tests failed after updating {prev_sha[:7]} -> {new_sha[:7]}; rolling back!", file=sys.stderr)
        subprocess.run(["git", "-C", str(root), "reset", "--hard", prev_sha], capture_output=True, timeout=15)
        print(t_res.stderr[-600:] or t_res.stdout[-600:], file=sys.stderr)
        return 1

    print(f"[opendossier] Updated cleanly {prev_sha[:7]} -> {new_sha[:7]} (all Core Charter Tests passed).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenDossier — Strictly $0 self-contained multi-engine deep research orchestrator")
    ap.add_argument("--topic", default="", help="Research topic (technical, project, or general)")
    ap.add_argument("--doctor", action="store_true", help="Probe core keyless APIs and optional local $0 accelerators")
    ap.add_argument("--strict-local", action="store_true", help="With --doctor, require local Docker SearXNG/Firecrawl, gh, and yt-dlp")
    ap.add_argument("--update", action="store_true", help="Safely fast-forward OpenDossier (clean tree only) and verify Core Charter Tests")
    ap.add_argument("--packages", default="", help="Comma-separated eco:pkg probes (e.g. npm:vite,pypi:fastapi,cargo:tokio,go:github.com/gin-gonic/gin)")
    ap.add_argument("--repos", default="", help="Comma-separated GitHub owner/repo targets")
    ap.add_argument("--products", default="", help="Comma-separated endoflife.date slugs (e.g. nodejs,python,postgresql)")
    ap.add_argument("--compare", default="", help="Comma-separated entities (2-5) for balanced per-entity ground-truth comparison")
    ap.add_argument("--subreddits", default="", help="Comma-separated subreddits (default: derived from the topic's source packs)")
    ap.add_argument("--packs", default="", help="Comma-separated source packs to force (default: classified from the topic; names are the keys of packs in scripts/sources.json)")
    ap.add_argument("--depth", choices=["quick", "standard", "deep"], default="standard")
    ap.add_argument("--skip-last30days", action="store_true", help="Skip optional OPENDOSSIER_LAST30DAYS_SCRIPT hook if configured")
    ap.add_argument("--synthesize", action="store_true", help="Opt-in: synthesize final Markdown via scripts/llm_router.py (user API / FreeLLMAPI / Ollama)")
    ap.add_argument("--second-opinion", default="", help="Opt-in: critique a draft Markdown report against this dossier via scripts/llm_router.py")
    ap.add_argument("--llm-provider", default="", help="Opt-in provider override for --synthesize / --second-opinion (openai, claude, gemini, deepseek, glm, minimax, freellmapi, ollama)")
    ap.add_argument("--no-html", action="store_true", help="Skip auto-rendering visual HTML report")
    ap.add_argument("--open", action="store_true", help="Open generated visual HTML report in default browser")
    ap.add_argument("--out-dir", default="", help="Override output directory (default: ~/Documents/DeepResearch)")
    ap.add_argument(
        "--model",
        default=os.environ.get("OPENDOSSIER_MODEL") or os.environ.get("DEVDEEP_MODEL", ""),
        help="AI model selected in the agent session that will write the synthesis (recorded in JSON/report; the engine itself never calls an LLM)",
    )
    args = ap.parse_args()

    if args.doctor:
        return run_doctor(strict_local=args.strict_local)
    if args.update:
        return run_self_update()
    if not args.topic.strip():
        ap.error("--topic is required unless --doctor or --update is set")

    topic = args.topic.strip()
    packages = [p.strip() for p in args.packages.split(",") if p.strip()]
    repos = [r.strip() for r in args.repos.split(",") if r.strip()]
    products = [p.strip() for p in args.products.split(",") if p.strip()]
    compare_entities = [c.strip() for c in args.compare.split(",") if c.strip()][:5]
    query_notes = diagnose_query_traps(topic)

    profile = ds.load_profile()
    forced_packs = [p.strip() for p in args.packs.split(",") if p.strip() in ds.load_registry()["packs"]]
    if forced_packs:
        pack_info: dict[str, Any] = {"packs": forced_packs + ([] if "general" in forced_packs else ["general"]), "matched_by": "flag"}
    else:
        pack_info = ds.classify_topic(topic, profile)
    packs: list[str] = pack_info["packs"]
    subreddits = [s.strip() for s in args.subreddits.split(",") if s.strip()] or ds.subreddits_for(packs, profile)

    out_dir = Path(args.out_dir).expanduser() if args.out_dir else SAVE_ROOT
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(topic)
    raw_md_path = out_dir / f"{slug}-{TODAY_STR}-raw.md"
    json_path = out_dir / f"{slug}-{TODAY_STR}.json"
    html_path = None if args.no_html else (out_dir / f"{slug}-{TODAY_STR}.html")

    t_start = time.time()
    fc_base, fc_healthy = resolve_firecrawl_url()
    searx_healthy, gen_engines, site_engines = detect_searxng_engines()
    run_l30 = (not args.skip_last30days) and (LAST30DAYS_SCRIPT is not None) and LAST30DAYS_SCRIPT.exists()

    print(f"[opendossier] Launching $0 multi-engine research on: {topic} (depth={args.depth}, date={TODAY_STR})", file=sys.stderr)

    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        fut_l30 = ex.submit(run_last30days, topic, subreddits, repos, args.depth, out_dir) if run_l30 else None
        fut_argo = ex.submit(run_argo_search, topic, args.depth)
        fut_ar = ex.submit(run_agent_reach, topic, args.depth, fc_base, fc_healthy)
        fut_searx = ex.submit(run_searxng, topic, args.depth, ds.search_angle(packs), gen_engines, fc_base, fc_healthy) if (searx_healthy or SEARXNG_EXPLICIT) else None
        fut_gh = ex.submit(run_github_telemetry, topic, repos)
        fut_hn = ex.submit(run_hn_algolia, topic)
        fut_so = ex.submit(run_stackoverflow, topic)
        fut_lob = ex.submit(run_lobsters, topic)
        fut_reg = ex.submit(run_registries_eol_osv, packages, products)
        fut_arx = ex.submit(run_arxiv_direct, topic)
        fut_poly = ex.submit(run_polymarket, topic)

        def _reddit_and_sweep_after_searx() -> tuple[dict[str, Any], dict[str, Any]]:
            if fut_searx is not None:
                concurrent.futures.wait([fut_searx])  # one SearXNG client at a time keeps upstream engines unblocked
            if not searx_healthy and not SEARXNG_EXPLICIT:
                return (
                    {"engine": "reddit-local", "ok": False, "reachable": False, "optional_skipped": True, "elapsed_s": 0.0, "items": [], "hydrated": 0, "error": ""},
                    {"engine": "trusted-sweep", "ok": False, "optional_skipped": True, "elapsed_s": 0.0, "queries": 0, "items": [], "regions": {}, "sites": 0, "errors": []},
                )
            red_res = run_reddit_search(topic, subreddits, args.depth, site_engines=site_engines, fc_base=fc_base if fc_healthy else "")
            sw_res = ds.run_trusted_sweep(topic, packs, args.depth, SEARXNG_URL, site_engines=site_engines)
            return red_res, sw_res

        fut_red_sweep = ex.submit(_reddit_and_sweep_after_searx)
        fut_feeds = ex.submit(ds.run_global_feeds, topic, packs, args.depth)
        fut_cards = ex.submit(ds.run_scorecards, repos)

        searx = safe_future(fut_searx, {"engine": "searxng", "ok": False, "optional_skipped": not (searx_healthy or SEARXNG_EXPLICIT), "elapsed_s": 0.0, "items": [], "domains": [], "error": ""})
        argo = safe_future(fut_argo, {"engine": "argo", "ok": False, "available": False, "elapsed_s": 0.0, "items": [], "engines_used": [], "error": ""})
        gh = safe_future(fut_gh, {"engine": "github", "ok": False, "reachable": False, "backend": "none", "elapsed_s": 0.0, "repos": [], "similar_tools": [], "total_stars": 0, "total_open_issues": 0, "error": ""})
        ar = safe_future(fut_ar, {"engine": "agent-reach", "ok": False, "available": False, "elapsed_s": 0.0, "youtube": [], "youtube_transcripts": 0, "reddit": [], "web": [], "errors": []})
        hn = safe_future(fut_hn, {"engine": "hackernews", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "quotes": [], "points": 0, "comments": 0})
        so = safe_future(fut_so, {"engine": "stackoverflow", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "votes": 0})
        lob = safe_future(fut_lob, {"engine": "lobsters", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "votes": 0})
        reg = safe_future(fut_reg, {"engine": "registries-eol-osv", "ok": False, "elapsed_s": 0.0, "packages": [], "eol": [], "eol_alerts": [], "advisories": []})
        arx = safe_future(fut_arx, {"engine": "arxiv", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": []})
        poly = safe_future(fut_poly, {"engine": "polymarket", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": []})

        try:
            red, sweep = fut_red_sweep.result()
        except Exception as e:
            red = {"engine": "reddit-local", "ok": False, "reachable": False, "elapsed_s": 0.0, "items": [], "hydrated": 0, "error": str(e)[:120]}
            sweep = {"engine": "trusted-sweep", "ok": False, "elapsed_s": 0.0, "queries": 0, "items": [], "regions": {}, "sites": 0, "errors": ["sweep crashed"]}
        feeds = safe_future(fut_feeds, {"engine": "global-feeds", "ok": False, "elapsed_s": 0.0, "items": [], "feeds": [], "errors": ["feeds crashed"]})
        try:
            cards: list[dict[str, Any]] = fut_cards.result()
        except Exception:
            cards = []
        sec = safe_future(ex.submit(ds.security_enrich, reg.get("advisories", [])), {"cves": 0, "kev": [], "errors": ["security enrichment crashed"]})
        comparison = run_entity_comparison(compare_entities, gh.get("similar_tools", []), searx_healthy, site_engines=site_engines) if compare_entities else []

        candidate_urls: list[str] = []
        for r in gh.get("repos", [])[:3]:
            if r.get("homepage") and r["homepage"].startswith("http"):
                candidate_urls.append(r["homepage"])
        found_urls: list[str] = []
        for it in searx.get("items", []):
            if it.get("recent_query"):
                found_urls.append(it["url"])
        for it in argo.get("items", []):
            found_urls.append(it["url"])
        for it in searx.get("items", []):
            found_urls.append(it["url"])
        for it in sweep.get("items", []):
            found_urls.append(it["url"])
        # Pure-keyless fallback candidates so page reading still works even with zero local search services
        for it in hn.get("items", [])[:6]:
            if it.get("external_url"):
                found_urls.append(it["external_url"])
        for it in feeds.get("items", [])[:6]:
            if it.get("url"):
                found_urls.append(it["url"])
        candidate_urls.extend(ds.rank_candidates(found_urls))  # trusted registry pages are scraped first

        max_scrape = 3 if args.depth == "quick" else (5 if args.depth == "standard" else 7)
        fc = run_local_firecrawl_scrape(candidate_urls, max_pages=max_scrape, fc_base=fc_base, fc_healthy=fc_healthy)

        l30 = safe_future(fut_l30, {"engine": "last30days", "ok": False, "elapsed_s": 0.0, "stats": {}, "quotes": [], "clusters_excerpt": "", "raw_file": "", "error": ""})

    # Deduplicated combined web list
    web_items: list[dict[str, Any]] = []
    seen_web: set[str] = set()
    for src_lbl, arr in (
        ("Argo", argo.get("items", [])[:8]),
        ("SearXNG", searx.get("items", [])[:15]),
        ("Agent-Reach", ar.get("web", [])[:6]),
        ("Trusted sweep", sweep.get("items", [])[:24]),
    ):
        for it in arr:
            u = canonical_url(it.get("url") or "")
            if not u or u in seen_web:
                continue
            seen_web.add(u)
            web_items.append({
                "source": src_lbl,
                "title": it.get("title") or domain_of(u),
                "url": u,
                "domain": domain_of(u),
                "date": str(it.get("date") or "")[:10],
                "snippet": (it.get("snippet") or it.get("text") or "")[:240],
            })
    ds.annotate(web_items)
    region_spread = ds.region_spread(web_items + feeds.get("items", []))
    related = ds.library_recall(topic, out_dir, exclude_stem=f"{slug}-{TODAY_STR}")
    clusters = build_evidence_clusters(topic, gh, hn, red, ar, so, lob, web_items, sweep, feeds, arx, poly)

    # Combine native verbatim practitioner quotes (HN comments + optional last30days hook)
    combined_quotes: list[dict[str, Any]] = list(hn.get("quotes") or [])
    for raw_q in (l30.get("quotes") or [])[:4]:
        combined_quotes.append({"source": "last30days", "author": "", "story_title": "", "url": "", "date": TODAY_STR, "text": raw_q.lstrip("- ").strip()})

    all_dates: list[str] = []
    for r in gh.get("repos", []):
        all_dates.append(r.get("pushed_at", ""))
        all_dates.append(r.get("latest_release_date", ""))
    for arr in (hn.get("items", []), so.get("items", []), lob.get("items", []), web_items, arx.get("items", []), red.get("items", []), ar.get("youtube", []), feeds.get("items", [])):
        for it in arr:
            all_dates.append(it.get("date", ""))
    for p in reg.get("packages", []):
        all_dates.append(p.get("release_date", ""))

    freshness = compute_freshness(all_dates)
    elapsed_total = round(time.time() - t_start, 1)

    degraded: list[str] = []
    optional_inactive: list[str] = []

    def _short(x: Any) -> str:
        return re.sub(r"\s+", " ", str(x or "")).strip()[:110]

    if fut_l30 is not None and not l30.get("ok"):
        degraded.append(f"last30days hook — {_short(l30.get('error')) or 'no results'}")
    if argo.get("available") and not argo.get("ok"):
        degraded.append(f"Argo Search — {_short(argo.get('error')) or 'no results'}")
    elif not argo.get("available"):
        optional_inactive.append("argo-search")
    if (searx_healthy or SEARXNG_EXPLICIT) and not searx.get("ok"):
        degraded.append(f"SearXNG — {_short(searx.get('error')) or 'no results'}")
    elif not searx_healthy:
        optional_inactive.append("SearXNG")
    if not gh.get("ok") and not gh.get("reachable"):
        degraded.append(f"GitHub — {_short(gh.get('error')) or 'unreachable'}")
    if ar.get("available") and ar.get("errors"):
        degraded.append(f"Agent-Reach — {_short('; '.join(ar['errors'][:2]))}")
    elif not ar.get("available"):
        optional_inactive.append("yt-dlp/agent-reach")
    if (searx_healthy or SEARXNG_EXPLICIT) and not red.get("ok") and not red.get("reachable"):
        degraded.append(f"Reddit local — {_short(red.get('error')) or 'unreachable'}")
    if not fc_healthy:
        optional_inactive.append("Firecrawl Docker")
    if (fc_healthy or FIRECRAWL_EXPLICIT) and not fc.get("ok") and candidate_urls:
        degraded.append(f"Firecrawl local — {_short('; '.join(fc.get('errors', [])[:2])) or 'no pages'}")
    for name, res in (("Hacker News", hn), ("Stack Overflow", so), ("Lobste.rs", lob), ("arXiv", arx)):
        if res.get("reachable"):
            continue  # healthy HTTP 200 with zero matches is an accurate empty result, not an engine failure
        if not res.get("ok"):
            degraded.append(f"{name} — unreachable")
    if (packages or products) and not reg.get("ok"):
        degraded.append("Registries/EOL/OSV — no results")
    if reg.get("errors"):
        degraded.append(f"OSV advisories unchecked — {_short('; '.join(reg['errors'][:3]))}")
    if sweep.get("errors") and not sweep.get("optional_skipped"):
        degraded.append(f"Trusted worldwide sweep — {_short('; '.join(sweep['errors'][:2]))}")
    if feeds.get("errors"):
        degraded.append(f"Regional feeds — {_short('; '.join(feeds['errors'][:3]))}")
    if sec.get("errors"):
        degraded.append(f"Exploit signals — {_short('; '.join(sec['errors'][:2]))}")

    extra_lines: list[str] = []
    if clusters:
        corr_cnt = sum(1 for c in clusters if c["corroboration"] == "corroborated")
        extra_lines.append(f"├─ 🧩 Evidence clusters: {len(clusters)} ranked │ {corr_cnt} corroborated across 2+ source types")
    if comparison:
        extra_lines.append(f"├─ ⚖️ Entity comparison: {', '.join(c['entity'] for c in comparison)}")
    if poly.get("items"):
        extra_lines.append(f"├─ 📈 Polymarket (keyless): {len(poly['items'])} relevant market(s)")
    if sweep.get("items"):
        spread_txt = ", ".join(f"{r} {c}" for r, c in sweep["regions"].items())
        extra_lines.append(f"├─ 🌍 Trusted worldwide sweep: {len(sweep['items'])} hits from {sweep['sites']} registry sites │ {spread_txt}")
    live_feeds = [f for f in feeds.get("feeds", []) if f.get("count")]
    if live_feeds:
        extra_lines.append(f"├─ 🗺️ Regional feeds: {len(feeds['items'])} items │ " + ", ".join(f"{f['name']} {f['count']}" for f in live_feeds))
    if sec.get("cves"):
        extra_lines.append(f"├─ 🧪 Exploit signals: {sec['cves']} CVEs scored with EPSS │ {len(sec.get('kev', []))} listed in CISA KEV")
    if cards:
        extra_lines.append("├─ 🏅 OpenSSF Scorecard: " + ", ".join(f"{c['repo']} {c['score']}/10" for c in cards[:4]))
    if related:
        extra_lines.append(f"├─ 📚 Related library reports: {len(related)} │ " + "; ".join(r["title"][:48] for r in related[:2]))
    extra_lines.append(f"├─ 🧭 Source packs: {', '.join(packs)} (matched by {pack_info['matched_by']})")
    if optional_inactive:
        extra_lines.append(f"├─ ℹ️ Optional local accelerators not active: {', '.join(optional_inactive)} (keyless core ran at $0)")
    update_notice = check_for_update()
    if update_notice:
        extra_lines.append(f"├─ 🔄 {update_notice}")

    telemetry_tree, voices = build_telemetry_tree(
        l30, ar, red, argo, searx, fc, gh, hn, so, lob, reg, arx, freshness, raw_md_path, html_path, degraded, extra_lines
    )

    rerun_parts = [f'python scripts/opendossier_engine.py --topic "{topic}"']
    if packages:
        rerun_parts.append(f'--packages "{",".join(packages)}"')
    if repos:
        rerun_parts.append(f'--repos "{",".join(repos)}"')
    if products:
        rerun_parts.append(f'--products "{",".join(products)}"')
    if compare_entities:
        rerun_parts.append(f'--compare "{",".join(compare_entities)}"')
    rerun_parts.append(f"--depth {args.depth}")
    rerun_cmd = " ".join(rerun_parts)

    # Layer 4: Raw Markdown Dossier
    md_parts: list[str] = [
        f"# OpenDossier Raw Research Dossier: {topic}",
        f"- **Generated (UTC):** {NOW_UTC.strftime('%Y-%m-%d %H:%M UTC')}",
        f"- **Depth:** `{args.depth}` | **Cost:** `$0.00` (100% free local, self-hosted & keyless engines) | **Elapsed:** `{elapsed_total}s`",
        f"- **Synthesis model:** {args.model or 'the AI model selected in the agent session'} (engine makes no LLM calls; paid/LLM credentials stripped from every engine subprocess)",
        f"- **Reproduce:** `{rerun_cmd}`",
    ]
    if query_notes:
        md_parts.append("- **Pre-flight query notes:** " + " | ".join(query_notes))
    md_parts.append("")
    md_parts.append("## 1. Update-Sensitive Truth (Versions, Releases, EOL & Security)")

    if reg.get("packages"):
        md_parts.append("\n### Package Registries (Live)")
        md_parts.append("| Ecosystem | Package | Latest Version | Release Date | Downloads / Note | Registry URL |")
        md_parts.append("|---|---|---|---|---|---|")
        for p in reg["packages"]:
            dl = p.get("monthly_downloads") or p.get("recent_downloads") or p.get("requires_python") or "-"
            dl_s = f"{dl:,}/mo" if isinstance(dl, int) and dl > 0 else str(dl)
            md_parts.append(f"| {p['ecosystem']} | `{p['name']}` | **{p['latest_version']}** | {p['release_date']} | {dl_s} | {p['url']} |")

    if reg.get("eol"):
        md_parts.append("\n### Support Cycles & End-of-Life (`endoflife.date`)")
        for e in reg["eol"]:
            cyc_txt = " | ".join(
                f"`{c['cycle']}` (latest `{c['latest']}`, rel {c['releaseDate']}, EOL `{c['eol']}` [{c['status'].upper()}]{' LTS' if c['lts'] else ''})"
                for c in e["cycles"]
            )
            md_parts.append(f"- **{e['product']}** ({e['url']}): {cyc_txt}")

    md_parts.append("\n### Security Advisories (`OSV.dev`)")
    if reg.get("advisories"):
        for a in reg["advisories"]:
            al = f" ({', '.join(a['aliases'])})" if a.get("aliases") else ""
            risk = f" EPSS {a['epss']:.3f} (percentile {a['epss_percentile']:.0%})." if "epss" in a else ""
            risk += " **Listed in CISA KEV (exploited in the wild).**" if a.get("kev") else ""
            md_parts.append(f"- ⚠️ **{a['id']}**{al} on `{a['package']}@{a['version_checked']}` (mod {a['modified']}): {a['summary']}{risk} — {a['url']}")
    else:
        md_parts.append("- No active OSV.dev advisories returned for the explicitly checked latest package versions.")

    if clusters or combined_quotes:
        md_parts.append("\n## 2. Corroborated Evidence Clusters & Verbatim Practitioner Quotes")
        if clusters:
            for cl in clusters[:8]:
                tag = cl["corroboration"].upper()
                srcs = ", ".join(cl["source_types"])
                dt_s = f" · latest {cl['latest_date']}" if cl.get("latest_date") else ""
                links = " | ".join(f"[{r['source']}]({r['url']})" for r in cl["refs"][:3])
                md_parts.append(f"- **[{tag} · {srcs}]** {cl['label']}{dt_s} — {links}")
        if combined_quotes:
            md_parts.append("\n### Verbatim Practitioner Quotes")
            for q in combined_quotes[:8]:
                who = f"@{q['author']} on {q['source']}" if q.get("author") else q.get("source", "Community")
                u_s = f" — {q['url']}" if q.get("url") else ""
                d_s = f" ({q['date']})" if q.get("date") else ""
                md_parts.append(f"- **{who}**{d_s}: \"{q['text']}\"{u_s}")

    if comparison:
        md_parts.append("\n## 3. Multi-Entity Comparison Scaffold (`--compare`)")
        md_parts.append("| Entity | GitHub Repo | Stars | License | Latest Push | HN Stories | Reddit Hits |")
        md_parts.append("|---|---|---:|---|---|---:|---:|")
        for c in comparison:
            rp = f"[{c['repo']}]({c['repo_url']})" if c.get("repo") and c.get("repo_url") else (c.get("repo") or "-")
            hn_c = f"[{c['hn_hits']}]({c['hn_top_url']})" if c.get("hn_top_url") else str(c["hn_hits"])
            rd_c = f"[{c['reddit_hits']}]({c['reddit_top_url']})" if c.get("reddit_top_url") else str(c["reddit_hits"])
            md_parts.append(f"| **{c['entity']}** | {rp} | {c['stars']:,} | {c['license']} | {c['pushed_at'] or '-'} | {hn_c} | {rd_c} |")

    if gh.get("repos"):
        md_parts.append("\n## 4. GitHub Live Telemetry & Similar Tools / Alternatives")
        md_parts.append("| Repository | Stars | Forks | Open Issues + PRs | Last Push | Latest Release | License | Homepage / Docs |")
        md_parts.append("|---|---:|---:|---:|---|---|---|---|")
        for r in gh["similar_tools"]:
            rel_col = f"`{r['latest_release']}` ({r['latest_release_date']})" if r.get("latest_release") else "-"
            hp = r["homepage"] or r["url"]
            md_parts.append(
                f"| [{r['repo']}]({r['url']}) | {r['stars']:,} | {r['forks']:,} | {r['open_issues']:,} | "
                f"{r['pushed_at']} | {rel_col} | {r['license']} | {hp} |"
            )
        md_parts.append("")
        for r in gh["repos"][:4]:
            if r.get("release_notes_excerpt"):
                md_parts.append(f"- **{r['repo']} `{r['latest_release']}` ({r['latest_release_date']})**: {r['release_notes_excerpt']}")

    if cards:
        md_parts.append("\n### OpenSSF Scorecard (`deps.dev`)")
        for c in cards:
            weak = f"; weakest checks: {', '.join(c['weak_checks'])}" if c.get("weak_checks") else ""
            md_parts.append(f"- **{c['repo']}**: {c['score']}/10 (scored {c['date']}){weak} — {c['url']}")

    if l30.get("clusters_excerpt"):
        md_parts.append("\n### Optional Hook Notes (`last30days`)")
        md_parts.append(l30["clusters_excerpt"][:2500])

    if red.get("items") or ar.get("youtube"):
        md_parts.append("\n## 5. Reddit Discussions & YouTube Videos + Transcripts")
        for it in red.get("items", [])[:6]:
            d_str = f" ({it['date']})" if it.get("date") else ""
            md_parts.append(f"- [Reddit · {it.get('subreddit', 'reddit')}] **{it['title']}**{d_str} — {it['url']}")
            if it.get("excerpt"):
                md_parts.append(f"  > {it['excerpt'][:650].replace(chr(10), ' ')}")
            elif it.get("text"):
                md_parts.append(f"  > {it['text'][:260]}")
        for it in ar.get("youtube", [])[:6]:
            md_parts.append(f"- [YouTube] **{it['title']}** by {it['author']} ({it['views']:,} views) — {it['url']}")
            if it.get("transcript"):
                md_parts.append(f"  > Transcript excerpt: {it['transcript'][:700]}")

    if hn.get("items"):
        md_parts.append("\n## 6. Hacker News Engineering Discussions")
        for it in hn["items"][:10]:
            md_parts.append(f"- ({it['date']}, {it['points']} pts, {it['comments']} cmts) [{it['title']}]({it['url']})")

    if so.get("items") or lob.get("items"):
        md_parts.append("\n## 7. Stack Overflow & Lobste.rs")
        for it in lob.get("items", [])[:6]:
            md_parts.append(f"- [Lobste.rs] ({it['date']}, {it['score']} votes, {it['comments']} cmts) [{it['title']}]({it['url']})")
        for it in so.get("items", [])[:6]:
            md_parts.append(f"- [Stack Overflow] ({it['date']}, score {it['score']}, {it['answers']} ans) [{it['title']}]({it['url']})")

    if poly.get("items"):
        md_parts.append("\n## 8. Prediction Markets (Polymarket, Keyless)")
        for it in poly["items"]:
            end_s = f" (ends {it['end_date']})" if it.get("end_date") else ""
            md_parts.append(f"- [{it['title']}]({it['url']}){end_s}: {it['odds']}")

    if web_items:
        md_parts.append("\n## 9. Multi-Engine Open Web (`Argo` + Local `SearXNG` + `Agent-Reach`)")
        for it in web_items[:18]:
            d_str = f" ({it['date']})" if it.get("date") else ""
            md_parts.append(f"- [{it['source']}]{d_str} [{it['title']}]({it['url']}) — {it['snippet'][:180]}")

    if fc.get("pages"):
        md_parts.append("\n## 10. Full-Page Extractions (Local Docker `Firecrawl` / Keyless Reader)")
        for p in fc["pages"]:
            md_parts.append(f"\n### {p['title'] or p['domain']} (`{p['backend']}`, {p['chars']:,} chars)\nURL: {p['url']}\n\n{p['excerpt'][:1200]}")

    if arx.get("items"):
        md_parts.append("\n## 11. arXiv Recent Papers")
        for it in arx["items"][:5]:
            md_parts.append(f"- ({it['date']}) [{it['title']}]({it['url']}) — {it['summary'][:180]}")

    if sweep.get("items"):
        md_parts.append("\n## 12. Trusted Worldwide Sources (registry sweep)")
        md_parts.append(f"Source packs: {', '.join(packs)}. Region spread of all trusted hits: " + (", ".join(f"{r} {c}" for r, c in region_spread.items()) or "none") + ".")
        for it in sweep["items"][:30]:
            d_str = f" ({it['date']})" if it.get("date") else ""
            lang = f", {it['lang']}" if it.get("lang") not in ("", "en") else ""
            md_parts.append(f"- [{it['region']} · {it['site']} · tier {it['tier']}{lang}]{d_str} [{it['title']}]({it['url']}) — {it['snippet'][:180]}")

    if feeds.get("items"):
        md_parts.append("\n## 13. Regional Developer Communities & Knowledge Feeds")
        for it in feeds["items"]:
            bits = [b for b in (it.get("date"), f"score {it['score']:,}" if it.get("score") else "", it.get("note")) if b]
            lang = f", {it['lang']}" if it.get("lang") not in ("", "en") else ""
            md_parts.append(f"- [{it['source']} · {it['region']}{lang}] [{it['title']}]({it['url']})" + (f" — {'; '.join(bits)}" if bits else ""))

    if related:
        md_parts.append("\n## 14. Related Reports in the Local Library")
        md_parts.append("Read these before synthesizing; reuse what still holds and state what this run changes.")
        for r in related:
            md_parts.append(f"- ({r['date']}) **{r['title']}** — {r['path']} (shared terms: {', '.join(r['shared'])})")

    md_parts.append("\n## 15. Engine Telemetry Tree\n")
    md_parts.append("```text\n" + telemetry_tree + "\n```")

    full_md = "\n".join(md_parts)
    raw_md_path.write_text(full_md, encoding="utf-8")

    # Layer 4: Complete Structured JSON Payload
    full_json: dict[str, Any] = {
        "schema": "opendossier.raw.v1",
        "topic": topic,
        "slug": slug,
        "date": TODAY_STR,
        "generated_utc": NOW_UTC.isoformat(),
        "depth": args.depth,
        "rerun_cmd": rerun_cmd,
        "query_notes": query_notes,
        "elapsed_s": elapsed_total,
        "cost_usd": 0.0,
        "synthesis_model": args.model or "",
        "llm_calls_by_engine": 0,
        "credentials_stripped": len(stripped_credential_names()),
        "degraded": degraded,
        "optional_inactive": optional_inactive,
        "paths": {
            "raw_md": str(raw_md_path),
            "json": str(json_path),
            "html": str(html_path) if html_path else "",
        },
        "freshness": freshness,
        "voices": voices,
        "clusters": clusters,
        "comparison": comparison,
        "polymarket": poly.get("items", []),
        "packages": reg.get("packages", []),
        "eol": reg.get("eol", []),
        "eol_alerts": reg.get("eol_alerts", []),
        "advisories": reg.get("advisories", []),
        "github": {
            "backend": gh.get("backend", ""),
            "repos": gh.get("repos", []),
            "similar_tools": gh.get("similar_tools", []),
            "total_stars": gh.get("total_stars", 0),
            "total_open_issues": gh.get("total_open_issues", 0),
        },
        "community": {
            "last30days_stats": l30.get("stats", {}),
            "quotes": combined_quotes,
            "clusters_excerpt": l30.get("clusters_excerpt", ""),
            "reddit": red.get("items", []),
            "youtube": ar.get("youtube", []),
            "youtube_transcripts": int(ar.get("youtube_transcripts") or 0),
            "hn": hn.get("items", []),
            "hn_quotes": hn.get("quotes", []),
            "stackoverflow": so.get("items", []),
            "lobsters": lob.get("items", []),
        },
        "web": web_items,
        "firecrawl_pages": fc.get("pages", []),
        "arxiv": arx.get("items", []),
        "packs": packs,
        "packs_matched_by": pack_info["matched_by"],
        "subreddits": subreddits,
        "trusted": {"queries": sweep.get("queries", 0), "sites": sweep.get("sites", 0), "regions": sweep.get("regions", {}), "items": sweep.get("items", [])},
        "feeds": {"sources": feeds.get("feeds", []), "items": feeds.get("items", [])},
        "region_spread": region_spread,
        "scorecards": cards,
        "exploit_signals": {"cves": sec.get("cves", 0), "kev": sec.get("kev", [])},
        "related_reports": related,
        "engines": {
            "argo": {"ok": argo["ok"], "available": argo.get("available", False), "elapsed_s": argo["elapsed_s"], "count": len(argo["items"]), "error": argo.get("error", "")},
            "agent_reach": {"ok": ar["ok"], "available": ar.get("available", False), "elapsed_s": ar["elapsed_s"], "count": len(ar["youtube"]) + len(ar["web"]), "transcripts": int(ar.get("youtube_transcripts") or 0), "errors": ar.get("errors", [])},
            "reddit_local": {"ok": red["ok"], "reachable": red.get("reachable", False), "optional_skipped": red.get("optional_skipped", False), "elapsed_s": red["elapsed_s"], "count": len(red["items"]), "hydrated": int(red.get("hydrated") or 0), "error": red.get("error", "")},
            "searxng": {"ok": searx["ok"], "optional_skipped": searx.get("optional_skipped", False), "elapsed_s": searx["elapsed_s"], "count": len(searx["items"]), "error": searx.get("error", "")},
            "firecrawl_local": {"ok": fc["ok"], "elapsed_s": fc["elapsed_s"], "count": len(fc["pages"]), "local_pages": int(fc.get("local_pages") or 0), "fallback_pages": int(fc.get("fallback_pages") or 0), "errors": fc.get("errors", [])},
            "github": {"ok": gh["ok"], "reachable": gh.get("reachable", False), "backend": gh.get("backend", ""), "elapsed_s": gh["elapsed_s"], "count": len(gh["repos"]), "error": gh.get("error", "")},
            "hn": {"ok": hn["ok"], "reachable": hn.get("reachable", False), "elapsed_s": hn["elapsed_s"], "count": len(hn["items"]), "quotes": len(hn.get("quotes") or [])},
            "stackoverflow": {"ok": so["ok"], "reachable": so.get("reachable", False), "elapsed_s": so["elapsed_s"], "count": len(so["items"])},
            "lobsters": {"ok": lob["ok"], "reachable": lob.get("reachable", False), "elapsed_s": lob["elapsed_s"], "count": len(lob["items"])},
            "polymarket": {"ok": poly["ok"], "reachable": poly.get("reachable", False), "elapsed_s": poly["elapsed_s"], "count": len(poly["items"])},
            "registries_eol_osv": {"ok": reg["ok"], "elapsed_s": reg["elapsed_s"], "packages": len(reg["packages"]), "eol": len(reg["eol"]), "advisories": len(reg["advisories"])},
            "arxiv": {"ok": arx["ok"], "reachable": arx.get("reachable", False), "elapsed_s": arx["elapsed_s"], "count": len(arx["items"])},
            "trusted_sweep": {"ok": sweep["ok"], "optional_skipped": sweep.get("optional_skipped", False), "elapsed_s": sweep["elapsed_s"], "count": len(sweep["items"]), "errors": sweep.get("errors", [])},
            "global_feeds": {"ok": feeds["ok"], "elapsed_s": feeds["elapsed_s"], "count": len(feeds["items"]), "errors": feeds.get("errors", [])},
        },
        "telemetry_tree": telemetry_tree,
    }
    if fut_l30 is not None:
        full_json["engines"]["last30days"] = {"ok": l30["ok"], "elapsed_s": l30.get("elapsed_s", 0), "error": l30.get("error", ""), "raw_file": l30.get("raw_file", "")}
    json_path.write_text(json.dumps(full_json, indent=2, ensure_ascii=False), encoding="utf-8")

    # Record strictly anonymous local telemetry (never writes topic text, URLs, prompts, or paths)
    corr_count = sum(1 for c in clusters if c.get("corroboration") == "corroborated")
    record_local_telemetry(
        depth=args.depth,
        packs=packs,
        matched_by=pack_info["matched_by"],
        elapsed_s=elapsed_total,
        degraded_engines=degraded,
        cluster_count=len(clusters),
        corroborated_count=corr_count,
    )

    # Layer 2: Auto-render responsive visual HTML report + update local library index
    if html_path:
        renderer = Path(__file__).with_name("render_report.py")
        if renderer.exists():
            try:
                subprocess.run(
                    [sys.executable, str(renderer), "--raw", str(json_path), "--out", str(html_path), "--update-index"],
                    check=True,
                    capture_output=True,
                    env=clean_env(),
                    timeout=60,
                )
            except Exception as e:
                print(f"[opendossier] Visual renderer warning: {e}", file=sys.stderr)

    # Opt-In Model Router (runs ONLY when user explicitly passes --synthesize or --second-opinion)
    if args.synthesize or args.second_opinion:
        try:
            import llm_router as lr
            if args.synthesize:
                syn_res = lr.synthesize_dossier(full_md, topic, mode="synthesize", provider=args.llm_provider, model=args.model)
                if syn_res["ok"]:
                    syn_path = out_dir / f"{slug}-{TODAY_STR}-synthesis.md"
                    syn_path.write_text(
                        f"<!-- OpenDossier Opt-In Synthesis ({syn_res['provider']}:{syn_res['model']}) -->\n\n{syn_res['text']}\n",
                        encoding="utf-8",
                    )
                    print(f"[opendossier] Opt-in synthesis saved -> {syn_path} ({syn_res['provider']}:{syn_res['model']})", file=sys.stderr)
                else:
                    print(f"[opendossier] Opt-in synthesis skipped: {syn_res['error']}", file=sys.stderr)
            if args.second_opinion:
                draft_p = Path(args.second_opinion).expanduser()
                if draft_p.is_file():
                    crit_res = lr.synthesize_dossier(
                        full_md, topic, mode="second-opinion",
                        draft_md=draft_p.read_text(encoding="utf-8", errors="replace"),
                        provider=args.llm_provider, model=args.model,
                    )
                    if crit_res["ok"]:
                        crit_path = out_dir / f"{slug}-{TODAY_STR}-critique.md"
                        crit_path.write_text(
                            f"<!-- OpenDossier Second-Opinion Audit ({crit_res['provider']}:{crit_res['model']}) -->\n\n{crit_res['text']}\n",
                            encoding="utf-8",
                        )
                        print(f"[opendossier] Second-opinion audit saved -> {crit_path} ({crit_res['provider']}:{crit_res['model']})", file=sys.stderr)
                    else:
                        print(f"[opendossier] Second-opinion audit skipped: {crit_res['error']}", file=sys.stderr)
        except Exception as e:
            print(f"[opendossier] Opt-in router error: {e}", file=sys.stderr)

    print(full_md[:18000])
    if len(full_md) > 18000:
        print(f"\n[... truncated for stdout; full dossier saved to {raw_md_path} ...]\n")
        print("```text\n" + telemetry_tree + "\n```")

    if args.open and html_path and html_path.exists():
        try:
            if sys.platform == "win32":
                os.startfile(str(html_path))  # type: ignore[attr-defined]
            else:
                webbrowser.open(html_path.as_uri())
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
