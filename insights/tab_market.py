"""Periodic public dashboard context, recorded when actually seen. UI reads stay local."""
from datetime import datetime,timedelta
from urllib.request import Request,urlopen
import json
from threading import Lock
from insights.config import IST
from insights.tab_evidence import number,ts

NSE='https://www.nseindia.in/api/'
FLOW=NSE+'fiidiiTradeReact'
GIFT=NSE+'marketStatus'


def public_json(url):
    req=Request(url,headers={'Accept':'application/json','User-Agent':'BharatSignal research'})
    with urlopen(req,timeout=6) as response:
        raw=response.read(1_000_001)
    if len(raw)>1_000_000:raise ValueError('Oversized source response')
    return json.loads(raw)


def nse_time(value):
    aware=ts(value)
    if aware:return aware
    for fmt in ('%d-%b-%Y %H:%M','%d-%b-%Y %H:%M:%S','%d-%b-%Y %H:%M:%S.%f','%d-%m-%Y %H:%M:%S','%Y-%m-%d %H:%M:%S'):
        try:return datetime.strptime(str(value),fmt).replace(tzinfo=IST)
        except ValueError:pass
    raise ValueError('Unknown source timestamp')


def packets(url,body,now):
    def row(asof,expires,values):
        return dict(subject='MARKET',asof=asof.isoformat(),published_at=now.isoformat(),
                    expires_at=expires.isoformat(),fields=values,source=url)
    if url==GIFT:
        r=body['giftnifty']
        if 'NIFTY'!=str(r.get('SYMBOL','')).strip().upper() or 'FUT' not in str(r.get('INSTRUMENTTYPE','')).upper():
            raise ValueError('GIFT Nifty futures identity missing')
        p=number(r['LASTPRICE']);t=nse_time(r['TIMESTMP'])
        if not p or p<=0 or not t<=now<t+timedelta(minutes=20):return []
        return [row(t,t+timedelta(minutes=20),{'gift_nifty':p})]
    groups={}
    for r in body:
        k={'FII/FPI':'fii_net_cr','DII':'dii_net_cr'}.get(str(r.get('category','')).upper())
        if not k:continue
        t=datetime.strptime(r['date'],'%d-%b-%Y').replace(hour=15,minute=40,tzinfo=IST)
        val=number(str(r['netValue']).replace(',',''))
        if val is not None and t<=now<t+timedelta(days=7):
            groups.setdefault(t,{})[k]=val
    days=[t for t,v in groups.items() if len(v)==2]
    return [row(max(days),max(days)+timedelta(days=7),groups[max(days)])] if days else []


CENTRAL_BANKS=('RBI','Federal Reserve','ECB')                # their headlines are market news by themselves

class ContextRefresh:
    def __init__(self,store,fetch=public_json):
        self.store=store;self.fetch=fetch;self.last={};self.state={};self.lock=Lock()

    def refresh(self,now):
        if not self.lock.acquire(blocking=False):return
        try:
            for url,rate in ((GIFT,300),(FLOW,3600)):
                if 0<=(now-self.last.get(url,now-timedelta(days=2))).total_seconds()<rate:continue
                self.last[url]=now
                try:
                    values=packets(url,self.fetch(url),now)
                    if values:self.store.import_records(values)
                    self.state[url]='Available' if values else 'No fresh observation'
                except (OSError,ValueError,KeyError,TypeError,AttributeError):
                    self.state[url]='Source unavailable'
        finally:self.lock.release()

    def local_cues(self,service,now):
        """Record news and global prices at first receipt for the 08:00 as-of view."""
        news=service.event_center.snapshot().get('news',[])
        # Only market news: a headline the event centre tagged (rates, energy, trade, growth, company news) or one from a
        # business or central-bank feed. A general world headline is not market evidence.
        # Only a central bank's own feed counts as market news whatever its headline: the BBC Business and PIB feeds also
        # carry general stories ("Hundreds given free meals at Christmas event" was shown as market news on 21 Dec 2026).
        news=[a for a in news if a.get('tag') not in (None,'General market context') or a.get('source') in CENTRAL_BANKS]
        for article in news:
            if number(article.get('at')) is None or not str(article.get('url','')).startswith('https://'):continue
            observed=datetime.fromtimestamp(article['at'],IST)
            if observed<=now<observed+timedelta(days=1):
                self.remember('news',article['title'][:240],observed,observed+timedelta(days=1),article['url'],now)
                break
        feed=getattr(service,'europe_markets',None)               # The Europe feed was removed from the app on 15 Dec 2026.
        markets=feed.snapshot().get('markets',[]) if feed else []
        for market in markets:
            if number(market.get('quote_at')) is None or number(market.get('change_pct')) is None:continue
            observed=datetime.fromtimestamp(market['quote_at'],IST)
            if observed<=now<observed+timedelta(hours=24):
                self.remember('global_cue',market['name']+' '+str(market['change_pct'])+'%',observed,observed+timedelta(hours=24),'https://finance.yahoo.com/quote/'+market['symbol'],now)
                break

    def remember(self,k,value,observed,until,source,now):
        prior=self.store.observations('MARKET',now).get(k)
        if prior and prior['asof']==observed.isoformat() and prior['value']==value:return
        self.store.import_records([dict(subject='MARKET',asof=observed.isoformat(),published_at=now.isoformat(),expires_at=until.isoformat(),source=source,fields={k:value})])
