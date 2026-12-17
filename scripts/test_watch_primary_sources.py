from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import ssl
from subprocess import CompletedProcess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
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
        self.patch = patch.object(watch, "fetch", self.mock_fetch)
        self.patch.start()
        self.addCleanup(self.patch.stop)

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
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("one", err)

    def test_monitor_only_records_deduplicated_changes_without_dispatch(self):
        self.fixtures = {FEED: rss(OLD), FEED_2: rss(OLD)}
        self.cycle()
        self.fixtures[FEED] = rss(NEW, OLD)
        called = []
        result = self.cycle(deliver=called.append, monitor_only=True)
        self.assertEqual(result["new"], [{"source": "one", "url": NEW}])
        self.assertEqual(self.cycle(monitor_only=True)["new"], [])
        self.assertEqual(called, [])
        self.assertEqual(watch.pending(self.db), [{"source": "one", "url": NEW}])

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

    def test_review_pending_rejects_polling_or_dispatch(self):
        with self.assertRaises(SystemExit):
            watch.main(["--review-pending", "--monitor-only"])

class FetchFallback(unittest.TestCase):
    def test_windows_curl_tls_fallback_enforces_hosts_and_handles_304(self):
        ssl_err = URLError(ssl.SSLCertVerificationError("certificate has expired"))
        responses = []

        def fake_run(cmd, **kwargs):
            hdr = Path(cmd[cmd.index("-D") + 1])
            body = Path(cmd[cmd.index("-o") + 1])
            rc, status, headers_text, payload, stderr = responses.pop(0)
            hdr.write_bytes(headers_text.encode("latin-1"))
            body.write_bytes(payload)
            return CompletedProcess(cmd, rc, status, stderr)

        with (
            patch.object(watch, "os", SimpleNamespace(name="nt")),
            patch.object(watch.shutil, "which", return_value="curl.exe"),
            patch.object(watch, "build_opener") as mock_opener,
            patch.object(watch, "run", side_effect=fake_run),
        ):
            mock_opener.return_value.open.side_effect = ssl_err
            responses.append((0, "200", "HTTP/1.1 200 OK\r\nETag: \"v1\"\r\nLast-Modified: Mon\r\n", rss(NEW), ""))
            self.assertEqual(watch.fetch(FEED, {"example.org"}), (rss(NEW), '"v1"', "Mon", FEED))
            responses.append((0, "304", "HTTP/1.1 304 Not Modified\r\n", b"", ""))
            self.assertEqual(watch.fetch(FEED, {"example.org"}, ('"v1"', "Mon")), (None, '"v1"', "Mon", FEED))
            responses.append((0, "302", "HTTP/1.1 302 Found\r\nLocation: https://evil.example/x\r\n", b"", ""))
            with self.assertRaisesRegex(ValueError, "redirect outside registered hosts"):
                watch.fetch(FEED, {"example.org"})
            responses.append((60, "", "", b"", "schannel verify failed"))
            with self.assertRaisesRegex(ValueError, "curl.exe failed"):
                watch.fetch(FEED, {"example.org"})


if __name__ == "__main__":
    unittest.main()
