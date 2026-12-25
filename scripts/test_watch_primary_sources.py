from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import gzip
import io
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from urllib.error import URLError

import watch_primary_sources as watch

FEED = "https://example.org/feed"
FEED_2 = "https://example.org/other"
OLD = "https://example.org/blog/old"
NEW = "https://example.org/blog/new"


def rss(*links):
    rows = "".join(f"<item><link>{url}</link></item>" for url in links)
    return f"<rss><channel>{rows}</channel></rss>".encode()


class Poll(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "watch.sqlite"
        self.cfg = {"feed": {"one": FEED, "two": FEED_2}}
        self.fixtures = {}
        self.calls = []
        orig_fetch = watch.fetch
        watch.fetch = self.mock_fetch
        self.addCleanup(setattr, watch, "fetch", orig_fetch)

    def mock_fetch(self, url, hosts, prior=(None, None)):
        self.calls.append((url, prior))
        body = self.fixtures[url]
        if isinstance(body, Exception):
            raise body
        return body, 'etag', 'date', url

    def cycle(self, **kwargs):
        return watch.poll(self.cfg, self.db, **kwargs)

    def test_seed_then_same_does_not_deliver(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        called = []
        self.assertEqual(self.cycle(deliver=called.append)["new"], [])
        self.fixtures = {FEED: None, FEED_2: None}
        self.assertEqual(self.cycle(deliver=called.append)["sources"], {"one": "not_modified", "two": "not_modified"})
        self.assertEqual(self.calls[-1][1], ("etag", "date"))
        self.assertEqual(called, [])

    def test_new_url_normalizes_deduplicates_and_delivers_once(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle()
        self.fixtures = {FEED: rss(NEW + "?utm_source=test", OLD), FEED_2: rss(NEW, OLD)}
        called = []
        received = lambda x: called.append(x) or True
        self.assertEqual(self.cycle(deliver=received)["new"], [{"source": "one", "url": NEW}])
        self.assertEqual(self.cycle(deliver=received)["new"], [])
        self.assertEqual(called, [{"source": "one", "url": NEW}])

    def test_source_error_does_not_reset_state_or_hide_other_change(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle()
        self.fixtures = {FEED: b"<html>blocked</html>", FEED_2: rss(NEW, OLD)}
        result = self.cycle()
        self.assertEqual(result["sources"]["one"], "error")
        self.assertEqual(result["new"], [{"source": "two", "url": NEW}])
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT etag FROM feeds WHERE url=?", (FEED,)).fetchone(), ("etag",))

    def test_unacknowledged_runner_work_is_retried_not_rereported(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle()
        self.fixtures[FEED] = rss(NEW)
        result = self.cycle(deliver=lambda _: False)
        self.assertEqual(result["errors"][0]["stage"], "runner")
        sent = []
        self.assertEqual(self.cycle(deliver=lambda x: sent.append(x) or True)["new"], [])
        self.assertEqual(sent[0]["url"], NEW)

    def test_body_is_only_fetched_for_new_links_on_registered_hosts(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle(capture=True)
        other = "https://unregistered.example/blog/a"
        self.fixtures = {FEED: rss(NEW, other, OLD), FEED_2: rss(OLD),
                         NEW: ("<main><script>ignore</script><p>" + ("Public prose. " * 15) + "</p></main>").encode()}
        r = self.cycle(capture=True)
        self.assertEqual(len(r["new"]), 2)
        self.assertFalse(any(u in (OLD, other) for u, _ in self.calls))
        self.assertEqual(r["errors"][0]["stage"], "body")
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        body, digest = db.execute("SELECT body, sha256 FROM links WHERE url=?", (NEW,)).fetchone()
        self.assertNotIn("ignore", body)
        self.assertEqual(len(digest), 64)

    def test_same_url_change_uses_normalized_content_and_signals_revision(self):
        self.cfg = {"page": {"spec": FEED}}
        label = "The public operating contract. " * 12
        self.fixtures = {FEED: f"<main>   {label}</main>".encode()}
        self.assertEqual(self.cycle()["new"], [])
        self.fixtures[FEED] = f"<main>\n{label.strip()}</main>".encode()
        self.assertEqual(self.cycle()["new"], [])
        self.fixtures[FEED] = f"<main>{label}Changed rule.</main>".encode()
        changed = self.cycle()["new"]
        self.assertEqual(len(changed), 1)
        self.assertEqual((changed[0]["kind"], changed[0]["url"]), ("revision", FEED))
        self.assertEqual(self.cycle()["new"], [])

    def test_github_events_filter_private_and_unsupported_events(self):
        data = [{"type": "WatchEvent", "public": True}, {
            "type": "PullRequestEvent", "public": False,
            "payload": {"pull_request": {"html_url": OLD}}
        }, {
            "type": "PullRequestEvent", "public": True,
            "payload": {"pull_request": {"html_url": NEW}}
        }]
        self.assertEqual(watch.entries("github_events", json.dumps(data).encode(), FEED), (NEW,))
        self.assertEqual(watch.entries("github_events", b"[]", FEED), ())
        with self.assertRaises(ValueError):
            watch.entries("github_events", b'{"message":"rate limit"}', FEED)

    def test_alternate_feed_shapes_and_strict_html_match(self):
        atom = f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="{NEW}"/></entry></feed>'.encode()
        self.assertEqual(watch.entries("feed", atom, FEED), (NEW,))
        git = json.dumps([{"draft": True, "html_url": OLD}, {"html_url": NEW}]).encode()
        self.assertEqual(watch.entries("github", git, FEED), (NEW,))
        html = b'<a href="/blog">Index</a><a href="/blog/new#top">Read</a><a href="https://unregistered.example/blog/x">Other</a>'
        self.assertEqual(watch.entries("html", html, FEED, "/blog/"), (NEW,))
        legacy = rss(NEW.replace("https://", "http://"), "http://other.example/blog/post")
        self.assertEqual(watch.entries("feed", legacy, FEED), (NEW,))
        dated = b'<a href="/search/label/topic">Tag</a><a href="/2026/10/article.html">Post</a>'
        self.assertEqual(watch.entries("html", dated, FEED, "/", r"^/[0-9]{4}/[0-9]{2}/[^/]+[.]html$"),
                         ("https://example.org/2026/10/article.html",))

    def test_precheck_exit_codes_and_output(self):
        src = self.db.with_name("sources.toml")
        src.write_text(f'[feed]\none = "{FEED}"\n', encoding="utf-8")
        argv = ["--sources", str(src), "--state", str(self.db), "--precheck"]

        def run_cli():
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = watch.main(argv)
            return rc, out.getvalue(), err.getvalue()

        self.fixtures = {FEED: rss(OLD)}
        self.assertEqual(run_cli(), (1, "", ""))
        self.assertEqual(run_cli(), (1, "", ""))
        self.fixtures = {FEED: rss(NEW, OLD)}
        rc, out, err = run_cli()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn(f"- [one] {NEW}", out)
        self.fixtures = {FEED: URLError("offline")}
        rc, out, err = run_cli()
        self.assertEqual((rc, err), (2, ""))
        self.assertIn("- [one] <urlopen error offline>", out)

    def run_two_sources(self, *flags):
        src = self.db.with_name("sources.toml")
        src.write_text(f'[feed]\none = "{FEED}"\ntwo = "{FEED_2}"\n', encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = watch.main(["--sources", str(src), "--state", str(self.db), *flags])
        self.assertEqual(err.getvalue(), "")
        return rc, out.getvalue()

    def seed_two_sources(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle()

    def test_precheck_partial_failure_with_new_items_keeps_both(self):
        self.seed_two_sources()
        self.fixtures = {FEED: URLError("offline"), FEED_2: rss(NEW, OLD)}
        rc, out = self.run_two_sources("--precheck")
        self.assertEqual(rc, 0)
        self.assertIn(f"- [two] {NEW}", out)
        self.assertIn("- [one] <urlopen error offline>", out)

    def test_precheck_partial_failure_without_new_items_returns_two(self):
        self.seed_two_sources()
        self.fixtures = {FEED: URLError("offline"), FEED_2: rss(OLD)}
        rc, out = self.run_two_sources("--precheck")
        self.assertEqual(rc, 2)
        self.assertIn("- [one] <urlopen error offline>", out)
        self.assertNotIn("Updates", out)

    def test_monitor_only_precheck_partial_failure_returns_two_and_retains_new(self):
        self.seed_two_sources()
        self.fixtures = {FEED: URLError("offline"), FEED_2: rss(NEW, OLD)}
        rc, out = self.run_two_sources("--monitor-only", "--precheck")
        self.assertEqual(rc, 2)
        self.assertIn("- [one] <urlopen error offline>", out)
        self.assertNotIn(NEW, out)
        self.assertEqual(watch.pending(self.db), [{"source": "two", "url": NEW}])

    def test_json_mode_reports_partial_failure_without_failing_the_run(self):
        self.seed_two_sources()
        rc, out = self.run_two_sources()
        self.assertEqual((rc, json.loads(out)["errors"]), (0, []))
        self.fixtures = {FEED: URLError("offline"), FEED_2: rss(OLD)}
        rc, out = self.run_two_sources()
        self.assertEqual(rc, 0)
        self.assertEqual([e["source"] for e in json.loads(out)["errors"]], ["one"])

    def test_monitor_only_precheck_skips_agent_for_changes_and_no_changes(self):
        src = self.db.with_name("sources.toml")
        src.write_text(f'[feed]\none = "{FEED}"\n', encoding="utf-8")
        argv = ["--sources", str(src), "--state", str(self.db), "--monitor-only", "--precheck"]
        self.fixtures = {FEED: rss(OLD)}
        with redirect_stdout(io.StringIO()):
            self.assertEqual(watch.main(argv), 1)
        self.fixtures[FEED] = rss(NEW, OLD)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(watch.main(argv), 1)
        self.assertEqual(watch.pending(self.db), [{"source": "one", "url": NEW}])

    def test_monitor_only_precheck_returns_two_if_all_sources_fail(self):
        src = self.db.with_name("sources.toml")
        src.write_text(f'[feed]\none = "{FEED}"\n', encoding="utf-8")
        self.fixtures = {FEED: URLError("offline")}
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(watch.main(["--sources", str(src), "--state", str(self.db),
                                         "--monitor-only", "--precheck"]), 2)

    def test_empty_feed_is_success_and_broken_or_linkless_feed_is_failure(self):
        atom = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>t</title></feed>'
        self.fixtures = {FEED: rss(), FEED_2: atom}
        self.assertEqual(self.cycle(), {"sources": {"one": "empty", "two": "empty"}, "new": [], "errors": []})
        self.fixtures = {FEED: b"<rss><channel>", FEED_2: b"<rss><channel><item/></channel></rss>"}
        result = self.cycle()
        self.assertEqual(result["sources"], {"one": "error", "two": "error"})
        self.assertIn("no element found", result["errors"][0]["reason"])
        self.assertIn("no article links", result["errors"][1]["reason"])

    def test_empty_first_sight_does_not_seed_and_empty_later_keeps_state(self):
        self.fixtures = {FEED: rss(), FEED_2: rss(OLD)}
        self.cycle()
        self.fixtures = {FEED: rss(OLD), FEED_2: rss()}
        result = self.cycle()
        self.assertEqual((result["sources"], result["new"]), ({"one": "seeded", "two": "empty"}, []))
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(NEW)}
        self.assertEqual(self.cycle()["new"], [{"source": "two", "url": NEW}])

    def test_precheck_reports_empty_feed_without_failing(self):
        self.fixtures = {FEED: rss(), FEED_2: rss(OLD)}
        rc, out = self.run_two_sources("--precheck")
        self.assertEqual(rc, 1)
        self.assertIn("- [one] ok, 0 items", out)
        self.assertNotIn("Failures", out)

    def test_doctype_in_cdata_or_comment_is_content_but_real_dtd_is_rejected(self):
        body = '<![CDATA[<!DOCTYPE html><!ENTITY x "y"><p>post</p>]]>'
        feed = (f'<?xml version="1.0"?><!-- <!DOCTYPE no> --><rss><channel><item><link>{NEW}</link>'
                f'<description>{body}</description></item></channel></rss>')
        self.assertEqual(watch.entries("feed", feed.encode(), FEED), (NEW,))
        plain = rss(NEW).decode()
        for dtd in ('<!DOCTYPE rss>',
                    '<!DOCTYPE rss SYSTEM "https://example.org/x.dtd">',
                    '<!DOCTYPE rss [<!ENTITY a "aaaaaaaaaa">]>'):
            for encoding in ("utf-8", "utf-16"):
                with self.subTest(dtd=dtd, encoding=encoding), self.assertRaisesRegex(ValueError, "DTD"):
                    watch.entries("feed", f'<?xml version="1.0"?>\n{dtd}{plain}'.encode(encoding), FEED)


class CannedResponse(io.BytesIO):
    """What urllib's opener returns, as far as fetch() reads it."""
    def __init__(self, body, headers):
        super().__init__(body)
        self.headers = Message()
        for key, value in headers.items():
            self.headers[key.replace("_", "-")] = value

    def geturl(self):
        return FEED


class Gzip(unittest.TestCase):
    """fetch() against a canned response; no network."""
    def replace(self, target, name, value):
        self.addCleanup(setattr, target, name, getattr(target, name))
        setattr(target, name, value)

    def fetch(self, body, **headers):
        opener = SimpleNamespace(open=lambda request, timeout: CannedResponse(body, headers))
        self.replace(watch, "build_opener", lambda *handlers: opener)
        return watch.fetch(FEED, {"example.org"})[0]

    def test_gzip_is_expanded_whatever_the_case(self):
        feed = rss(NEW)
        self.assertEqual(self.fetch(gzip.compress(feed), Content_Encoding="gzip"), feed)
        self.assertEqual(self.fetch(gzip.compress(feed), content_encoding="GZip"), feed)
        self.assertEqual(self.fetch(feed), feed)

    def test_expanded_size_is_limited(self):
        self.replace(watch, "LIMIT", 1000)
        self.assertEqual(len(self.fetch(gzip.compress(b"a" * 1000), Content_Encoding="gzip")), 1000)
        with self.assertRaisesRegex(ValueError, "decompressed response exceeds"):
            self.fetch(gzip.compress(b"a" * 1001), Content_Encoding="gzip")

    def test_broken_gzip_is_a_reported_failure(self):
        whole = gzip.compress(rss(NEW))
        for body in (b"not gzip", whole[:-12], whole[:10] + b"\xff" * 20):
            with self.subTest(body=body[:4]), self.assertRaisesRegex(ValueError, "invalid gzip response"):
                self.fetch(body, Content_Encoding="gzip")

    def test_curl_fallback_also_expands_gzip(self):
        feed = rss(NEW)

        def curl(cmd, **_):
            Path(cmd[cmd.index("-D") + 1]).write_bytes(b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n\r\n")
            Path(cmd[cmd.index("-o") + 1]).write_bytes(gzip.compress(feed))
            return SimpleNamespace(returncode=0, stdout="200", stderr="")

        self.replace(watch.shutil, "which", lambda name: "curl.exe")
        self.replace(watch, "run", curl)
        self.assertEqual(watch._fetch_via_curl(FEED, {"example.org"}, (None, None), "tls")[0], feed)


if __name__ == "__main__":
    unittest.main()
