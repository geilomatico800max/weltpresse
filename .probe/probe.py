import sys, time, weltpresse as w
from datetime import datetime, timezone
C = {
 "ctv": ["https://www.ctvnews.ca/rss/feed/?category=canada","https://www.ctvnews.ca/arc/outboundfeeds/rss/?outputType=xml","https://www.ctvnews.ca/rss/ctvnews-ca-canada-public-rss-1.822284"],
 "milenio": ["https://www.milenio.com/rss","https://www.milenio.com/rss/politica","https://www.excelsior.com.mx/rss.xml","https://www.jornada.com.mx/rss/edicion.xml","https://www.proceso.com.mx/rss/feed.xml"],
 "euobs": ["https://www.euractiv.com/feed/","https://euobserver.com/feed","https://www.euractiv.de/feed/"],
 "hurriyet": ["https://www.hurriyetdailynews.com/rss/home","https://www.hurriyetdailynews.com/rss/turkey","https://www.trtworld.com/rss","https://www.turkiyetoday.com/feed/","https://www.duvarenglish.com/rss"],
 "arabnews": ["https://www.arabnews.com/rss.xml","https://www.arabnews.com/cat/2/rss.xml","https://english.aawsat.com/feed","https://english.aawsat.com/rss.xml"],
 "alarabiya": ["https://english.alarabiya.net/.mrss/en/news.xml","https://english.alarabiya.net/feed/rss2/en/News.xml","https://www.alarabiya.net/feed/rss2/ar.xml","https://www.spa.gov.sa/en/rss"],
 "news24": ["https://feeds.capi24.com/v1/Search/articles/news24/TopStories/rss","https://feeds.24.com/articles/news24/TopStories/rss","https://www.timeslive.co.za/rss/","https://www.sabcnews.com/sabcnews/feed/","https://mg.co.za/feed/"],
 "chinadaily": ["http://www.chinadaily.com.cn/rss/cndy_rss.xml","https://www.chinadaily.com.cn/rss/china_rss.xml","http://www.chinadaily.com.cn/rss/world_rss.xml","https://www.globaltimes.cn/rss/outbrain.xml","http://www.xinhuanet.com/english/rss/worldrss.xml","https://english.news.cn/rss/worldrss.xml"],
 "kyodo": ["https://english.kyodonews.net/rss/news.xml","https://english.kyodonews.net/feed","https://mainichi.jp/rss/etc/english_latest.rss","https://asia.nikkei.com/rss/feed/nar","https://www.asahi.com/rss/asahi/newsheadlines.rdf"],
 "nhk": ["https://www3.nhk.or.jp/rss/news/cat0.xml","https://news.web.nhk/n-data/conf/na/rss/cat0.xml","https://www3.nhk.or.jp/rss/news/cat1.xml","https://www3.nhk.or.jp/nhkworld/en/news/rss.xml"],
 "koreatimes": ["https://www.koreatimes.co.kr/www/rss/rss.xml","https://www.koreatimes.co.kr/rss/allnews.xml","https://koreajoongangdaily.joins.com/xmls/joins","https://english.hani.co.kr/rss/","https://www.chosun.com/arc/outboundfeeds/rss/?outputType=xml"],
 "kompas": ["https://indeks.kompas.com/rss","https://www.kompas.com/rss","https://news.detik.com/rss","https://www.cnnindonesia.com/nasional/rss","https://www.thejakartapost.com/feed","https://jakartaglobe.id/rss"],
 "corriere": ["https://xml2.corriereobjects.it/rss/ultimora.xml","https://www.corriere.it/rss/homepage.xml","https://xml2.corriereobjects.it/rss/esteri.xml","https://www.corriere.it/rss/ultimora.xml"],
 "sbs": ["https://www.sbs.com.au/news/topic/latest/feed","https://www.sbs.com.au/news/feed","https://www.sbs.com.au/news/topic/australia/feed","https://www.theguardian.com/australia-news/rss"],
}
now = datetime.now(timezone.utc)
for k, urls in C.items():
    for u in urls:
        try:
            its = w.parse_feed(w.http_get(u))
            ds = [w.parse_date(i["date"]) for i in its]
            ds = [d for d in ds if d]
            newest = min(((now-d).total_seconds()/3600 for d in ds), default=None)
            print("%-11s OK  n=%-3d dated=%-3d newest=%sh  %s | %s" % (k, len(its), len(ds), None if newest is None else round(newest,1), u, (its[0]["title"][:50] if its else "")))
        except Exception as e:
            print("%-11s ERR %s %s" % (k, (getattr(e,'code','') or type(e).__name__), u))
