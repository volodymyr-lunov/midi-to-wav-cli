#!/usr/bin/env python3
"""Download solo-piano MIDI files from the Mutopia Project into the MIDI library.

Only pieces whose licence allows commercial use are kept (Public Domain, CC BY,
CC BY-SA). Anything else is skipped and reported.

Output (under --root, default $IVORY_LIBRARY/midi-library):
  midi/<composer>/mutopia-<piece>.mid      one file per piece or movement
  sources/mutopia/listing.json             raw scraped metadata (cache)
The catalog itself is built by build_catalog.py.

Usage: python3 -I mutopia_fetch.py [--root DIR] [--refresh] [--limit N]
"""
import argparse, html, io, json, os, re, sys, time, unicodedata, urllib.request, zipfile

BASE = "https://www.mutopiaproject.org/cgibin/make-table.cgi"
UA = "midi-library-fetcher/1.0 (personal archive; python urllib)"
DELAY = 1.0  # seconds between requests, be polite

ALLOWED = ("publicdomain", "ccasa", "cca")  # legal.html anchors: PD, CC BY-SA, CC BY


def get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            time.sleep(DELAY)
            return data if binary else data.decode("utf-8", "replace")
        except Exception as e:  # network hiccup: retry with backoff
            if attempt == 2 or getattr(e, "code", None) == 404:
                raise
            print(f"  retry {url}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))


def strip(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def parse_page(page):
    """Each piece is one inner <table class="table-bordered result-table">."""
    out = []
    for block in re.findall(r'<table class="table-bordered result-table">(.*?)</table>', page, re.S):
        cells = re.findall(r"<td>(.*?)</td>", block, re.S)
        if len(cells) < 12:
            continue
        lic = re.search(r'legal\.html#([a-z0-9-]+)">([^<]*)', block)
        info = re.search(r"piece-info\.cgi\?id=(\d+)", block)
        mids = re.findall(r'href="(https://www\.mutopiaproject\.org/ftp/[^"]+?(?:\.mid|-mids\.zip))"', block)
        ftp = re.search(r'href="(https://www\.mutopiaproject\.org/ftp/[^"]+/)">Appropriate FTP', block)
        out.append({
            "title": strip(cells[0]),
            "composer": re.sub(r"^by\s+", "", strip(cells[1])),
            "opus": strip(cells[2]).replace("\xa0", ""),
            "lyricist": strip(cells[3]).replace("\xa0", ""),
            "instruments": re.sub(r"^for\s+", "", strip(cells[4])),
            "style": strip(cells[6]),
            "edition": strip(cells[8]),
            "license_key": lic.group(1) if lic else "",
            "license": html.unescape(lic.group(2)).strip() if lic else "",
            "id": int(info.group(1)) if info else None,
            "date": strip(cells[10]),
            "midi_urls": mids,
            "ftp": ftp.group(1) if ftp else "",
        })
    return out


def scrape(refresh, cache):
    if os.path.exists(cache) and not refresh:
        return json.load(open(cache))
    pieces, start = [], 0
    while True:
        url = f"{BASE}?startat={start}&Instrument=Piano&solo=1"
        rows = parse_page(get(url))
        print(f"listing startat={start}: {len(rows)} pieces")
        if not rows:
            break
        pieces += rows
        start += 10
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    json.dump(pieces, open(cache, "w"), ensure_ascii=False, indent=1)
    return pieces


def ascii_slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def composer_slug(name, ftp_key):
    """'F. F. Chopin (1810–1849)' -> 'chopin'. The Mutopia ftp key (ChopinFF) disambiguates families."""
    base = re.sub(r"\s*\(.*\)\s*$", "", name).strip()
    special = {"BachJS": "bach", "BachCPE": "bach-cpe", "BachWF": "bach-wf", "BachJC": "bach-jc",
               "MozartWA": "mozart", "MozartL": "mozart-leopold", "Traditional": "traditional",
               "Anonymous": "anonymous", "ScarlattiD": "scarlatti", "TchaikovskyPI": "tchaikovsky",
               "RachmaninoffS": "rachmaninoff", "MussorgskyM": "mussorgsky", "StraussJJ": "strauss",
               "Mendelssohn-BartholdyF": "mendelssohn", "GobbaertsL": "gobbaerts", "MuellerAE": "muller"}
    if ftp_key in special:
        return special[ftp_key]
    return ascii_slug(base.split()[-1]) if base else ascii_slug(ftp_key)


def is_solo_piano(p):
    return p["instruments"].strip().lower() == "piano"


def fetch_piece(p, dest):
    """Download one piece's MIDI file(s) into dest; returns the file names."""
    files = []
    for url in p["midi_urls"]:
        if url.endswith("-mids.zip"):
            done = [f for f in os.listdir(dest) if f.startswith(f"mutopia-{p['id']}-")]
            if done:
                files += done
                continue
            z = zipfile.ZipFile(io.BytesIO(get(url, binary=True)))
            for m in sorted(z.namelist()):
                if not m.lower().endswith((".mid", ".midi")):
                    continue
                name = f"mutopia-{p['id']}-{ascii_slug(os.path.splitext(os.path.basename(m))[0])}.mid"
                with open(os.path.join(dest, name), "wb") as f:
                    f.write(z.read(m))
                files.append(name)
        else:
            name = f"mutopia-{p['id']}-{ascii_slug(os.path.splitext(os.path.basename(url))[0])}.mid"
            path = os.path.join(dest, name)
            if not os.path.exists(path):
                data = get(url, binary=True)  # fetch first: no empty file on failure
                with open(path, "wb") as f:
                    f.write(data)
            files.append(name)
    return files


def fetch_maintainers(pieces, cache):
    """CC BY / BY-SA require crediting the typesetter: read 'Maintainer' from each piece-info page (cached)."""
    known = json.load(open(cache)) if os.path.exists(cache) else {}
    todo = [p for p in pieces if p["license_key"] in ("cca", "ccasa") and str(p["id"]) not in known]
    for n, p in enumerate(todo):
        try:
            page = get(f"https://www.mutopiaproject.org/cgibin/piece-info.cgi?id={p['id']}")
            m = re.search(r"<b>Maintainer:</b>\s*(.*?)</td>", page, re.S)
            known[str(p["id"])] = strip(m.group(1)) if m else ""
        except Exception as e:
            print(f"  maintainer lookup failed for {p['id']}: {e}", file=sys.stderr)
        if n % 25 == 0:
            print(f"maintainers {n}/{len(todo)}")
    json.dump(known, open(cache, "w"), ensure_ascii=False, indent=1)
    return known


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(os.environ.get("IVORY_LIBRARY", "."), "midi-library"))
    ap.add_argument("--refresh", action="store_true", help="re-scrape the listing")
    ap.add_argument("--limit", type=int, default=0, help="download at most N pieces (testing)")
    a = ap.parse_args()

    cache = os.path.join(a.root, "sources", "mutopia", "listing.json")
    pieces = scrape(a.refresh, cache)
    solo = [p for p in pieces if is_solo_piano(p)]
    ok = [p for p in solo if p["license_key"] in ALLOWED]
    skipped = [p for p in solo if p["license_key"] not in ALLOWED]
    print(f"{len(pieces)} listed, {len(solo)} solo piano, {len(ok)} commercial-OK, {len(skipped)} skipped by licence")
    for p in skipped:
        print(f"  skip ({p['license'] or 'no licence'}): {p['composer']} - {p['title']}")

    maint = fetch_maintainers(ok, os.path.join(a.root, "sources", "mutopia", "maintainers.json"))
    for p in ok:
        p["maintainer"] = maint.get(str(p["id"]), "")
    manifest, failed = [], []  # one manifest entry per downloaded MIDI file
    for n, p in enumerate(ok):
        if a.limit and n >= a.limit:
            break
        key = p["ftp"].split("/ftp/")[1].split("/")[0] if p["ftp"] else ""
        cslug = composer_slug(p["composer"], key)
        dest = os.path.join(a.root, "midi", cslug)
        os.makedirs(dest, exist_ok=True)
        files = []
        try:
            files = fetch_piece(p, dest)
        except Exception as e:
            failed.append(f"{p['composer']} - {p['title']}: {e}")
            print(f"[{n+1}/{len(ok)}] FAILED {cslug}: {p['title']}: {e}")
            continue
        for name in files:
            manifest.append({**p, "composer_slug": cslug, "file": f"midi/{cslug}/{name}"})
        print(f"[{n+1}/{len(ok)}] {cslug}: {p['title']} ({len(files)} file(s))")

    json.dump(manifest, open(os.path.join(a.root, "sources", "mutopia", "manifest.json"), "w"),
              ensure_ascii=False, indent=1)
    print(f"done: {len(manifest)} MIDI files, {len(failed)} pieces failed")
    for f in failed:
        print(f"  failed: {f}")


if __name__ == "__main__":
    main()
