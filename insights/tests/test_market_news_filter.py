"""Market news on the Dashboard is market news (found live on 21 Dec 2026: "Hundreds given free meals at Christmas event"
from the BBC Business feed was shown as market news)."""
from datetime import datetime, timedelta
import unittest

from insights.config import IST
from insights.event_center import impact
from insights.tab_market import ContextRefresh

NOW = datetime(2026, 12, 21, 13, 0, tzinfo=IST)


class Store:
    def __init__(self):
        self.saved = []

    def observations(self, subject, now):
        return {}

    def import_records(self, records):
        self.saved.extend(records)


class NewsTests(unittest.TestCase):
    def cues(self, articles):
        store = Store()
        svc = type('S', (), {})()
        svc.event_center = type('E', (), {'snapshot': lambda self: {'news': articles}})()
        ContextRefresh(store).local_cues(svc, NOW)
        return [r['fields']['news'] for r in store.saved if 'news' in r['fields']]

    def article(self, title, source):
        tag, _ = impact(title)
        return dict(title=title, source=source, tag=tag, url='https://example.org/'+str(abs(hash(title))),
                    at=(NOW-timedelta(hours=1)).timestamp())

    def test_a_general_story_from_a_business_feed_is_not_market_news(self):
        self.assertEqual(self.cues([self.article('Hundreds given free meals at Christmas event', 'BBC Business')]), [])

    def test_market_headlines_and_central_banks_are(self):
        self.assertEqual(self.cues([self.article('Hundreds given free meals at Christmas event', 'BBC Business'),
                                    self.article('Sensex falls 500 points as FPI selling continues', 'BBC Business')]),
                         ['Sensex falls 500 points as FPI selling continues'])
        self.assertEqual(self.cues([self.article('Press release: auction results announced', 'RBI')]),
                         ['Press release: auction results announced'])
        self.assertEqual(impact('Reliance shares hit a record')[0], 'Markets')
        self.assertEqual(impact('Hundreds given free meals at Christmas event')[0], 'General market context')
        for title in ('Will I get the £100 energy payment and when will I receive it?', 'Household energy bills forecast to fall in spring', 'His stunning exam results sparked suspicions', 'Gas bills to rise from January'):
            self.assertEqual(impact(title)[0], 'General market context', title)
        for title, tag in (('Oil jumps as Opec cuts output', 'Energy'), ('Bank of England holds interest rate', 'Rates / inflation'), ('Japan lifts interest rate again', 'Rates / inflation')):
            self.assertEqual(impact(title)[0], tag, title)


if __name__ == '__main__':
    unittest.main()
