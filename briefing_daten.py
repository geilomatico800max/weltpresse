# -*- coding: utf-8 -*-
"""
Rohmaterial für das Morgen-Briefing.
- Hält ein Archiv aller Meldungen der letzten 36 Stunden (die Feeds selbst zeigen nur die neuesten).
- Bündelt Meldungen, über die mehrere Sender berichten, zu Themen und sortiert sie nach Reichweite
  (Anzahl Länder und Sender).
- Schreibt eine kompakte Datei briefing-input.json, aus der Claude das Briefing schreibt.
"""
import json, os, re, time

STOP = set(("der die das und oder aber nicht nach über unter gegen beim einer eines einem einen ihre seine sich auch "
            "noch mehr wird werden wurde worden sind sein soll will kann muss vor seit wegen durch ohne zwischen bei "
            "mit von vom zum zur aus auf für ist hat haben neue neuer neues erste ersten zwei drei jahr jahre jahren "
            "heute gestern morgen woche tage tagen live ticker news video update the and for with from that this will "
            "after over into about amid says said than more what when have been their they your are was were has who "
            "how why new latest report reports nach liveblog newsblog").split())
ARCHIV_STUNDEN = 36
FENSTER_STUNDEN = 26


def toks(it):
    t = it.get("de") or it.get("title") or ""
    out = set()
    for w in re.split(r"[^\w]+", t):
        if not w:
            continue
        if re.fullmatch(r"[A-ZÄÖÜ]{2,4}", w):
            out.add(w.lower())
            continue
        l = w.lower()
        if len(l) < 4 or l in STOP or l.isdigit():
            continue
        out.add(l[:6])
    return out if len(out) >= 2 else None


def update_archive(path, items):
    now = time.time()
    try:
        with open(path, encoding="utf-8") as f:
            arch = json.load(f)
    except Exception:
        arch = {}
    for it in items:
        old = arch.get(it["id"], {})
        rec = dict(it)
        rec["seen"] = old.get("seen", now)
        if not rec.get("de") and old.get("de"):
            rec["de"] = old["de"]
        if not rec.get("deDesc") and old.get("deDesc"):
            rec["deDesc"] = old["deDesc"]
        arch[it["id"]] = rec
    cutoff = now - ARCHIV_STUNDEN * 3600
    arch = {k: v for k, v in arch.items() if (v.get("ts") or v.get("seen", now)) >= cutoff}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(arch, f, ensure_ascii=False)
    return list(arch.values())


def cluster(items):
    """Greedy-Bündelung mit invertiertem Index (wie der Themen-Vergleich der Website)."""
    pool = [(it, toks(it)) for it in items]
    pool = [p for p in pool if p[1]]
    pool.sort(key=lambda p: p[0].get("ts") or 0, reverse=True)
    clusters, index = [], {}
    for it, t in pool:
        cand = set()
        for w in t:
            cand.update(index.get(w, ()))
        best, bs = None, 0
        for ci in cand:
            c = clusters[ci]
            if len(c) >= 40:
                continue
            for _, mt in c:
                o = len(t & mt)
                r = o / min(len(t), len(mt))
                if o >= 2 and r >= 0.4 and r > bs:
                    bs, best = r, ci
        if best is None:
            clusters.append([(it, t)])
            best = len(clusters) - 1
        else:
            clusters[best].append((it, t))
        for w in t:
            index.setdefault(w, set()).add(best)
    return [[it for it, _ in c] for c in clusters]


def build_input(items, sources, out_path):
    src = {s["id"]: s for s in sources}
    now = time.time()
    window = [it for it in items if (it.get("ts") or it.get("seen", 0)) >= now - FENSTER_STUNDEN * 3600 and it["src"] in src]
    groups = []
    for c in cluster(window):
        srcs = {it["src"] for it in c}
        lands = {src[s]["land"] for s in srcs}
        if len(srcs) < 2:
            continue
        groups.append((len(lands), len(srcs), max(it.get("ts") or 0 for it in c), c))
    groups.sort(key=lambda g: (g[0], g[1], g[2]), reverse=True)

    def entry(it, teaser):
        s = src[it["src"]]
        e = {"sender": s["name"], "land": s["land"], "titel": it.get("de") or it["title"], "url": it["url"]}
        if s["lang"] != "de":
            e["original"] = it["title"]
        if s.get("note"):
            e["hinweis"] = s["note"]
        if teaser:
            d = it.get("deDesc") or it.get("desc") or ""
            if d:
                e["teaser"] = d[:240]
        return e

    themen, used = [], set()
    for lands, nsrc, ts, c in groups[:25]:
        seen_src, rows = set(), []
        for it in sorted(c, key=lambda i: (src[i["src"]]["lang"] != "de", -(i.get("ts") or 0))):
            if it["src"] in seen_src:
                continue
            seen_src.add(it["src"])
            rows.append(entry(it, len(rows) < 4))
            used.add(it["id"])
            if len(rows) >= 14:
                break
        themen.append({"laender": lands, "sender": nsrc, "zuletzt": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts)), "meldungen": rows})

    # Deutschland-Meldungen, die nicht in den großen Themen stecken
    de_ids = [s for s in ("tagesschau", "zdf", "spiegel", "ntv", "dw") if s in src]
    national = [it for it in window if it["src"] in de_ids and it["id"] not in used]
    national.sort(key=lambda i: i.get("ts") or 0, reverse=True)
    weitere = [entry(it, True) for it in national[:35]]

    data = {
        "erstellt": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now)),
        "zeitraum_stunden": FENSTER_STUNDEN,
        "meldungen_gesamt": len(window),
        "quellen": len({it["src"] for it in window}),
        "themen": themen,
        "deutschland_weitere": weitere,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("Briefing-Daten: %d Meldungen im Zeitfenster, %d Themen" % (len(window), len(themen)))
    return data
