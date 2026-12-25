#!/usr/bin/env python3
"""Poll opted-in public sources. First sight seeds, never backfills the review queue."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from gzip import BadGzipFile, GzipFile
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import ssl
from subprocess import TimeoutExpired, run
import sys
import tempfile
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
import zlib

LIMIT = 8 * 1024 * 1024
HEADERS = {"User-Agent": "Kafstyler-Primary-Source-Watch/1.0"}
MAX_REDIRECTS = 5


def canonical(value):
    u = urlsplit(value)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
        raise ValueError("expected a public HTTPS URL")
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
         if not k.lower().startswith("utm_") and k.lower() not in {"trk", "fbclid", "gclid"}]
    return urlunsplit(("https", u.hostname.lower(), u.path or "/", urlencode(q), ""))


class Redirects(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(canonical(newurl)).hostname not in self.hosts:
            raise ValueError("redirect outside registered hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _parse_http_headers(raw_headers):
    normalized = raw_headers.replace("\r\n", "\n").strip()
    blocks = [b for b in re.split(r"\n{2,}", normalized) if b.strip()]
    headers = {}
    if blocks:
        for line in blocks[-1].splitlines()[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
    return headers


def _decode(data, content_encoding):
    """Undo gzip transfer compression; LIMIT bounds both the wire and the expanded size."""
    if len(data) > LIMIT:
        raise ValueError("response exceeds 8 MiB")
    if (content_encoding or "").strip().lower() != "gzip":
        return data
    try:
        data = GzipFile(fileobj=BytesIO(data)).read(LIMIT + 1)
    except (BadGzipFile, EOFError, zlib.error) as e:
        raise ValueError(f"invalid gzip response: {e}") from e
    if len(data) > LIMIT:
        raise ValueError("decompressed response exceeds 8 MiB")
    return data


def _fetch_via_curl(url, hosts, prior, ssl_error):
    curl_bin = shutil.which("curl.exe")
    if not curl_bin:
        raise ValueError(f"TLS verification failed ({ssl_error}); curl.exe not found")
    cur = url
    with tempfile.TemporaryDirectory(prefix="kafstyler-watch-") as tmpdir:
        hdr_path = Path(tmpdir) / "headers.txt"
        body_path = Path(tmpdir) / "body.bin"
        for _ in range(MAX_REDIRECTS + 1):
            cmd = [
                curl_bin, "-sS", "--max-time", "8", "-A", HEADERS["User-Agent"],
                "-D", str(hdr_path), "-o", str(body_path), "-w", "%{http_code}",
            ]
            for key, value in zip(("If-None-Match", "If-Modified-Since"), prior):
                if value:
                    cmd.extend(["-H", f"{key}: {value}"])
            cmd.append(cur)
            proc = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            if proc.returncode != 0:
                detail = proc.stderr.strip() or f"exit {proc.returncode}"
                raise ValueError(f"TLS fallback curl.exe failed: {detail}")
            status_text = proc.stdout.strip()
            if not status_text.isdigit():
                raise ValueError(f"TLS fallback curl.exe invalid status: {status_text!r}")
            status = int(status_text)
            rsp_headers = _parse_http_headers(
                hdr_path.read_text(encoding="latin-1", errors="replace")
            ) if hdr_path.exists() else {}
            if status in {301, 302, 303, 307, 308}:
                loc = rsp_headers.get("location")
                if not loc:
                    raise ValueError(f"HTTP {status} without Location header")
                next_url = canonical(urljoin(cur, loc))
                if urlsplit(next_url).hostname not in hosts:
                    raise ValueError("redirect outside registered hosts")
                cur = next_url
                continue
            if status == 304:
                if not any(prior):
                    raise ValueError("HTTP 304 without conditional validator")
                return None, *prior, cur
            if status != 200:
                raise ValueError(f"HTTP {status}")
            if body_path.stat().st_size > LIMIT:
                raise ValueError("response exceeds 8 MiB")
            data = _decode(body_path.read_bytes(), rsp_headers.get("content-encoding"))
            return data, rsp_headers.get("etag"), rsp_headers.get("last-modified"), cur
        raise ValueError("too many redirects")


def fetch(url, hosts, prior=(None, None)):
    headers = HEADERS.copy()
    for key, value in zip(("If-None-Match", "If-Modified-Since"), prior):
        if value:
            headers[key] = value
    try:
        with build_opener(Redirects(hosts)).open(Request(url, headers=headers), timeout=8) as rsp:
            data = _decode(rsp.read(LIMIT + 1), rsp.headers.get("Content-Encoding"))
            return data, rsp.headers.get("ETag"), rsp.headers.get("Last-Modified"), rsp.geturl()
    except HTTPError as e:
        if e.code != 304 or not any(prior):
            raise
        return None, *prior, url
    except URLError as e:
        if os.name == "nt" and isinstance(e.reason, ssl.SSLError):
            return _fetch_via_curl(url, hosts, prior, e.reason)
        raise


class Links(HTMLParser):
    def __init__(self, final, prefix, path_regex):
        super().__init__()
        self.final, self.prefix, self.links = final, prefix, []
        self.path_match = re.compile(path_regex) if path_regex else None

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href")
        if tag != "a" or not href:
            return
        try:
            url = canonical(urljoin(self.final, href))
        except ValueError:  # TRUSTED: skip non-HTTPS, mailto, or malformed anchor hrefs during HTML link extraction
            return
        dest = urlsplit(url)
        if (dest.hostname == urlsplit(self.final).hostname and dest.path.startswith(self.prefix)
                and dest.path.rstrip("/") != self.prefix.rstrip("/")
                and (not self.path_match or self.path_match.fullmatch(dest.path))):
            self.links.append(url)


class NoDTD(ElementTree.TreeBuilder):
    """Reject a real DTD declaration; DOCTYPE text inside CDATA or comments is not one."""
    def doctype(self, name, pubid, system):
        raise ValueError("XML DTD declarations are disallowed")


def entries(kind, raw, final, prefix="", path_regex=""):
    found = []
    if kind == "html":
        parser = Links(final, prefix, path_regex)
        parser.feed(raw.decode("utf-8", "replace"))
        found = parser.links
    elif kind in {"github", "github_events"}:
        items = json.loads(raw)
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("not a GitHub collection")
        for item in items:
            if kind == "github":
                if not item.get("draft", False) and item.get("html_url"):
                    found.append(item["html_url"])
                continue
            if item.get("public") is not True:
                continue
            payload = item.get("payload") or {}
            related = payload.get("release") or payload.get("pull_request") or {}
            if related.get("html_url"):
                found.append(related["html_url"])
            elif item.get("type") == "PushEvent":
                repo = (item.get("repo") or {}).get("name", "")
                head = payload.get("head", "")
                if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and re.fullmatch(r"[a-f0-9]{40}", head):
                    found.append(f"https://github.com/{repo}/commit/{head}")
    else:
        root = ElementTree.fromstring(raw, ElementTree.XMLParser(target=NoDTD()))
        if root.tag.rsplit("}", 1)[-1].lower() not in {"rss", "feed", "rdf"}:
            raise ValueError("not an RSS or Atom document")
        items = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] in {"entry", "item"}]
        if not items:
            return ()
        for item in items:
            for link in item:
                if link.tag.rsplit("}", 1)[-1] == "link" and link.get("rel", "alternate") == "alternate":
                    href = link.get("href") or (link.text or "").strip()
                    if href:
                        found.append(urljoin(final, href))
                        break
    urls = {}
    for link in found:
        try:
            dest = urlsplit(link)
            if kind == "feed" and dest.scheme == "http" and dest.hostname == urlsplit(final).hostname:
                link = dest._replace(scheme="https").geturl()
            urls[canonical(link)] = None
        except ValueError:  # TRUSTED: skip non-HTTPS or malformed feed entry links; fails loud if zero valid links remain
            pass
    if not urls and kind != "github_events":
        raise ValueError("no article links found; preserve the previous state")
    return tuple(urls)


class Body(HTMLParser):
    """Extract article/main text without running HTML, scripts, or embedded network loads."""
    def __init__(self):
        super().__init__()
        self.container = ""
        self.hide = ""
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "footer", "aside", "noscript"} and not self.hide:
            self.hide = tag
        if not self.container and tag in {"article", "main"}:
            self.container = tag

    def handle_endtag(self, tag):
        if tag == self.hide:
            self.hide = ""
        if tag == self.container:
            self.container = ""

    def handle_data(self, data):
        if self.container and not self.hide and data.strip():
            self.parts.append(data.strip())


def page_text(raw):
    body = Body()
    body.feed(raw.decode("utf-8", "replace"))
    text = "\n".join(body.parts)
    if len(text) < 100:
        raise ValueError("article/main text too short; no body saved")
    return text


def poll(config, state, capture=False, deliver=None, monitor_only=False):
    sources = []
    for kind, settings in config.items():
        for name, v in settings.items():
            url = canonical(v if isinstance(v, str) else v["url"])
            sources.append((name, kind, url,
                            "" if isinstance(v, str) else v["prefix"],
                            "" if isinstance(v, str) else v.get("path_regex", "")))
    hosts = {urlsplit(s[2]).hostname for s in sources} | {
        "cognition.com", "www.cognition.ai", "www.factory.com", "news.factory.ai", "github.com", "aws.amazon.com",
    }
    with closing(sqlite3.connect(state)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS feeds(url TEXT PRIMARY KEY, etag TEXT, modified TEXT);
            CREATE TABLE IF NOT EXISTS page_revisions(url TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS links(url TEXT PRIMARY KEY, source TEXT NOT NULL,
                observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, fresh INTEGER NOT NULL,
                body TEXT, sha256 TEXT, delivered INTEGER NOT NULL DEFAULT 0);
        """)
        old = {url: (etag, modified) for url, etag, modified in db.execute("SELECT * FROM feeds")}
        revisions = dict(db.execute("SELECT url, sha256 FROM page_revisions"))

        def get(src):
            name, kind, url, prefix, path_regex = src
            try:
                raw, etag, modified, final = fetch(url, hosts, old.get(url, (None, None)))
                if raw is not None and kind == "page":
                    digest = sha256(" ".join(page_text(raw).split()).encode()).hexdigest()
                    return (name, kind, url, (), etag, modified, digest, None)
                return (name, kind, url, None if raw is None else entries(kind, raw, final, prefix, path_regex), etag, modified, None, None)
            except (OSError, TimeoutError, ValueError, ElementTree.ParseError, TypeError) as e:
                return (name, kind, url, None, None, None, None, str(e))

        changes, failures, status = [], [], {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, kind, url, links, etag, modified, digest, err in pool.map(get, sources):
                if err:
                    status[name] = "error"
                    failures.append({"source": name, "reason": err})
                    continue
                if links is None:
                    status[name] = "not_modified"
                    continue
                if kind == "feed" and not links:
                    # No state write: an empty first sight must not seed, or the next fetch would backfill.
                    status[name] = "empty"
                    continue
                fresh = url in old
                status[name] = "checked" if fresh else "seeded"
                if digest and digest != revisions.get(url):
                    changed = url in revisions
                    db.execute("INSERT OR REPLACE INTO page_revisions VALUES (?,?)", (url, digest))
                    db.execute("""
                        INSERT INTO links(url, source, fresh) VALUES (?,?,?)
                        ON CONFLICT(url) DO UPDATE SET source=excluded.source, fresh=excluded.fresh,
                            body=NULL, sha256=NULL, delivered=0, observed_at=CURRENT_TIMESTAMP
                    """, (url, name, int(changed)))
                    if changed:
                        changes.append({"source": name, "url": url, "kind": "revision", "sha256": digest})
                for link in links:
                    cur = db.execute("INSERT OR IGNORE INTO links(url, source, fresh) VALUES(?,?,?)",
                                     (link, name, int(fresh)))
                    if fresh and cur.rowcount:
                        changes.append({"source": name, "url": link})
                if old.get(url) != (etag, modified):
                    db.execute("INSERT OR REPLACE INTO feeds VALUES (?,?,?)", (url, etag, modified))
                db.commit()
        if capture:
            pending = db.execute("SELECT url FROM links WHERE fresh=1 AND body IS NULL "
                                 "ORDER BY observed_at, rowid LIMIT 20").fetchall()
            for (url,) in pending:
                try:
                    own = urlsplit(url).hostname
                    if own not in hosts:
                        raise ValueError("body host is not an approved source")
                    raw, _, _, _ = fetch(url, {own})
                    text = page_text(raw)
                    db.execute("UPDATE links SET body=?, sha256=? WHERE url=?",
                               (text, sha256(text.encode()).hexdigest(), url))
                except (OSError, ValueError, TimeoutError) as e:
                    failures.append({"source": url, "stage": "body", "reason": str(e)})
            db.commit()
        if deliver and not monitor_only:
            pending = [{"url": u, "source": s} for u, s in db.execute(
                "SELECT url, source FROM links WHERE fresh=1 AND delivered=0 AND (?=0 OR body IS NOT NULL) "
                "ORDER BY observed_at, rowid LIMIT 1", (int(capture),))]
            for candidate in pending:
                try:
                    if not deliver(candidate):
                        raise RuntimeError("trusted runner returned nonzero")
                except (OSError, RuntimeError, TimeoutExpired) as e:
                    failures.append({"source": candidate["url"], "stage": "runner", "reason": str(e)})
                    break
                db.execute("UPDATE links SET delivered=1 WHERE url=?", (candidate["url"],))
                db.commit()
        return {"sources": status, "new": changes, "errors": failures}


def default_state_path():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "kafstyler" / "primary-sources.sqlite"
    return Path.home() / ".cache" / "kafstyler" / "primary-sources.sqlite"


def format_precheck(changes):
    label = "item" if len(changes) == 1 else "items"
    lines = [f"# Primary Source Updates ({len(changes)} {label})", ""]
    for item in changes:
        suffix = " (revision)" if item.get("kind") == "revision" else ""
        lines.append(f"- [{item['source']}] {item['url']}{suffix}")
    return "\n".join(lines)


def format_failures(errors):
    label = "failure" if len(errors) == 1 else "failures"
    lines = [f"# Primary Source Failures ({len(errors)} {label})", ""]
    lines.extend(f"- [{err['source']}] {err['reason']}" for err in errors)
    return "\n".join(lines)


def format_empty(names):
    label = "feed" if len(names) == 1 else "feeds"
    lines = [f"# Empty Feeds ({len(names)} {label})", ""]
    lines.extend(f"- [{name}] ok, 0 items" for name in names)
    return "\n".join(lines)


def pending(state):
    with closing(sqlite3.connect(state)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='links'").fetchone():
            return []
        return [{"source": source, "url": url}
                for url, source in db.execute(
                    "SELECT url, source FROM links WHERE fresh=1 AND delivered=0 "
                    "ORDER BY observed_at, rowid")]


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path(__file__).with_name("primary-sources.toml"))
    parser.add_argument("--state", type=Path, default=default_state_path(), help="local SQLite path; never commit it")
    parser.add_argument("--capture-body", action="store_true", help="private local state only")
    parser.add_argument("--monitor-only", action="store_true",
                        help="poll and persist changes without dispatching any model or runner")
    parser.add_argument("--review-pending", action="store_true",
                        help="list locally retained, unacknowledged changes without polling")
    parser.add_argument("--on-candidate", nargs=argparse.REMAINDER, help="trusted local runner; candidate JSON on stdin")
    parser.add_argument(
        "--precheck",
        action="store_true",
        help=("Orca --precheck mode, failures listed on stdout: exit 0 on new items (even with failures), "
              "exit 1 on no new items and no failures, exit 2 on failures without new items or if all sources fail; "
              "with --monitor-only: exit 2 on any failure, else exit 1"),
    )
    args = parser.parse_args(argv)
    if args.monitor_only and args.on_candidate:
        parser.error("--monitor-only cannot be combined with --on-candidate")
    if args.review_pending and (args.monitor_only or args.on_candidate or args.capture_body or args.precheck):
        parser.error("--review-pending cannot be combined with polling or dispatch options")
    if args.review_pending:
        print(json.dumps(pending(args.state), ensure_ascii=False))
        return 0
    with args.sources.open("rb") as f:
        config = tomllib.load(f)
    args.state.parent.mkdir(parents=True, exist_ok=True)
    if args.capture_body:
        args.state.touch(mode=0o600, exist_ok=True)
        if os.name != "nt" and args.state.stat().st_mode & 0o077:
            parser.error("body capture requires a private SQLite file (chmod 600)")

    def deliver(candidate):
        return run(args.on_candidate, input=json.dumps(candidate, ensure_ascii=False), text=True,
                   stdout=sys.stderr, timeout=900).returncode == 0
    result = poll(config, args.state, args.capture_body, deliver if args.on_candidate else None,
                  monitor_only=args.monitor_only)
    all_failed = not result["sources"] or all(s == "error" for s in result["sources"].values())
    if args.precheck:
        deliverable = bool(result["new"]) and not args.monitor_only
        if deliverable:
            print(format_precheck(result["new"]))
        if result["errors"]:
            print(format_failures(result["errors"]))
        empty = [name for name, s in result["sources"].items() if s == "empty"]
        if empty:
            print(format_empty(empty))
        if deliverable:
            return 0
        return 2 if result["errors"] or all_failed else 1
    print(json.dumps(result, ensure_ascii=False))
    return 1 if all_failed else 0


if __name__ == "__main__":
    sys.exit(main())
