#!/usr/bin/env python3
"""Poll opted-in public sources. First sight seeds, never backfills the review queue."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from pathlib import Path
import sqlite3
from subprocess import TimeoutExpired, run
import sys
import tomllib
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

LIMIT = 8 * 1024 * 1024
HEADERS = {"User-Agent": "Kafstyler-Primary-Source-Watch/1.0"}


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


def fetch(url, hosts, prior=(None, None)):
    headers = HEADERS.copy()
    for key, value in zip(("If-None-Match", "If-Modified-Since"), prior):
        if value:
            headers[key] = value
    try:
        with build_opener(Redirects(hosts)).open(Request(url, headers=headers), timeout=8) as rsp:
            data = rsp.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError("response exceeds 8 MiB")
            return data, rsp.headers.get("ETag"), rsp.headers.get("Last-Modified"), rsp.geturl()
    except HTTPError as e:
        if e.code != 304 or not any(prior):
            raise
        return None, *prior, url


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
        except ValueError:
            return
        dest = urlsplit(url)
        if (dest.hostname == urlsplit(self.final).hostname and dest.path.startswith(self.prefix)
                and dest.path.rstrip("/") != self.prefix.rstrip("/")
                and (not self.path_match or self.path_match.fullmatch(dest.path))):
            self.links.append(url)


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
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise ValueError("XML declarations for external or expanded entities are disallowed")
        root = ElementTree.fromstring(raw)
        if root.tag.rsplit("}", 1)[-1].lower() not in {"rss", "feed", "rdf"}:
            raise ValueError("not an RSS or Atom document")
        for item in root.iter():
            if item.tag.rsplit("}", 1)[-1] not in {"entry", "item"}:
                continue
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
        except ValueError:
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


def poll(config, state, capture=False, deliver=None):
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
    with sqlite3.connect(state) as db:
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
                    return (name, url, (), etag, modified, digest, None)
                return (name, url, None if raw is None else entries(kind, raw, final, prefix, path_regex), etag, modified, None, None)
            except (OSError, TimeoutError, ValueError, ElementTree.ParseError, TypeError) as e:
                return (name, url, None, None, None, None, str(e))

        changes, failures, status = [], [], {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, url, links, etag, modified, digest, err in pool.map(get, sources):
                if err:
                    status[name] = "error"
                    failures.append({"source": name, "reason": err})
                    continue
                if links is None:
                    status[name] = "not_modified"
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
        if deliver:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path(__file__).with_name("primary-sources.toml"))
    parser.add_argument("--state", type=Path, required=True, help="local SQLite path; never commit it")
    parser.add_argument("--capture-body", action="store_true", help="private local state only")
    parser.add_argument("--on-candidate", nargs=argparse.REMAINDER, help="trusted local runner; candidate JSON on stdin")
    args = parser.parse_args()
    with args.sources.open("rb") as f:
        config = tomllib.load(f)
    args.state.parent.mkdir(parents=True, exist_ok=True)
    if args.capture_body:
        args.state.touch(mode=0o600, exist_ok=True)
        if args.state.stat().st_mode & 0o077:
            parser.error("body capture requires a private SQLite file (chmod 600)")

    def deliver(candidate):
        return run(args.on_candidate, input=json.dumps(candidate, ensure_ascii=False), text=True,
                   stdout=sys.stderr, timeout=900).returncode == 0
    result = poll(config, args.state, args.capture_body, deliver if args.on_candidate else None)
    print(json.dumps(result, ensure_ascii=False))
    return 1 if not result["sources"] or all(s == "error" for s in result["sources"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
