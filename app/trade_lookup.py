"""CS-01 실거래 읽기 전용 조회. CSV 어댑터는 로컬 개발용이다."""
import argparse
import calendar
import csv
import json
import re
from datetime import date
from decimal import Decimal


def trade_lookup(rows, region, as_of, months, complex_name=None, area=None, *, limit=20):
    if not re.fullmatch(r'[0-9]{5}', region) or not 1 <= months <= 24:
        raise ValueError('지역코드 5자리와 조회 기간 1~24개월이 필요합니다.')
    year, month_index = divmod(as_of.year * 12 + as_of.month - 1 - months, 12)
    month = month_index + 1
    start = date(year, month, min(as_of.day, calendar.monthrange(year, month)[1]))
    matches = []
    for row in rows:
        if row['region'] != region or (complex_name and complex_name != row['complex']):
            continue
        if area is not None and Decimal(row['area_m2']) != area:
            continue
        if start < date.fromisoformat(row['contract_date']) <= as_of:
            matches.append(dict(complex=row['complex'], area_m2=row['area_m2'],
                                amount_krw=int(row['amount_krw']), contract_date=row['contract_date']))
    return sorted(matches, key=lambda item: item['contract_date'], reverse=True)[:limit]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv_path')
    parser.add_argument('region')
    parser.add_argument('--as-of', type=date.fromisoformat, required=True)
    parser.add_argument('--months', type=int, default=3)
    parser.add_argument('--complex')
    parser.add_argument('--area', type=Decimal)
    args = parser.parse_args()
    with open(args.csv_path, encoding='utf-8-sig', newline='') as source:
        trades = trade_lookup(csv.DictReader(source), args.region, args.as_of, args.months,
                              args.complex, args.area)
    print(json.dumps(dict(source=args.csv_path, as_of=str(args.as_of), trades=trades),
                     ensure_ascii=False, indent=2))
