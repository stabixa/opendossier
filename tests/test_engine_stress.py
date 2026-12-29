"""Offline security, portability, XSS, clustering, and public-repo hygiene stress tests."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_profile as bp  # noqa: E402
import opendossier_engine as eng  # noqa: E402
import render_report as rr  # noqa: E402


class SecurityAndZeroCost(unittest.TestCase):
    def test_clean_env_strips_all_paid_and_llm_credentials(self):
        fake_secrets = {
            "OPENAI_API_KEY": "sk-test-fake",
            "ANTHROPIC_API_KEY": "sk-ant-fake",
            "GEMINI_API_KEY": "AIzaFakeKey123",
            "FIRECRAWL_API_KEY": "fc-fake-key",
            "SCRAPECREATORS_API_KEY": "sc-fake",
            "BRAVE_API_KEY": "brave-fake",
            "EXA_API_KEY": "exa-fake",
            "PERPLEXITY_API_KEY": "pplx-fake",
            "OPENROUTER_API_KEY": "sk-or-fake",
            "SERPER_API_KEY": "serper-fake",
            "XAI_API_KEY": "xai-fake",
            "AUTH_TOKEN": "tok-fake",
            "CT0": "cookie-fake",
            "BSKY_APP_PASSWORD": "pw-fake",
            "LAST30DAYS_API_BASE": "https://hosted.example",
            "AWS_SECRET_ACCESS_KEY": "aws-secret-fake",
            "GH_TOKEN": "gh-local-free-token",
        }
        with mock.patch.dict(os.environ, fake_secrets, clear=False):
            env_strict = eng.clean_env()
            for k in fake_secrets:
                self.assertNotIn(k, env_strict, f"secret leaked into clean_env: {k}")
            self.assertEqual(env_strict.get("PYTHONUTF8"), "1")

            env_gh = eng.clean_env(keep=eng.GH_FREE_KEYS)
            self.assertEqual(env_gh.get("GH_TOKEN"), "gh-local-free-token")
            self.assertNotIn("OPENAI_API_KEY", env_gh)
            self.assertNotIn("FIRECRAWL_API_KEY", env_gh)

    def test_ssrf_and_private_hosts_rejected(self):
        bad_urls = [
            "http://127.0.0.1:8888/search",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/admin",
            "http://192.168.1.1/",
            "http://172.16.0.1/",
            "http://[::1]:3002/",
            "http://localhost:5187/",
            "https://printer.local/status",
            "https://api.internal/v1",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "ftp://example.com/file",
        ]
        for u in bad_urls:
            self.assertEqual(eng.canonical_url(u), "", f"should reject non-public URL: {u}")

        good = eng.canonical_url("https://Example.COM/docs/guide/?utm_source=x&fbclid=123&page=2")
        self.assertEqual(good, "https://example.com/docs/guide?page=2")


class RendererSecurityAndOffline(unittest.TestCase):
    def test_renderer_escapes_xss_and_blocks_javascript_urls(self):
        xss = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
        raw = {
            "schema": "opendossier.raw.v1",
            "topic": f"Audit {xss}",
            "date": "2026-12-29",
            "depth": "quick",
            "clusters": [{
                "label": f"Cluster {xss}",
                "corroboration": "corroborated",
                "source_types": ["github", "hackernews"],
                "latest_date": "2026-12-28",
                "refs": [{"source": "hackernews", "url": "javascript:alert(1)", "title": xss}],
            }],
            "comparison": [{
                "entity": xss,
                "repo": "org/repo",
                "repo_url": "javascript:alert(2)",
                "stars": 100,
                "license": "MIT",
                "pushed_at": "2026-12-28",
                "hn_hits": 4,
            }],
            "polymarket": [{"title": xss, "url": "data:text/html,boom", "odds": "Yes 50%"}],
            "community": {
                "quotes": [{"source": "Hacker News", "author": "alice<script>", "url": "javascript:void(0)", "text": xss}],
                "hn": [{"title": xss, "url": "javascript:alert(3)", "points": 10, "comments": 2, "date": "2026-12-28"}],
            },
            "web": [{"source": "SearXNG", "title": xss, "url": "javascript:alert(4)", "snippet": xss, "date": "2026-12-28"}],
            "trusted": {"items": [{"site": "Docs", "region": "eu", "tier": 1, "lang": "en", "title": xss, "url": "javascript:alert(5)", "date": "2026-12-28"}]},
        }
        spec = rr.attach_raw_sections(rr.build_default_spec_from_raw(raw), [raw])
        page = rr.render_html(spec)
        self.assertNotIn('<script>alert("xss")</script>', page)
        self.assertNotIn('onerror=alert(1)>', page)
        self.assertNotIn('href="javascript:', page.lower())
        self.assertNotIn('href="data:', page.lower())
        self.assertIn("CORROBORATED", page)
        self.assertIn("Head-to-Head Entity Comparison", page)

    def test_rendered_report_and_library_index_have_zero_external_cdns(self):
        raw = {
            "schema": "opendossier.raw.v1",
            "topic": "Offline Postgres & 日本語 & العربية test",
            "date": "2026-12-29",
            "depth": "quick",
            "freshness": {"within_7d": 1, "within_30d": 2, "within_90d": 2, "older_90d": 0, "total_dated": 2},
        }
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "sample-2026-12-29.json").write_text(json.dumps(raw), encoding="utf-8")
            html_out = rr.render_html(rr.attach_raw_sections(rr.build_default_spec_from_raw(raw), [raw]))
            (d / "sample-2026-12-29.html").write_text(html_out, encoding="utf-8")
            idx_path = rr.update_library_index(d)
            idx_html = idx_path.read_text(encoding="utf-8")

            for doc_name, content in (("report", html_out), ("index", idx_html)):
                self.assertNotIn("fonts.googleapis.com", content, f"external font CDN in {doc_name}")
                self.assertNotIn("cdn.jsdelivr.net", content, f"external JS CDN in {doc_name}")
                self.assertNotIn("unpkg.com", content, f"external unpkg CDN in {doc_name}")
                self.assertNotRegex(content, r'<script[^>]+src="https?://', f"external script in {doc_name}")
            self.assertIn("日本語", html_out)
            self.assertIn("العربية", html_out)


class EngineAlgorithms(unittest.TestCase):
    def test_evidence_clustering_tags_corroborated_vs_single_source(self):
        gh = {"similar_tools": [{"repo": "acme/fastdb", "url": "https://github.com/acme/fastdb", "stars": 4200, "pushed_at": "2026-12-20"}]}
        hn = {"items": [{"title": "Show HN: FastDB columnar engine", "url": "https://news.ycombinator.com/item?id=1", "external_url": "https://github.com/acme/fastdb", "points": 180, "date": "2026-12-22"}]}
        red = {"items": [{"title": "Unrelated singleton note", "url": "https://reddit.com/r/db/comments/xyz/note", "date": "2026-01-01"}]}
        empty = {"items": [], "youtube": []}
        clusters = eng.build_evidence_clusters("fastdb", gh, hn, red, empty, empty, empty, [], empty, empty, empty, empty)
        self.assertTrue(clusters)
        top = clusters[0]
        self.assertEqual(top["corroboration"], "corroborated")
        self.assertEqual(set(top["source_types"]), {"github", "hackernews"})
        single = [c for c in clusters if c["corroboration"] != "corroborated"]
        self.assertTrue(single)

    def test_hn_html_cleaning_and_quote_extraction(self):
        cleaned = eng._clean_hn_html("<p>We migrated to Postgres 17 &amp; dropped pgbouncer latency by 35%.</p><p>Zero downtime.</p>")
        self.assertEqual(cleaned, "We migrated to Postgres 17 & dropped pgbouncer latency by 35%. Zero downtime.")

        fake_item = {
            "id": 999,
            "children": [
                {"id": 1001, "author": "eng1", "created_at": "2026-12-20T10:00:00Z", "text": "<p>[dead]</p>", "children": []},
                {"id": 1002, "author": "eng2", "created_at": "2026-12-20T11:00:00Z",
                 "text": "<p>In production with 40k QPS we measured p99 latency drop from 48ms to 11ms after tuning pool_mode=transaction and disabling prepared statements.</p>",
                 "children": [{"id": 1003}, {"id": 1004}]},
            ],
        }
        with mock.patch.object(eng, "http_json", return_value=(200, fake_item, "")):
            quotes = eng.fetch_hn_comments([{"id": "999", "title": "Postgres pooling", "comments": 20, "date": "2026-12-20"}])
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0]["author"], "eng2")
        self.assertEqual(quotes[0]["url"], "https://news.ycombinator.com/item?id=1002")
        self.assertIn("40k QPS", quotes[0]["text"])

    def test_query_trap_diagnostics(self):
        self.assertEqual(eng.diagnose_query_traps("Postgres connection pooling benchmarks"), [])
        self.assertTrue(eng.diagnose_query_traps("coffee"))
        self.assertTrue(eng.diagnose_query_traps("gift for 42 year old dad"))
        self.assertTrue(eng.diagnose_query_traps("データベース接続プール"))

    def test_eol_status_classification(self):
        self.assertEqual(eng.compute_eol_status(True), ("eol", None))
        self.assertEqual(eng.compute_eol_status(False), ("active", None))
        past = (eng.NOW_UTC - dt.timedelta(days=10)).strftime("%Y-%m-%d")
        soon = (eng.NOW_UTC + dt.timedelta(days=60)).strftime("%Y-%m-%d")
        far = (eng.NOW_UTC + dt.timedelta(days=400)).strftime("%Y-%m-%d")
        self.assertEqual(eng.compute_eol_status(past)[0], "eol")
        self.assertEqual(eng.compute_eol_status(soon)[0], "expiring")
        self.assertEqual(eng.compute_eol_status(far)[0], "active")

    def test_build_profile_never_persists_prompt_text(self):
        secret_prompt = "my-private-client-project-omega using nextjs tailwind react vercel typescript"
        prof = bp.build([], texts=[secret_prompt])
        dumped = json.dumps(prof)
        self.assertNotIn("my-private-client-project-omega", dumped)
        self.assertIn("web", prof["focus_packs"])

    def test_searxng_filters_off_topic_spam_results(self):
        fake_resp = {
            "results": [
                {"url": "https://openwrt.org/toh/start", "title": "OpenWrt Table of Hardware", "content": "Wi-Fi 6 router support"},
                {"url": "https://spam.example/drama", "title": "Watch Random Drama Series", "content": "Completely unrelated spam"},
                {"url": "http://127.0.0.1:9000/internal", "title": "OpenWrt local admin", "content": "private loopback"},
            ]
        }
        with mock.patch.object(eng, "http_json", return_value=(200, fake_resp, "")):
            res = eng.run_searxng("OpenWrt Wi-Fi 6 router", "quick", engines="yahoo,bing")
        self.assertTrue(res["ok"])
        self.assertEqual([i["url"] for i in res["items"]], ["https://openwrt.org/toh/start"])


class PublicRepoHygiene(unittest.TestCase):
    def test_public_repo_contains_no_personal_paths_or_secrets(self):
        forbidden = [
            re.compile(r"[A-Za-z]:\\Users\\[^\\]+", re.I),
            re.compile(r"/Users/[a-zA-Z0-9._-]+/"),
            re.compile(r"/home/[a-zA-Z0-9._-]+/"),
            re.compile(r"\b(?:sk-proj-|sk-ant-api|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,})\b"),
        ]
        scan_files = [
            ROOT / "SKILL.md",
            ROOT / "README.md",
            ROOT / "CONTRIBUTING.md",
            ROOT / "profile.example.json",
            *sorted((ROOT / "agents").glob("*")),
            *sorted((ROOT / "references").glob("*.md")),
            *sorted((ROOT / "scripts").glob("*.py")),
            ROOT / "scripts" / "sources.json",
        ]
        for path in scan_files:
            if not path.is_file():
                continue
            txt = path.read_text(encoding="utf-8", errors="replace")
            for pat in forbidden:
                m = pat.search(txt)
                self.assertIsNone(m, f"Personal path or secret pattern {pat.pattern} found in {path.relative_to(ROOT)}: {m.group(0) if m else ''}")

    def test_skill_frontmatter_and_triggers_meet_agentskills_spec(self):
        txt = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        m_fm = re.match(r"^---\r?\n(.*?)\r?\n---", txt, re.S)
        self.assertIsNotNone(m_fm, "SKILL.md missing YAML frontmatter")
        fm = m_fm.group(1)
        m_name = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
        self.assertIsNotNone(m_name)
        name = m_name.group(1)
        self.assertEqual(name, "opendossier")
        self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)

        m_desc = re.search(r"^description:\s*(.+)$", fm, re.M)
        self.assertIsNotNone(m_desc)
        desc = m_desc.group(1).strip()
        self.assertLessEqual(len(desc), 1024)
        for required_trigger in ("deep research", "opendossier", "dig deeper", "investigate thoroughly", "compare", "alternatives"):
            self.assertIn(required_trigger, desc.lower(), f"Missing trigger phrase: {required_trigger}")

        # Docs should have zero stale legacy devdeep branding
        for doc in (ROOT / "SKILL.md", ROOT / "README.md", ROOT / "CONTRIBUTING.md", *sorted((ROOT / "references").glob("*.md"))):
            self.assertNotIn("devdeep", doc.read_text(encoding="utf-8").lower(), f"Stale devdeep ref in {doc.name}")


if __name__ == "__main__":
    unittest.main()
