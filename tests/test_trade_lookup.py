import unittest
from datetime import date
from decimal import Decimal
import _path
from trade_lookup import trade_lookup


class TradeLookupTests(unittest.TestCase):
    def test_month_end_and_filters(self):
        row = dict(region='11680', complex='A', area_m2='84.0', amount_krw='900')
        rows = [dict(row, contract_date=d) for d in ('2024-02-29', '2024-03-01', '2024-04-01')]
        rows.extend([dict(rows[1], region='11650'), dict(rows[1], complex='B'),
                     dict(rows[1], area_m2='59')])
        found = trade_lookup(rows, '11680', date(2024, 3, 31), 1, 'A', Decimal('84'))
        self.assertEqual([(r['contract_date'], r['amount_krw']) for r in found], [('2024-03-01', 900)])

    def test_limit_and_order(self):
        rows = [dict(region='11680', complex='A', area_m2='84', amount_krw='900',
                     contract_date=f'2026-11-{day:02}') for day in range(1, 26)]
        found = trade_lookup(rows, '11680', date(2026, 12, 2), 1)
        self.assertEqual(len(found), 20)
        self.assertEqual(found[0]['contract_date'], '2026-11-25')

    def test_invalid_period(self):
        with self.assertRaises(ValueError):
            trade_lookup([], '11680', date.today(), 25)
