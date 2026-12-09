import sys, time, weltpresse as w
from datetime import datetime, timezone
C = {
 "news24": ["https://www.news24.com/news24/topstories/rss","https://www.citizen.co.za/feed/","https://ewn.co.za/RSS%20Feeds/Latest%20News","https://www.sowetanlive.co.za/rss/","https://www.businesslive.co.za/rss/","https://www.enca.com/rss.xml"],
 "china": ["http://en.people.cn/rss/90777.xml","http://en.people.cn/rss/China.xml","https://www.ecns.cn/rss/rss.xml","https://english.news.cn/rss/chinarss.xml","https://www.chinadaily.com.cn/rss/bizchina_rss.xml","https://www.globaltimes.cn/rss/china.xml","https://www.sixthtone.com/rss","https://www.caixinglobal.com/rss.xml"],
 "italia": ["https://www.rainews.it/rss/tutti","https://www.rainews.it/rss/ultimora","https://www.tgcom24.mediaset.it/rss/homepage.xml","https://www.ilsole24ore.com/rss/italia.xml","https://www.corriere.it/dynamic-feed/rss/section/Esteri.xml","https://www.ilpost.it/feed/"],
 "japan": ["https://www.japantimes.co.jp/feed/topstories/","https://www3.nhk.or.jp/nhkworld/data/en/news/backstories/rss.xml"],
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
