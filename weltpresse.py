#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Weltpresse – persönlicher Nachrichten-Reader
Holt die RSS-Feeds von rund 60 Nachrichtenquellen (G20 + Wunschsender),
stellt sie unter http://localhost:8765 bereit und öffnet die Seite im Browser.
Nur Python-Standardbibliothek, keine Installation nötig.
"""
import json, os, re, ssl, sys, time, threading, gzip, zlib, html, hashlib, webbrowser
import urllib.request, urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT = int(os.environ.get("WELTPRESSE_PORT", "8765"))
HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "einstellungen.json")
CACHE_SECONDS = 8 * 60          # Feeds höchstens alle 8 Minuten neu laden
MAX_ITEMS_PER_SOURCE = 15
MAX_AGE_DAYS = 4
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 Weltpresse/1.0")

# ---------------------------------------------------------------------------
# Quellen: id, Name, Land, Flagge, Region, Sprache, Feeds (Reihenfolge = Fallback), Startseite, Hinweis
# ---------------------------------------------------------------------------
def S(id, name, land, flag, region, lang, feeds, home, note="", shift=0):
    # shift: Stunden-Korrektur für Feeds mit falscher Zeitzone
    return {"id": id, "name": name, "land": land, "flag": flag, "region": region,
            "lang": lang, "feeds": feeds, "home": home, "note": note, "shift": shift}

SOURCES = [
    # Deutschland
    S("tagesschau", "tagesschau", "Deutschland", "🇩🇪", "Deutschland", "de",
      ["https://www.tagesschau.de/index~rss2.xml", "https://www.tagesschau.de/xml/rss2/"], "https://www.tagesschau.de"),
    S("zdf", "ZDFheute", "Deutschland", "🇩🇪", "Deutschland", "de",
      ["https://www.zdfheute.de/rss/zdf/nachrichten", "https://www.zdf.de/rss/zdf/nachrichten"], "https://www.zdfheute.de"),
    S("ntv", "n-tv", "Deutschland", "🇩🇪", "Deutschland", "de",
      ["https://www.n-tv.de/rss", "https://www.n-tv.de/23.rss"], "https://www.n-tv.de"),
    S("spiegel", "DER SPIEGEL", "Deutschland", "🇩🇪", "Deutschland", "de",
      ["https://www.spiegel.de/schlagzeilen/index.rss", "https://www.spiegel.de/index.rss"], "https://www.spiegel.de"),
    S("dw", "Deutsche Welle", "Deutschland", "🇩🇪", "Deutschland", "de",
      ["https://rss.dw.com/xml/rss-de-all"], "https://www.dw.com/de"),
    # USA
    S("abc", "ABC News", "USA", "🇺🇸", "Nordamerika", "en",
      ["https://abcnews.com/abcnews/topstories", "https://abcnews.go.com/abcnews/topstories"], "https://abcnews.go.com"),
    S("fox", "Fox News", "USA", "🇺🇸", "Nordamerika", "en",
      ["https://moxie.foxnews.com/google-publisher/latest.xml", "https://feeds.foxnews.com/foxnews/latest"], "https://www.foxnews.com"),
    S("nbc", "NBC News", "USA", "🇺🇸", "Nordamerika", "en",
      ["https://feeds.nbcnews.com/nbcnews/public/news"], "https://www.nbcnews.com"),
    S("cnn", "CNN", "USA", "🇺🇸", "Nordamerika", "en",
      ["http://rss.cnn.com/rss/edition.rss", "http://rss.cnn.com/rss/cnn_topstories.rss"], "https://edition.cnn.com"),
    # Kanada
    S("cbc", "CBC News", "Kanada", "🇨🇦", "Nordamerika", "en",
      ["https://www.cbc.ca/webfeed/rss/rss-topstories"], "https://www.cbc.ca/news"),
    S("globalnews", "Global News", "Kanada", "🇨🇦", "Nordamerika", "en",
      ["https://globalnews.ca/feed/"], "https://globalnews.ca"),
    S("ctv", "CTV News", "Kanada", "🇨🇦", "Nordamerika", "en",
      ["https://www.ctvnews.ca/arc/outboundfeeds/rss/?outputType=xml"], "https://www.ctvnews.ca", shift=-5),
    # Mexiko
    S("eluniversal", "El Universal", "Mexiko", "🇲🇽", "Lateinamerika", "es",
      ["https://www.eluniversal.com.mx/arc/outboundfeeds/rss/?outputType=xml", "https://www.eluniversal.com.mx/rss.xml"], "https://www.eluniversal.com.mx"),
    S("jornada", "La Jornada", "Mexiko", "🇲🇽", "Lateinamerika", "es",
      ["https://www.jornada.com.mx/rss/edicion.xml"], "https://www.jornada.com.mx"),
    S("elfinanciero", "El Financiero", "Mexiko", "🇲🇽", "Lateinamerika", "es",
      ["https://www.elfinanciero.com.mx/arc/outboundfeeds/rss/?outputType=xml"], "https://www.elfinanciero.com.mx"),
    # Brasilien
    S("g1", "G1 (Globo)", "Brasilien", "🇧🇷", "Lateinamerika", "pt",
      ["https://g1.globo.com/rss/g1/"], "https://g1.globo.com"),
    S("folha", "Folha de S.Paulo", "Brasilien", "🇧🇷", "Lateinamerika", "pt",
      ["https://feeds.folha.uol.com.br/emcimadahora/rss091.xml"], "https://www.folha.uol.com.br"),
    S("agenciabrasil", "Agência Brasil", "Brasilien", "🇧🇷", "Lateinamerika", "pt",
      ["https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml"], "https://agenciabrasil.ebc.com.br", "staatliche Nachrichtenagentur"),
    # Argentinien
    S("clarin", "Clarín", "Argentinien", "🇦🇷", "Lateinamerika", "es",
      ["https://www.clarin.com/rss/lo-ultimo/"], "https://www.clarin.com"),
    S("lanacion", "La Nación", "Argentinien", "🇦🇷", "Lateinamerika", "es",
      ["https://www.lanacion.com.ar/arc/outboundfeeds/rss/?outputType=xml"], "https://www.lanacion.com.ar"),
    S("infobae", "Infobae", "Argentinien", "🇦🇷", "Lateinamerika", "es",
      ["https://www.infobae.com/arc/outboundfeeds/rss/"], "https://www.infobae.com"),
    # Vereinigtes Königreich
    S("bbc", "BBC News", "Großbritannien", "🇬🇧", "Europa", "en",
      ["https://feeds.bbci.co.uk/news/rss.xml", "https://feeds.bbci.co.uk/news/world/rss.xml"], "https://www.bbc.com/news"),
    S("guardian", "The Guardian", "Großbritannien", "🇬🇧", "Europa", "en",
      ["https://www.theguardian.com/world/rss", "https://www.theguardian.com/uk/rss"], "https://www.theguardian.com"),
    S("sky", "Sky News", "Großbritannien", "🇬🇧", "Europa", "en",
      ["https://feeds.skynews.com/feeds/rss/home.xml", "https://feeds.skynews.com/feeds/rss/world.xml"], "https://news.sky.com"),
    # Frankreich
    S("lemonde", "Le Monde", "Frankreich", "🇫🇷", "Europa", "fr",
      ["https://www.lemonde.fr/rss/une.xml"], "https://www.lemonde.fr"),
    S("france24", "France 24", "Frankreich", "🇫🇷", "Europa", "fr",
      ["https://www.france24.com/fr/rss"], "https://www.france24.com/fr"),
    S("figaro", "Le Figaro", "Frankreich", "🇫🇷", "Europa", "fr",
      ["https://www.lefigaro.fr/rss/figaro_actualites.xml"], "https://www.lefigaro.fr"),
    # Italien
    S("ansa", "ANSA", "Italien", "🇮🇹", "Europa", "it",
      ["https://www.ansa.it/sito/notizie/topnews/topnews_rss.xml"], "https://www.ansa.it"),
    S("corriere", "Corriere della Sera", "Italien", "🇮🇹", "Europa", "it",
      ["https://www.corriere.it/dynamic-feed/rss/homepage.xml", "https://www.corriere.it/dynamic-feed/rss/section/Esteri.xml"], "https://www.corriere.it"),
    S("repubblica", "la Repubblica", "Italien", "🇮🇹", "Europa", "it",
      ["https://www.repubblica.it/rss/homepage/rss2.0.xml"], "https://www.repubblica.it"),
    S("rainews", "Rai News", "Italien", "🇮🇹", "Europa", "it",
      ["https://www.rainews.it/rss/tutti"], "https://www.rainews.it", "öffentlich-rechtlich"),
    # Europäische Union
    S("euronews", "Euronews", "Europäische Union", "🇪🇺", "Europa", "en",
      ["https://www.euronews.com/rss?format=mrss&level=theme&name=news", "https://www.euronews.com/rss"], "https://www.euronews.com"),
    S("politico", "Politico Europe", "Europäische Union", "🇪🇺", "Europa", "en",
      ["https://www.politico.eu/feed/"], "https://www.politico.eu"),
    S("euobserver", "EUobserver", "Europäische Union", "🇪🇺", "Europa", "en",
      ["https://euobserver.com/feed"], "https://euobserver.com"),
    # Russland (staatliche Sender wie RT/RIA sind in der EU sanktioniert -> unabhängige Medien + Interfax)
    S("meduza", "Meduza", "Russland", "🇷🇺", "Europa", "en",
      ["https://meduza.io/rss/en/all"], "https://meduza.io/en", "unabhängig, Redaktion im Exil"),
    S("moscowtimes", "The Moscow Times", "Russland", "🇷🇺", "Europa", "en",
      ["https://www.themoscowtimes.com/rss/news"], "https://www.themoscowtimes.com", "unabhängig, Redaktion im Exil"),
    S("interfax", "Interfax", "Russland", "🇷🇺", "Europa", "ru",
      ["https://www.interfax.ru/rss.asp"], "https://www.interfax.ru", "Nachrichtenagentur in Russland"),
    # Türkei
    S("anadolu", "Anadolu Ajansı", "Türkei", "🇹🇷", "Europa", "en",
      ["https://www.aa.com.tr/en/rss/default?cat=guncel"], "https://www.aa.com.tr/en", "staatliche Nachrichtenagentur"),
    S("hurriyet", "Hürriyet Daily News", "Türkei", "🇹🇷", "Europa", "en",
      ["https://www.hurriyetdailynews.com/rss/turkey"], "https://www.hurriyetdailynews.com"),
    S("dailysabah", "Daily Sabah", "Türkei", "🇹🇷", "Europa", "en",
      ["https://www.dailysabah.com/rssFeed/turkey", "https://www.dailysabah.com/rss"], "https://www.dailysabah.com", "regierungsnah"),
    # Saudi-Arabien
    S("aawsat", "Asharq Al-Awsat", "Saudi-Arabien", "🇸🇦", "Nahost", "en",
      ["https://english.aawsat.com/feed"], "https://english.aawsat.com"),
    S("arabnews", "Arab News", "Saudi-Arabien", "🇸🇦", "Nahost", "en",
      ["https://www.arabnews.com/cat/1/rss.xml"], "https://www.arabnews.com"),
    S("saudigazette", "Saudi Gazette", "Saudi-Arabien", "🇸🇦", "Nahost", "en",
      ["https://saudigazette.com.sa/rssFeed/74"], "https://saudigazette.com.sa"),
    S("alarabiya", "Al Arabiya", "Saudi-Arabien", "🇸🇦", "Nahost", "en",
      ["https://english.alarabiya.net/feed/rss2/en.xml"], "https://english.alarabiya.net"),
    # Südafrika
    S("citizen", "The Citizen", "Südafrika", "🇿🇦", "Afrika", "en",
      ["https://www.citizen.co.za/feed/"], "https://www.citizen.co.za"),
    S("enca", "eNCA", "Südafrika", "🇿🇦", "Afrika", "en",
      ["https://www.enca.com/rss.xml"], "https://www.enca.com"),
    S("iol", "IOL", "Südafrika", "🇿🇦", "Afrika", "en",
      ["https://iol.co.za/rss/iol/news/", "https://www.iol.co.za/cmlink/1.640"], "https://iol.co.za"),
    S("dailymaverick", "Daily Maverick", "Südafrika", "🇿🇦", "Afrika", "en",
      ["https://www.dailymaverick.co.za/dmrss/"], "https://www.dailymaverick.co.za"),
    # Afrikanische Union
    S("africanews", "Africanews", "Afrikanische Union", "🌍", "Afrika", "en",
      ["https://www.africanews.com/feed/rss"], "https://www.africanews.com"),
    S("allafrica", "AllAfrica", "Afrikanische Union", "🌍", "Afrika", "en",
      ["https://allafrica.com/tools/headlines/rdf/latest/headlines.rdf"], "https://allafrica.com"),
    # Indien
    S("toi", "Times of India", "Indien", "🇮🇳", "Asien & Pazifik", "en",
      ["https://timesofindia.indiatimes.com/rssfeedstopstories.cms"], "https://timesofindia.indiatimes.com"),
    S("thehindu", "The Hindu", "Indien", "🇮🇳", "Asien & Pazifik", "en",
      ["https://www.thehindu.com/news/national/feeder/default.rss", "https://www.thehindu.com/feeder/default.rss"], "https://www.thehindu.com"),
    S("ndtv", "NDTV", "Indien", "🇮🇳", "Asien & Pazifik", "en",
      ["https://feeds.feedburner.com/ndtvnews-top-stories"], "https://www.ndtv.com"),
    # China
    S("ecns", "China News Service", "China", "🇨🇳", "Asien & Pazifik", "en",
      ["https://www.ecns.cn/rss/rss.xml"], "https://www.ecns.cn", "staatlich", shift=-8),
    S("cgtn", "CGTN", "China", "🇨🇳", "Asien & Pazifik", "en",
      ["https://www.cgtn.com/subscribe/rss/section/world.xml", "https://www.cgtn.com/subscribe/rss/section/china.xml"], "https://www.cgtn.com", "staatlich"),
    S("scmp", "South China Morning Post", "China (Hongkong)", "🇭🇰", "Asien & Pazifik", "en",
      ["https://www.scmp.com/rss/91/feed", "https://www.scmp.com/rss/2/feed"], "https://www.scmp.com"),
    # Japan
    S("nhk", "NHK", "Japan", "🇯🇵", "Asien & Pazifik", "ja",
      ["https://news.web.nhk/n-data/conf/na/rss/cat0.xml", "https://www3.nhk.or.jp/rss/news/cat0.xml"], "https://www3.nhk.or.jp/news/", "öffentlich-rechtlich"),
    S("japantimes", "The Japan Times", "Japan", "🇯🇵", "Asien & Pazifik", "en",
      ["https://www.japantimes.co.jp/feed/"], "https://www.japantimes.co.jp"),
    S("mainichi", "The Mainichi", "Japan", "🇯🇵", "Asien & Pazifik", "en",
      ["https://mainichi.jp/rss/etc/english_latest.rss"], "https://mainichi.jp/english/"),
    S("asahi", "Asahi Shimbun", "Japan", "🇯🇵", "Asien & Pazifik", "ja",
      ["https://www.asahi.com/rss/asahi/newsheadlines.rdf"], "https://www.asahi.com"),
    # Südkorea
    S("yonhap", "Yonhap", "Südkorea", "🇰🇷", "Asien & Pazifik", "en",
      ["https://en.yna.co.kr/RSS/news.xml"], "https://en.yna.co.kr"),
    S("koreaherald", "The Korea Herald", "Südkorea", "🇰🇷", "Asien & Pazifik", "en",
      ["https://www.koreaherald.com/rss/newsAll", "https://www.koreaherald.com/common/rss_xml.php?ct=102"], "https://www.koreaherald.com"),
    S("chosun", "Chosun Ilbo", "Südkorea", "🇰🇷", "Asien & Pazifik", "ko",
      ["https://www.chosun.com/arc/outboundfeeds/rss/?outputType=xml"], "https://www.chosun.com"),
    # Indonesien
    S("antara", "ANTARA", "Indonesien", "🇮🇩", "Asien & Pazifik", "en",
      ["https://en.antaranews.com/rss/news.xml"], "https://en.antaranews.com", "staatliche Nachrichtenagentur"),
    S("tempo", "Tempo", "Indonesien", "🇮🇩", "Asien & Pazifik", "en",
      ["https://en.tempo.co/rss/", "https://rss.tempo.co/"], "https://en.tempo.co"),
    S("cnnid", "CNN Indonesia", "Indonesien", "🇮🇩", "Asien & Pazifik", "id",
      ["https://www.cnnindonesia.com/nasional/rss"], "https://www.cnnindonesia.com"),
    # Australien
    S("abcau", "ABC News (Australien)", "Australien", "🇦🇺", "Asien & Pazifik", "en",
      ["https://www.abc.net.au/news/feed/51120/rss.xml"], "https://www.abc.net.au/news"),
    S("sbs", "SBS News", "Australien", "🇦🇺", "Asien & Pazifik", "en",
      ["https://www.sbs.com.au/news/topic/latest/feed", "https://www.sbs.com.au/news/feed"], "https://www.sbs.com.au/news"),
    S("smh", "Sydney Morning Herald", "Australien", "🇦🇺", "Asien & Pazifik", "en",
      ["https://www.smh.com.au/rss/feed.xml"], "https://www.smh.com.au"),
]

# ---------------------------------------------------------------------------
# Einstellungen (DeepL-Schlüssel optional)
# ---------------------------------------------------------------------------
def load_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_settings(data):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ---------------------------------------------------------------------------
# HTTP-Abruf
# ---------------------------------------------------------------------------
def ssl_context():
    ctx = None
    try:
        import certifi  # falls vorhanden
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    if ctx is None:
        ctx = ssl.create_default_context()
        for p in ("/etc/ssl/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem", "/usr/local/etc/openssl/cert.pem"):
            if os.path.exists(p):
                try:
                    ctx.load_verify_locations(p)
                except Exception:
                    pass
    return ctx

SSL_CTX = ssl_context()

def http_get(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "de,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        data = r.read()
        enc = (r.headers.get("Content-Encoding") or "").lower()
    if enc == "gzip" or data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    elif enc == "deflate":
        try:
            data = zlib.decompress(data)
        except zlib.error:
            data = zlib.decompress(data, -zlib.MAX_WBITS)
    return data

# ---------------------------------------------------------------------------
# Feed-Parser (RSS 2.0, RSS 1.0/RDF, Atom)
# ---------------------------------------------------------------------------
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

def clean_text(s, limit=None):
    if not s:
        return ""
    s = html.unescape(TAG_RE.sub(" ", html.unescape(s)))
    s = WS_RE.sub(" ", s).strip()
    if limit and len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + " …"
    return s

def local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""

def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        t = s.replace("Z", "+00:00")
        d = datetime.fromisoformat(t[:32])
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except Exception:
        pass
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", s)
    if m:
        y, mo, da, h, mi = map(int, m.groups())
        return datetime(y, mo, da, h, mi, tzinfo=timezone.utc)
    return None

def sanitize_xml(data):
    # entfernt Steuerzeichen und ersetzt HTML-Entities, an denen ElementTree scheitert
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    m = re.search(r'encoding=["\']([A-Za-z0-9_\-]+)["\']', text[:200])
    if m and m.group(1).lower() not in ("utf-8", "utf8") and isinstance(data, bytes):
        try:
            text = data.decode(m.group(1), errors="replace")
        except LookupError:
            pass
    text = re.sub(r'<\?xml[^>]*\?>', '', text, count=1)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    def ent(mo):
        name = mo.group(1)
        if name in ("amp", "lt", "gt", "quot", "apos"):
            return mo.group(0)
        ch = html.unescape("&%s;" % name)
        return ch if ch != "&%s;" % name else "&amp;" + name + ";"
    text = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", ent, text)
    text = re.sub(r"&(?!(?:[A-Za-z][A-Za-z0-9]*|#\d+|#x[0-9A-Fa-f]+);)", "&amp;", text)
    return text.strip()

IMG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.I)

def upscale(u):
    # bekannte Bild-Server liefern größere Varianten über die URL
    u = re.sub(r"(ichef\.bbci\.co\.uk/(?:ace/)?(?:standard|news))/\d+/", r"\1/976/", u)
    return u

def find_image(el, html_text=""):
    """Sucht das größte verfügbare Bild eines Eintrags."""
    cands = []
    for c in el.iter():
        t = local(c.tag)
        u = c.get("url") or c.get("href") or ""
        if not u.startswith("http"):
            continue
        typ = (c.get("type") or "")
        is_img = (t == "thumbnail" or c.get("medium") == "image" or typ.startswith("image")
                  or re.search(r"\.(jpe?g|png|webp)(\?|$)", u, re.I))
        if t in ("thumbnail", "content", "enclosure") or (t == "link" and c.get("rel") == "enclosure"):
            if is_img and c.get("medium") != "video":
                try:
                    w = int(c.get("width") or 0)
                except ValueError:
                    w = 0
                cands.append((w, u))
    if not cands and html_text:
        m = IMG_RE.search(html_text)
        if m and m.group(1).startswith("http"):
            cands.append((0, html.unescape(m.group(1))))
    if not cands:
        return ""
    best = max(cands, key=lambda x: x[0]) if any(w for w, _ in cands) else cands[0]
    return upscale(best[1])

def parse_feed(data):
    root = ET.fromstring(sanitize_xml(data))
    items = []
    entries = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    for e in entries:
        title = link = date = desc = ""
        raw_html = ""
        cats = []
        for c in list(e):
            t = local(c.tag)
            txt = (c.text or "").strip()
            if t == "title":
                title = "".join(c.itertext()).strip()
            elif t == "link":
                href = c.get("href")
                if href and (c.get("rel") in (None, "alternate")):
                    link = link or href
                elif txt and not link:
                    link = txt
            elif t == "guid" and not link and txt.startswith("http") and c.get("isPermaLink") != "false":
                link = txt
            elif t in ("pubdate", "published", "updated", "date", "issued") and not date:
                date = txt
            elif t in ("description", "summary") and not desc:
                desc = "".join(c.itertext())
            elif t == "content" and not desc and c.text:
                desc = c.text
            elif t == "encoded" and not desc:
                desc = c.text or ""
            if t in ("description", "summary", "encoded", "content") and c.text and "<img" in c.text and not raw_html:
                raw_html = c.text
            elif t in ("category", "subject"):
                v = c.get("term") or c.get("label") or txt
                if v:
                    cats.append(clean_text(v, 40))
        title = clean_text(title, 300)
        if not title or not link:
            continue
        items.append({
            "title": title,
            "link": link.strip(),
            "date": date,
            "desc": clean_text(desc, 280),
            "tags": cats[:6],
            "img": find_image(e, raw_html),
        })
    return items

# ---------------------------------------------------------------------------
# Abruf aller Quellen mit Zwischenspeicher
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_cache = {"time": 0, "payload": None}

def fetch_source(src):
    errors = []
    for url in src["feeds"]:
        try:
            raw = parse_feed(http_get(url))
            if not raw:
                errors.append("leer: " + url)
                continue
            now = datetime.now(timezone.utc)
            out, seen = [], set()
            for it in raw:
                d = parse_date(it["date"])
                if d and src.get("shift"):
                    d = d + timedelta(hours=src["shift"])
                if d and d > now + timedelta(hours=2):
                    d = now
                if d and (now - d) > timedelta(days=MAX_AGE_DAYS):
                    continue
                key = it["link"]
                if key in seen:
                    continue
                seen.add(key)
                iid = hashlib.sha1((src["id"] + key).encode("utf-8")).hexdigest()[:14]
                out.append({
                    "id": iid, "src": src["id"], "title": it["title"], "desc": it["desc"],
                    "url": it["link"], "img": it["img"] if it["img"].startswith("http") else "",
                    "tags": it["tags"], "ts": int(d.timestamp()) if d else None,
                })
            out.sort(key=lambda x: x["ts"] or 0, reverse=True)
            if not out:
                errors.append("keine aktuellen Meldungen: " + url)
                continue
            return out[:MAX_ITEMS_PER_SOURCE], {"ok": True, "feed": url, "count": len(out[:MAX_ITEMS_PER_SOURCE])}
        except urllib.error.HTTPError as e:
            errors.append("HTTP %s: %s" % (e.code, url))
        except Exception as e:
            errors.append("%s: %s" % (type(e).__name__, url))
    return [], {"ok": False, "error": " | ".join(errors)[:400]}

def collect(force=False):
    with _lock:
        if not force and _cache["payload"] and time.time() - _cache["time"] < CACHE_SECONDS:
            return _cache["payload"]
    items, status = [], {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(fetch_source, SOURCES))
    for src, (its, st) in zip(SOURCES, results):
        items.extend(its)
        status[src["id"]] = st
    payload = {
        "updated": int(time.time()),
        "sources": [{k: v for k, v in s.items() if k not in ("feeds", "shift")} for s in SOURCES],
        "status": status,
        "items": items,
    }
    with _lock:
        _cache["time"] = time.time()
        _cache["payload"] = payload
    return payload

# ---------------------------------------------------------------------------
# Optional: Übersetzung über DeepL (für andere Browser als Chrome)
# ---------------------------------------------------------------------------
def deepl_translate(texts, source_lang):
    key = (load_settings().get("deepl_key") or "").strip()
    if not key:
        raise RuntimeError("kein DeepL-Schlüssel hinterlegt")
    host = "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"
    body = {"text": texts, "target_lang": "DE"}
    if source_lang and source_lang != "auto":
        body["source_lang"] = source_lang.upper()
    req = urllib.request.Request(host + "/v2/translate", data=json.dumps(body).encode("utf-8"), headers={
        "Authorization": "DeepL-Auth-Key " + key, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
        res = json.loads(r.read().decode("utf-8"))
    return [t["text"] for t in res.get("translations", [])]

# ---------------------------------------------------------------------------
# Webserver
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/news":
            force = parse_qs(u.query).get("force", ["0"])[0] == "1"
            return self._send(200, collect(force))
        if u.path == "/api/settings":
            s = load_settings()
            return self._send(200, {"deepl": bool(s.get("deepl_key"))})
        self._send(404, {"error": "nicht gefunden"})

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return self._send(400, {"error": "ungültige Anfrage"})
        if u.path == "/api/translate":
            try:
                texts = [str(t)[:1000] for t in (data.get("texts") or [])][:50]
                return self._send(200, {"texts": deepl_translate(texts, data.get("source"))})
            except Exception as e:
                return self._send(501, {"error": str(e)})
        if u.path == "/api/settings":
            s = load_settings()
            s["deepl_key"] = (data.get("deepl_key") or "").strip()
            save_settings(s)
            return self._send(200, {"deepl": bool(s["deepl_key"])})
        self._send(404, {"error": "nicht gefunden"})

def geschichte(out_path, cache_path):
    """Lädt die Wikipedia-Liste „Was geschah am …“ für den heutigen Tag (Zeitzone Berlin)."""
    try:
        from zoneinfo import ZoneInfo
        d = datetime.now(ZoneInfo("Europe/Berlin"))
    except Exception:
        d = datetime.now(timezone.utc) + timedelta(hours=1)
    md = d.strftime("%m-%d")
    try:
        with open(cache_path, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("datum") == md and len(old.get("events", [])) > 8:
            data = old
        else:
            raise ValueError
    except Exception:
        data = None
        hdr = {"User-Agent": "Weltpresse/1.0 (https://github.com/geilomatico800max/weltpresse)", "Accept": "application/json"}
        for lang, kind in (("de", "selected"), ("de", "events"), ("en", "selected")):
            for base in ("https://api.wikimedia.org/feed/v1/wikipedia/%s/onthisday/%s/%s/%s",
                         "https://%s.wikipedia.org/api/rest_v1/feed/onthisday/%s/%s/%s"):
                url = base % (lang, kind, d.strftime("%m"), d.strftime("%d"))
                try:
                    req = urllib.request.Request(url, headers=hdr)
                    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
                        raw = json.loads(r.read().decode("utf-8"))
                    evs = []
                    for e in raw.get(kind, [])[:60]:
                        pg = next((x for x in e.get("pages", []) if x.get("extract")), (e.get("pages") or [{}])[0])
                        evs.append({"year": e.get("year"), "text": clean_text(e.get("text", ""), 400),
                                    "title": (pg.get("titles") or {}).get("normalized") or pg.get("title", ""),
                                    "extract": clean_text(pg.get("extract", ""), 900),
                                    "url": ((pg.get("content_urls") or {}).get("desktop") or {}).get("page", ""),
                                    "thumb": (pg.get("originalimage") or pg.get("thumbnail") or {}).get("source", "")})
                    if evs:
                        for e in evs:
                            e["auswahl"] = kind == "selected"
                        data = {"datum": md, "sprache": lang, "quelle": url, "events": evs}
                        if kind == "selected":      # zusätzlich die vollständige Ereignisliste des Tages
                            try:
                                req2 = urllib.request.Request(url.replace("/selected/", "/events/"), headers=hdr)
                                with urllib.request.urlopen(req2, timeout=20, context=SSL_CTX) as r2:
                                    more = json.loads(r2.read().decode("utf-8")).get("events", [])
                                have = {(e["year"], e["text"][:40]) for e in evs}
                                for e in more:
                                    if len(data["events"]) >= 45:
                                        break
                                    t = clean_text(e.get("text", ""), 400)
                                    if (e.get("year"), t[:40]) in have:
                                        continue
                                    pg = next((x for x in e.get("pages", []) if x.get("extract")), (e.get("pages") or [{}])[0])
                                    data["events"].append({"year": e.get("year"), "text": t, "auswahl": False,
                                        "title": (pg.get("titles") or {}).get("normalized") or pg.get("title", ""),
                                        "extract": clean_text(pg.get("extract", ""), 900),
                                        "url": ((pg.get("content_urls") or {}).get("desktop") or {}).get("page", ""),
                                        "thumb": (pg.get("originalimage") or pg.get("thumbnail") or {}).get("source", "")})
                            except Exception:
                                pass
                        break
                except Exception as e:
                    print("Geschichte: %s nicht erreichbar (%s)" % (url, type(e).__name__))
            if data:
                break
        if not data:
            return
        os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("Geschichte: %d Ereignisse für %s (%s)" % (len(data["events"]), md, data.get("sprache")))


def build(path):
    """Statischer Modus für GitHub: alle Feeds abrufen und als JSON-Datei schreiben."""
    t0 = time.time()
    payload = collect(True)
    tr_info = None
    if os.environ.get("WP_TRANSLATE") == "1":
        try:
            import uebersetzer
            tr_info = uebersetzer.translate_payload(
                payload, SOURCES,
                cache_path=os.environ.get("WP_TR_CACHE", os.path.join(HERE, ".wp-cache", "translations.json")),
                model_dir=os.path.expanduser(os.environ.get("WP_MODELS", "~/.cache/weltpresse-models")),
                budget_s=int(os.environ.get("WP_TR_BUDGET", "420")))
        except Exception as e:
            print("Übersetzung übersprungen: %s" % e)
    payload["translated"] = tr_info
    if os.environ.get("WP_GESCHICHTE"):
        try:
            geschichte(os.environ["WP_GESCHICHTE"], os.path.join(os.path.dirname(os.environ.get("WP_ARCHIVE", ".wp-cache/x")), "geschichte.json"))
        except Exception as e:
            print("Geschichte übersprungen: %s" % e)
    if os.environ.get("WP_BRIEFING_INPUT"):
        try:
            import briefing_daten
            arch = briefing_daten.update_archive(
                os.environ.get("WP_ARCHIVE", os.path.join(HERE, ".wp-cache", "archiv.json")), payload["items"])
            briefing_daten.build_input(arch, SOURCES, os.environ["WP_BRIEFING_INPUT"])
        except Exception as e:
            print("Briefing-Daten übersprungen: %s" % e)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    st = payload["status"]
    ok = [s for s in SOURCES if st[s["id"]]["ok"]]
    bad = [s for s in SOURCES if not st[s["id"]]["ok"]]
    print("Weltpresse: %d Meldungen, %d/%d Quellen ok, %.1f s" % (len(payload["items"]), len(ok), len(SOURCES), time.time() - t0))
    lines = ["## Weltpresse – Feed-Test", "",
             "**%d Meldungen** aus **%d von %d** Quellen" % (len(payload["items"]), len(ok), len(SOURCES)), "",
             ("Übersetzung: %(neu)d neu, %(cache)d aus Zwischenspeicher, %(offen)d noch offen" % tr_info) if tr_info else "Übersetzung: aus", "",
             "| | Land | Sender | Ergebnis |", "|---|---|---|---|"]
    for s in SOURCES:
        x = st[s["id"]]
        lines.append("| %s | %s | %s | %s |" % ("✅" if x["ok"] else "❌", s["land"], s["name"],
                     ("%d Meldungen" % x["count"]) if x["ok"] else x["error"].replace("|", "/")))
    report = "\n".join(lines) + "\n"
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(report)

def main():
    if "--build" in sys.argv:
        i = sys.argv.index("--build")
        return build(sys.argv[i + 1] if len(sys.argv) > i + 1 else "news.json")
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print("Weltpresse läuft vermutlich schon – öffne http://localhost:%d" % PORT)
        webbrowser.open("http://localhost:%d" % PORT)
        return
    url = "http://localhost:%d" % PORT
    print("=" * 60)
    print(" Weltpresse läuft:  %s" % url)
    print(" Zum Beenden dieses Fenster schließen oder Strg+C drücken.")
    print("=" * 60)
    threading.Thread(target=collect, daemon=True).start()   # Feeds schon vorladen
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
