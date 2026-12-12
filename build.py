#!/usr/bin/env python3
"""Build the AIAC site: src/index.html -> dist/ (stdlib only, zero dependencies).

    python3 build.py            # build dist/ and run every check
    python3 build.py --serve    # build, then serve dist/ at http://127.0.0.1:<port>/

Checks (any failure = exit 1, nothing half-written is left in dist/):
  - the contact CTA placeholder is replaced (CONTACT_HREF below);
  - no external request: every src=/href= URL is on the allowlist;
  - no private or other-organization names in the public page (DENY below);
  - the EN and ES dictionaries (JSON block) have the same keys, none empty, and every
    data-i18n key exists in both.
"""
from __future__ import annotations

import http.server
import json
import re
import shutil
import socketserver
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src" / "index.html"
DIST = ROOT / "dist"

# «Talk to an FDE» target. Placeholder ruled 2026-12-11: a GitHub issue on the site repo.
# Swap for "mailto:<address>" when an address is decided; the page adds subject/title and body.
CONTACT_HREF = "https://github.com/AI-Acceleration/aiac-site/issues/new"

# Paid-services pitch on or off. False while the site runs on Vercel's Hobby plan, whose terms
# allow personal or non-commercial use only (ruled 2026-12-12). True puts back every element
# marked data-commercial, the paid path-finder step and the services copy.
COMMERCIAL = False

# Words that advertise paid work. With COMMERCIAL False none may reach the visible text or the
# EN/ES dictionaries of the built page.
PAID_WORDS = re.compile(
    r"forward deployed|\bFDE\b|net benefit|beneficio neto|per team member|por miembro|"
    r"paid help|ayuda pagada|implementation services|servicios de implementaci|"
    r"\bpric(?:e|ed|es|ing)\b|\bprecio|\bfee\b|\btarifa|\binvoice|\bfactura|"
    r"first paid step|primer paso pago|primer paso de pago", re.I)
PRUNE_PREFIXES = ("services.", "faq.q3.", "contact.i2.", "contact.i3.", "hero.callout",
                  "pf.result.paidLabel", "mail.team.", "mail.fde.", "cta.talkFde")

ALLOW_HOSTS = ("github.com/AI-Acceleration/",)
# Private and other-organization names, stored as truncated SHA-256 of single lowercase
# words so this public file does not spell out what it guards. Generic patterns stay literal.
DENY_HASHES = {"4182f3414326def9","0e7c57457330a53b","da9c4605adbe61c1","4bdbc215d8dc3c57","2efe735918825ed5","be4652cf1c215eb3","2e0a31d7bc76d94f","c6edc7d29a14ebc0"}
DENY = re.compile(r"/Users/|@gmail\.com|satori-05", re.I)


def denied_word(html: str) -> str | None:
    import hashlib
    for word in set(re.findall(r"[a-záéíóúñü0-9]+", html.lower())):
        if hashlib.sha256(word.encode()).hexdigest()[:16] in DENY_HASHES:
            return word
    return None


def fail(msg: str) -> None:
    print(f"build: FAIL — {msg}", file=sys.stderr)
    sys.exit(1)


class _Marked(HTMLParser):
    """Finds the source span of every element that carries data-commercial."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "source", "track", "wbr"}

    def __init__(self, src: str) -> None:
        super().__init__(convert_charrefs=False)
        self.src, self.spans, self.stack = src, [], []
        self.line_starts = [0]
        for i, ch in enumerate(src):
            if ch == "\n":
                self.line_starts.append(i + 1)

    def _off(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        self.stack.append((tag, self._off(), any(k == "data-commercial" for k, _ in attrs)))

    def handle_endtag(self, tag):
        while self.stack:
            t, start, marked = self.stack.pop()
            if t == tag:
                if marked:
                    end = self.src.index(">", self._off()) + 1
                    self.spans.append((start, end))
                return


def strip_commercial(html: str) -> str:
    parser = _Marked(html)
    parser.feed(html)
    spans = sorted(parser.spans)
    outer = [sp for sp in spans if not any(o[0] < sp[0] and sp[1] <= o[1] for o in spans)]
    if len(outer) != html.count("data-commercial"):
        fail(f"data-commercial: {html.count('data-commercial')} marked, {len(outer)} stripped")
    for start, end in reversed(outer):
        html = html[:start] + html[end:]
    return html


def build() -> Path:
    if not SRC.is_file():
        fail(f"missing {SRC}")
    html = SRC.read_text(encoding="utf-8")

    if "CONTACT_HREF_PLACEHOLDER" not in html:
        fail("CONTACT_HREF_PLACEHOLDER not found in src/index.html")
    html = html.replace("CONTACT_HREF_PLACEHOLDER", CONTACT_HREF)
    if re.search(r'href="mailto:', html):
        fail("a hard-coded mailto: link; route it through CONTACT_HREF")

    for url in re.findall(r"""(?:src|href|action)\s*=\s*["'](https?://[^"']+)""", html):
        if not url.startswith(tuple("https://" + h for h in ALLOW_HOSTS)):
            fail(f"external URL not on the allowlist: {url}")
    if re.search(r"@import|url\(\s*['\"]?https?:", html):
        fail("external CSS import or url()")

    nc_re = re.compile(r'<script type="application/json" id="i18n-noncommercial">(.*?)</script>\s*', re.S)
    nc_match = nc_re.search(html)
    if not nc_match:
        fail("i18n-noncommercial JSON block not found")
    nc = json.loads(nc_match.group(1))
    html = html[:nc_match.start()] + html[nc_match.end():]
    if not COMMERCIAL:
        html = strip_commercial(html)
        if "const COMMERCIAL = true;" not in html:
            fail("JS constant COMMERCIAL not found")
        html = html.replace("const COMMERCIAL = true;", "const COMMERCIAL = false;")
        m = re.search(r'(<script type="application/json" id="i18n">)(.*?)(</script>)', html, re.S)
        if not m:
            fail("i18n JSON block not found")
        base = json.loads(m.group(2))
        for lang in ("en", "es"):
            unknown = sorted(set(nc[lang]) - set(base[lang]))
            if unknown:
                fail(f"non-commercial copy has keys the page does not: {lang} {unknown[:6]}")
            base[lang].update(nc[lang])
            for k in list(base[lang]):
                if k.startswith(PRUNE_PREFIXES) or re.match(r"pf\.r\d\.paid$", k):
                    del base[lang][k]
        html = (html[:m.start(2)] + "\n" + json.dumps(base, ensure_ascii=False, indent=1).replace("</", "<\\/")
                + "\n" + html[m.end(2):])
        # The static English text is what shows before the script runs and what crawlers read.
        for key, text in nc["en"].items():
            html = re.sub(r'(data-i18n="' + re.escape(key) + r'"[^>]*>)(.*?)(</)',
                          lambda mm: mm.group(1) + text.replace("&", "&amp;").replace("<", "&lt;") + mm.group(3),
                          html, count=0, flags=re.S)
        safe = nc["en"]["meta.title"].replace("&", "&amp;")
        html = re.sub(r"<title>.*?</title>", "<title>" + safe + "</title>", html, count=1, flags=re.S)
        html = re.sub(r'(<meta name="description" content=")[^"]*(")',
                      lambda mm: mm.group(1) + nc["en"]["meta.description"].replace('"', "&quot;") + mm.group(2),
                      html, count=1)
        visible = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
        visible = re.sub(r"<[^>]+>", " ", visible)
        words = PAID_WORDS.search(visible) or PAID_WORDS.search(json.dumps(base, ensure_ascii=False))
        if words:
            fail(f"paid-services wording left with COMMERCIAL False: {words.group(0)!r}")

    hit = DENY.search(html)
    if hit:
        fail(f"private string in public page: {hit.group(0)!r}")
    word = denied_word(html)
    if word:
        fail(f"private/other-org name in public page: {word!r}")

    m = re.search(r'<script type="application/json" id="i18n">(.*?)</script>', html, re.S)
    if not m:
        fail("i18n JSON block not found")
    try:
        i18n = json.loads(m.group(1))
    except ValueError as e:
        fail(f"i18n JSON does not parse: {e}")
    en, es = i18n.get("en", {}), i18n.get("es", {})
    used = set(re.findall(r'data-i18n(?:-[\w-]+)?="([^"]+)"', html))
    used |= set(re.findall(r'(?:labelKey|t)\(?\s*[:(]\s*"([\w.-]+)"', html)) & (set(en) | set(es))
    missing = sorted((used - set(en)) | (used - set(es)) | (set(en) ^ set(es)))
    if missing:
        fail(f"i18n keys missing in EN or ES: {missing[:12]}")
    empty = sorted(k for k in en if not str(en[k]).strip() or not str(es.get(k, "")).strip())
    if empty:
        fail(f"empty i18n strings: {empty[:12]}")

    tmp = ROOT / "dist.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    (tmp / "index.html").write_text(html, encoding="utf-8")
    (tmp / ".nojekyll").write_text("", encoding="utf-8")
    (tmp / "404.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=./">'
        '<title>AIAC</title><a href="./">AI Acceleration (AIAC)</a>', encoding="utf-8")
    shutil.rmtree(DIST, ignore_errors=True)
    tmp.rename(DIST)
    print(f"build: OK — {DIST}/index.html ({len(html):,} bytes)")
    return DIST


def serve(port: int = 0) -> None:
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(DIST), **k)
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"preview: http://127.0.0.1:{httpd.server_address[1]}/", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    build()
    if "--serve" in sys.argv:
        serve()
