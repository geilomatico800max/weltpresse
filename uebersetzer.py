# -*- coding: utf-8 -*-
"""
Übersetzt Überschriften beim Feed-Abruf ins Deutsche, mit freien Argos-Translate-Modellen.
Diese Open-Source-Modelle laufen lokal mit CTranslate2: kein Konto, kein Schlüssel, keine Kosten.
Fertige Übersetzungen werden zwischengespeichert, damit nur neue Überschriften übersetzt werden.
"""
import hashlib, io, json, os, re, time, urllib.request, zipfile
from datetime import date, timedelta

INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
UA = {"User-Agent": "Weltpresse/1.0"}


def _get(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


class Argos:
    def __init__(self, model_dir):
        import ctranslate2, sentencepiece  # noqa: F401  (Fehler hier = Pakete fehlen)
        self.ct2, self.spm = ctranslate2, sentencepiece
        self.dir = model_dir
        os.makedirs(self.dir, exist_ok=True)
        self.index = None
        self.loaded = {}

    def _index(self):
        if self.index is None:
            p = os.path.join(self.dir, "index.json")
            try:
                self.index = json.loads(_get(INDEX_URL, 30).decode("utf-8"))
                with open(p, "w") as f:
                    json.dump(self.index, f)
            except Exception:
                with open(p) as f:
                    self.index = json.load(f)
        return self.index

    def has_pair(self, src, tgt):
        return any(e.get("from_code") == src and e.get("to_code") == tgt for e in self._index())

    def _install(self, src, tgt):
        """Installiert das Modell. Bevorzugt Versionen mit SentencePiece (zuverlässiger als BPE)."""
        marker = os.path.join(self.dir, "%s_%s.choice" % (src, tgt))
        if os.path.exists(marker):
            with open(marker) as f:
                d = f.read().strip()
            if os.path.isdir(d):
                return d
        cands = [e for e in self._index() if e.get("from_code") == src and e.get("to_code") == tgt]
        if not cands:
            raise RuntimeError("kein Modell %s→%s" % (src, tgt))
        cands.sort(key=lambda e: [int(x) for x in re.findall(r"\d+", e.get("package_version", "0"))], reverse=True)
        fallback, last = None, None
        for c in cands:
            target = os.path.join(self.dir, "%s_%s_v%s" % (src, tgt, c.get("package_version", "0")))
            if not (os.path.isdir(target) and os.listdir(target)):
                ok = False
                for link in c.get("links", []):
                    try:
                        zipfile.ZipFile(io.BytesIO(_get(link, 600))).extractall(target)
                        ok = True
                        break
                    except Exception as e:
                        last = e
                if not ok:
                    continue
            names = [f.lower() for _, _, fs in os.walk(target) for f in fs]
            if any((n.endswith(".model") or n.endswith(".spm")) and n != "bpe.model" for n in names):
                with open(marker, "w") as f:
                    f.write(target)
                return target
            fallback = fallback or target
        if fallback:
            with open(marker, "w") as f:
                f.write(fallback)
            return fallback
        raise RuntimeError("Download %s→%s fehlgeschlagen: %s" % (src, tgt, last))

    def _load(self, src, tgt):
        key = (src, tgt)
        if key in self.loaded:
            return self.loaded[key]
        root = self._install(src, tgt)
        model_dir = spm_src = spm_tgt = bpe = None
        for d, dirs, files in os.walk(root):
            if "model.bin" in files and model_dir is None:
                model_dir = d
            for f in files:
                p = os.path.join(d, f)
                low = f.lower()
                if low == "bpe.model":
                    bpe = p
                elif low.endswith(".model") or low.endswith(".spm"):
                    if "target" in low or "tgt" in low:
                        spm_tgt = p
                    elif "source" in low or "src" in low:
                        spm_src = p
                    elif spm_src is None:
                        spm_src = p
        if not model_dir or not (spm_src or bpe):
            raise RuntimeError("Modell %s→%s unvollständig" % key)
        tr = self.ct2.Translator(model_dir, device="cpu", compute_type="int8",
                                 inter_threads=1, intra_threads=os.cpu_count() or 2)
        if spm_src:
            s_src = self.spm.SentencePieceProcessor(model_file=spm_src)
            s_tgt = self.spm.SentencePieceProcessor(model_file=spm_tgt or spm_src)
            enc = lambda t: s_src.encode(t, out_type=str)
            dec = lambda toks: s_tgt.decode(toks)
        else:
            # ältere Argos-Modelle: Moses-Tokenisierung + BPE (subword-nmt)
            from sacremoses import MosesTokenizer, MosesDetokenizer
            from subword_nmt.apply_bpe import BPE
            with open(bpe, encoding="utf-8") as f:
                codes = BPE(f)
            mt, md = MosesTokenizer(lang=src), MosesDetokenizer(lang=tgt)
            enc = lambda t: codes.segment_tokens(mt.tokenize(t, escape=False))
            dec = lambda toks: md.detokenize(" ".join(toks).replace("@@ ", "").replace("@@", "").split())
        self.loaded[key] = (tr, enc, dec)
        return self.loaded[key]

    def _pair(self, texts, src, tgt):
        tr, enc, dec = self._load(src, tgt)
        out = []
        for i in range(0, len(texts), 32):
            chunk = texts[i:i + 32]
            toks = [enc(t) for t in chunk]
            mx = min(256, 3 * max(len(t) for t in toks) + 10)
            res = tr.translate_batch(toks, beam_size=3, max_decoding_length=mx, replace_unknowns=True,
                                     repetition_penalty=1.15, no_repeat_ngram_size=4)
            out += [dec(r.hypotheses[0]).strip() for r in res]
        return out

    def translate(self, texts, src, tgt="de"):
        if not texts:
            return []
        if self.has_pair(src, tgt):
            return self._pair(texts, src, tgt)
        mid = self._pair(texts, src, "en") if src != "en" else texts   # über Englisch
        return self._pair(mid, "en", tgt)


REPEAT_RE = re.compile(r"(.{3,}?)\1{3,}")
MODEL_TAG = {"es": "2", "id": "2"}   # erhöhen, wenn ein Modell getauscht wird -> alte Übersetzungen verwerfen


def plausible(src, out):
    """Verwirft offensichtlich kaputte Übersetzungen (Endlosschleifen, viel zu lang, leer)."""
    if not out or len(out) < 2:
        return False
    if len(out) > 3 * len(src) + 40:
        return False
    if REPEAT_RE.search(out.replace(" ", "")):
        return False
    return True


def _clean(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:1].upper() + s[1:] if s else s


def translate_payload(payload, sources, cache_path, model_dir, budget_s=420, log=print):
    """Ergänzt items um 'de' (Überschrift) und bei Nicht-Englisch auch 'deDesc' (Teaser)."""
    t0 = time.time()
    lang = {s["id"]: s["lang"] for s in sources}
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    today = date.today().isoformat()
    key = lambda l, t: l + MODEL_TAG.get(l, "") + "|" + hashlib.sha1(t.encode("utf-8")).hexdigest()[:16]

    # Aufgaben: 1. nicht-englische Überschriften, 2. deren Teaser, 3. englische Überschriften (für Suche/Themen)
    jobs = {1: {}, 2: {}, 3: {}}
    hits = 0
    for it in payload["items"]:
        l = lang.get(it["src"], "de")
        if l == "de":
            continue
        fields = [("title", "de", 1 if l != "en" else 3)]
        if l != "en" and it.get("desc"):
            fields.append(("desc", "deDesc", 2))
        for fsrc, fdst, prio in fields:
            k = key(l, it[fsrc])
            if k in cache and cache[k].get("t") and plausible(it[fsrc], cache[k]["t"]):
                it[fdst] = cache[k]["t"]
                cache[k]["u"] = today
                hits += 1
            else:
                jobs[prio].setdefault(l, []).append((it, fsrc, fdst, k))

    eng = None
    done = errors = rejected = 0
    for prio in (1, 2, 3):
        for l, lst in jobs[prio].items():
            if time.time() - t0 > budget_s:
                break
            try:
                if eng is None:
                    eng = Argos(model_dir)
                texts = list(dict.fromkeys(it[f] for it, f, _, _ in lst))
                res = {}
                for i in range(0, len(texts), 64):
                    if time.time() - t0 > budget_s:
                        break
                    part = texts[i:i + 64]
                    for a, b in zip(part, eng.translate(part, l)):
                        res[a] = _clean(b)
                for it, fsrc, fdst, k in lst:
                    v = res.get(it[fsrc])
                    if v and not plausible(it[fsrc], v):
                        rejected += 1
                        v = None
                    if v:
                        it[fdst] = v
                        cache[k] = {"t": v, "u": today}
                        done += 1
            except Exception as e:
                errors += 1
                log("Übersetzung %s nicht möglich: %s" % (l, e))

    cutoff = (date.today() - timedelta(days=10)).isoformat()
    cache = {k: v for k, v in cache.items() if v.get("u", today) >= cutoff}
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    open_jobs = sum(len(v) for p in jobs.values() for v in p.values()) - done
    log("Übersetzung: %d neu, %d aus Zwischenspeicher, %d offen, %d verworfen, %.0f s" % (done, hits, max(0, open_jobs), rejected, time.time() - t0))
    # Stichprobe je Sprache fürs Protokoll
    shown = {}
    for it in payload["items"]:
        l = lang.get(it["src"], "de")
        if l in ("de", "en") or shown.get(l, 0) >= 3:
            continue
        shown[l] = shown.get(l, 0) + 1
        log("  [%s] %s  →  %s" % (l, it["title"][:90], (it.get("de") or "(Original)")[:90]))
    return {"neu": done, "cache": hits, "offen": max(0, open_jobs), "fehler": errors}
