#!/usr/bin/env python3
"""Build the MIDI library catalog: one CSV row per MIDI file, with licence and render status.

Sources:
  piano-midi.de  - MIDIs already in $IVORY_LIBRARY/<folder>/*.mid are COPIED into midi/<composer>/pmd-*.mid
                   (originals stay where they are: the video pipeline depends on them and their wav/ folders)
  mutopia        - written by mutopia_fetch.py (sources/mutopia/manifest.json)

Output: <root>/catalog.csv  (paths relative to <root>; 'wav' relative to $IVORY_LIBRARY)

Usage: python3 -I build_catalog.py [--root DIR]
"""
import argparse, csv, json, os, re, shutil, struct, sys

LIB = os.environ.get("IVORY_LIBRARY") or sys.exit("IVORY_LIBRARY is not set (load it from Ivory Hours' tools/env.sh)")

# existing piano-midi.de folder -> (composer slug, display name)
PMD_FOLDERS = {
    "albeniz": ("albeniz", "Isaac Albéniz"), "bach": ("bach", "Johann Sebastian Bach"),
    "balakir": ("balakirev", "Mily Balakirev"), "beeth": ("beethoven", "Ludwig van Beethoven"),
    "borodin": ("borodin", "Alexander Borodin"), "brahms": ("brahms", "Johannes Brahms"),
    "burgm": ("burgmuller", "Friedrich Burgmüller"), "chopin": ("chopin", "Frédéric Chopin"),
    "Clementi": ("clementi", "Muzio Clementi"), "debussy": ("debussy", "Claude Debussy"),
    "Godowsky": ("godowsky", "Leopold Godowsky"), "granados": ("granados", "Enrique Granados"),
    "grieg": ("grieg", "Edvard Grieg"), "haydn": ("haydn", "Joseph Haydn"),
    "liszt": ("liszt", "Franz Liszt"), "mendelssohn": ("mendelssohn", "Felix Mendelssohn"),
    "Moszkowski": ("moszkowski", "Moritz Moszkowski"), "mozart": ("mozart", "Wolfgang Amadeus Mozart"),
    "muss": ("mussorgsky", "Modest Mussorgsky"), "Rachmaninov": ("rachmaninoff", "Sergei Rachmaninoff"),
    "Ravel": ("ravel", "Maurice Ravel"), "schubert": ("schubert", "Franz Schubert"),
    "schumann": ("schumann", "Robert Schumann"), "Sinding": ("sinding", "Christian Sinding"),
    "tschai": ("tchaikovsky", "Pyotr Ilyich Tchaikovsky"),
}

LICENSES = {
    "pmd": ("CC BY-SA 3.0 DE", "https://creativecommons.org/licenses/by-sa/3.0/de/",
            "Performances rendered from MIDI sequences by Bernd Krueger (piano-midi.de), licensed CC BY-SA 3.0 DE"),
    "publicdomain": ("Public Domain", "https://www.mutopiaproject.org/legal.html#publicdomain", ""),
    "cca": ("CC BY", "https://www.mutopiaproject.org/legal.html#cca",
            "MIDI from the Mutopia Project (mutopiaproject.org), typeset by {maintainer}, licensed {license}"),
    "ccasa": ("CC BY-SA", "https://www.mutopiaproject.org/legal.html#ccasa",
              "MIDI from the Mutopia Project (mutopiaproject.org), typeset by {maintainer}, licensed {license}"),
}

# Pieces the growth strategy says sell a video by name (02_growth_strategy.md, "Library expansion")
PRIORITY = [
    (r"clair|deb_clai", "Clair de lune"),
    (r"gymnop", "Gymnopedie"),
    (r"op\.?\s*9\b.*(no\.?|nr\.?)\s*2|op9.?n?2\b|nocturne.*e.?flat", "Nocturne Op. 9 No. 2"),
    (r"op\.?\s*64.*(no\.?|nr\.?)\s*2|op64.?2", "Waltz Op. 64 No. 2"),
    (r"canon", "Canon in D"),
]

COLUMNS = ["id", "composer_slug", "composer", "title", "opus", "style", "source", "expressive",
           "license", "license_url", "attribution", "duration_s", "priority", "file", "wav",
           "source_url", "info_url"]


def midi_duration(path):
    """Length in seconds of a standard MIDI file, honouring tempo changes. None if unparseable."""
    try:
        data = open(path, "rb").read()
        if data[:4] != b"MThd":
            return None
        _, ntrk, div = struct.unpack(">HHH", data[8:14])
        if div & 0x8000:
            return None  # SMPTE timing: rare, skip
        pos, events, end_tick = 14, [], 0  # events: (tick, tempo)
        for _ in range(ntrk):
            if data[pos:pos + 4] != b"MTrk":
                break
            ln = struct.unpack(">I", data[pos + 4:pos + 8])[0]
            p, end, tick, status = pos + 8, pos + 8 + ln, 0, 0
            while p < end:
                delta = 0
                while True:
                    b = data[p]; p += 1
                    delta = (delta << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                tick += delta
                b = data[p]
                if b & 0x80:
                    status = b; p += 1
                if status == 0xFF:
                    typ = data[p]; p += 1
                    l = 0
                    while True:
                        c = data[p]; p += 1
                        l = (l << 7) | (c & 0x7F)
                        if not c & 0x80:
                            break
                    if typ == 0x51:
                        events.append((tick, int.from_bytes(data[p:p + 3], "big")))
                    p += l
                elif status in (0xF0, 0xF7):
                    l = 0
                    while True:
                        c = data[p]; p += 1
                        l = (l << 7) | (c & 0x7F)
                        if not c & 0x80:
                            break
                    p += l
                else:
                    if (status & 0xF0) in (0x80, 0x90):  # note on/off: the music ends at the last one
                        end_tick = max(end_tick, tick)
                    p += 1 if (status & 0xF0) in (0xC0, 0xD0) else 2
            pos = end
        events.sort()
        secs, last_tick, tempo = 0.0, 0, 500000
        for t, tp in events:
            if t > end_tick:
                break
            secs += (t - last_tick) * tempo / 1e6 / div
            last_tick, tempo = t, tp
        return round(secs + (end_tick - last_tick) * tempo / 1e6 / div)
    except Exception:
        return None


# Beethoven and Mozart WAVs were renamed after rendering, so "<midi> - <title>.wav" matching fails.
# MIDI base-name prefix -> keyword in the WAV name; the movement comes from the trailing _<n>.
RENAMED = {
    "beeth": [("appass", "Appassionata"), ("beethoven_hammerklavier", "Hammerklavier"),
              ("beethoven_les_adieux", "Les Adieux"), ("beethoven_opus10", "Op. 10 No. 1"),
              ("beethoven_opus22", "Op. 22"), ("beethoven_opus90", "Op. 90"), ("elise", "Für Elise"),
              ("mond", "Moonlight"), ("pathetique", "Pathétique"), ("waldstein", "Waldstein")],
    "mozart": [("mz_311", "No. 8,"), ("mz_330", "KV 330"), ("mz_331", "KV 331"), ("mz_332", "KV 332"),
               ("mz_333", "KV 333"), ("mz_545", "KV 545"), ("mz_570", "KV 570")],
}
UNRENDERED_TITLES = {"deb_clai": "Clair de lune from Suite bergamasque",
                     "deb_pass": "Passepied from Suite bergamasque", "br_im6": "Intermezzo Op. 116 No. 6"}
ORD = {"1": "1st", "2": "2nd", "3": "3rd", "4": "4th"}


def renamed_wav(folder, base, wavs):
    for prefix, key in RENAMED.get(folder, []):
        if base.lower().startswith(prefix):
            m = re.search(r"_(\d)$", base)
            hits = [w for w in wavs if key in w and (not m or f"{ORD[m.group(1)]} Movement" in w)]
            return hits[0] if len(hits) == 1 else ""
    return ""


def priority_of(text):
    t = text.lower()
    return next((name for rx, name in PRIORITY if re.search(rx, t)), "")


def pmd_rows(root):
    rows = []
    for folder, (slug, composer) in sorted(PMD_FOLDERS.items()):
        src = os.path.join(LIB, folder)
        if not os.path.isdir(src):
            continue
        wavs = os.listdir(os.path.join(src, "wav")) if os.path.isdir(os.path.join(src, "wav")) else []
        for f in sorted(os.listdir(src)):
            if not f.lower().endswith(".mid"):
                continue
            base = os.path.splitext(f)[0]
            name = f"pmd-{base.lower()}.mid"
            dest_dir = os.path.join(root, "midi", slug)
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, name)
            if not os.path.exists(dest):
                shutil.copy2(os.path.join(src, f), dest)
            wav = next((w for w in wavs if w.lower().startswith(base.lower() + " - ")), "")
            if wav:
                title = re.sub(r"^.*? - ", "", os.path.splitext(wav)[0])
            else:
                wav = renamed_wav(folder, base, wavs)
                title = os.path.splitext(wav)[0] if wav else base
            lic, url, attr = LICENSES["pmd"]
            rows.append({
                "id": f"pmd:{slug}/{base.lower()}", "composer_slug": slug, "composer": composer,
                "title": UNRENDERED_TITLES.get(base.lower(), title.replace("_", " ").strip()), "opus": "", "style": "", "source": "piano-midi.de",
                "expressive": "yes", "license": lic, "license_url": url, "attribution": attr,
                "duration_s": midi_duration(dest), "priority": priority_of(f"{base} {title}"),
                "file": f"midi/{slug}/{name}", "wav": f"{folder}/wav/{wav}" if wav else "",
                "source_url": "http://www.piano-midi.de/", "info_url": "",
            })
    return rows


def mutopia_rows(root):
    path = os.path.join(root, "sources", "mutopia", "manifest.json")
    if not os.path.exists(path):
        return []
    rows = []
    for m in json.load(open(path)):
        lic, url, attr = LICENSES[m["license_key"]]
        full = m["license"] or lic
        composer = re.sub(r"\s*\(.*\)\s*$", "", m["composer"]).strip()
        movement = os.path.splitext(os.path.basename(m["file"]))[0].split("-", 2)[-1]
        rows.append({
            "id": f"mutopia:{m['id']}/{movement}", "composer_slug": m["composer_slug"], "composer": composer,
            "title": m["title"], "opus": m["opus"], "style": m["style"], "source": "mutopia",
            "expressive": "no", "license": full, "license_url": url,
            "attribution": attr.format(maintainer=m.get("maintainer") or "a Mutopia contributor", license=full),
            "duration_s": midi_duration(os.path.join(root, m["file"])),
            "priority": priority_of(f"{m['title']} {m['opus']} {movement}"),
            "file": m["file"], "wav": "", "source_url": m["ftp"],
            "info_url": f"https://www.mutopiaproject.org/cgibin/piece-info.cgi?id={m['id']}",
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(LIB, "midi-library"))
    a = ap.parse_args()
    rows = pmd_rows(a.root) + mutopia_rows(a.root)
    rows.sort(key=lambda r: (r["composer_slug"], r["source"] != "piano-midi.de", r["title"], r["file"]))
    with open(os.path.join(a.root, "catalog.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    by_src = {}
    for r in rows:
        by_src[r["source"]] = by_src.get(r["source"], 0) + 1
    print(f"catalog.csv: {len(rows)} MIDI files {by_src}")
    print(f"  rendered: {sum(1 for r in rows if r['wav'])}, not rendered: {sum(1 for r in rows if not r['wav'])}")
    print(f"  no duration (unparseable): {sum(1 for r in rows if r['duration_s'] is None)}")
    for r in rows:
        if r["priority"]:
            print(f"  priority [{r['priority']}] {r['source']}: {r['title']} -> {r['file']} wav={r['wav'] or '-'}")


if __name__ == "__main__":
    main()
