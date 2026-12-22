"""Offline and official trade snapshots share a validated, dated evidence boundary."""
import calendar
import csv
import hashlib
import json
import os
import re
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from trade_lookup import trade_lookup

ROOT = Path(__file__).resolve().parent
REGIONS = {'강남구': '11680', '서초구': '11650'}
DEMO_DATE = date(2026, 12, 2)


def catalog():
    path = os.getenv('TRADE_SNAPSHOT')
    selected = Path(path) if path else ROOT / 'data' / 'demo_trades.csv'
    stat = selected.stat()
    return load_catalog(selected, stat.st_ino, stat.st_mtime_ns, stat.st_size, bool(path))


@lru_cache(maxsize=2)
def load_catalog(selected, inode, modified, size, imported):
    if imported:
        data = json.loads(selected.read_text(encoding='utf-8'))
        as_of = date.fromisoformat(data['as_of'])
        if not data['regions'] or any(not re.fullmatch(r'[0-9]{5}', code) for code in data['regions'].values()):
            raise ValueError('잘못된 지역 목록')
        coverage = date.fromisoformat(data['coverage_from'])
        if coverage > as_of:
            raise ValueError('잘못된 수집 범위')
    else:
        with selected.open(encoding='utf-8') as source:
            rows = list(csv.DictReader(source))
        data = dict(rows=rows, regions=REGIONS, as_of=DEMO_DATE.isoformat(),
                    coverage_from='2024-12-01', source='시연용 가상 거래')
        as_of = DEMO_DATE
    for row in data['rows']:
        if (row['region'] not in data['regions'].values() or not row['complex']
                or not (0 < Decimal(str(row['area_m2'])) < 10000)
                or int(row['amount_krw']) <= 0 or date.fromisoformat(row['contract_date']) > as_of):
            raise ValueError('거래 행 검증 실패')
    data['batch_id'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    return data


def clauses():
    path = Path(os.getenv('POLICY_CLAUSES',ROOT / 'data' / 'policy_clauses.json'))
    rows = json.loads(path.read_text(encoding='utf-8'))
    ids = set()
    for row in rows:
        if not all(isinstance(row.get(k),str) and row[k] for k in ('id','topic','text','from','document','article')):
            raise ValueError('정책 조항 누락')
        if row['id'] in ids or not re.fullmatch(r'[a-zA-Z0-9_-]+',row['id']):
            raise ValueError('정책 조항 ID 오류')
        ids.add(row['id'])
        start = date.fromisoformat(row['from'])
        if row['until'] and date.fromisoformat(row['until']) <= start:
            raise ValueError('정책 개정일 오류')
        if row.get('source_url') and not row['source_url'].startswith('https://'):
            raise ValueError('정책 출처 주소 오류')
    return rows


def policy(message, state, as_of):
    match = re.search(r'(\d{4})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})', message)
    if match:
        try:
            day = date(*map(int,match.groups()))
        except ValueError:
            return result('유효한 기준일을 연-월-일 형식으로 입력해 주세요.', 'clarify')
    elif re.search(r'\d{4}|당시|작년|지난해|지난달',message):
        return result('적용 기준일을 연-월-일 형식으로 알려 주세요.', 'clarify')
    else:
        day = as_of
    rows = clauses()
    topics = {r['topic'] for r in rows if any(alias in message for alias in [r['topic'],*r.get('aliases',[])])}
    if not topics and re.search(r'예약|준비물',message) and not re.search(
            r'호텔|병원|항공|식당|기차|숙박|여행|대출|지원금|청약|자격|취소|수수료|비용|시간|변경|전화번호',message):
        topics.add('상담 예약 준비물')
    if not topics and match and state.get('topic')=='policy' and not re.search(r'지원|자격|대출|청약',message):
        topics.add(state.get('policy_topic'))
    if len(topics)>1:
        return result('확인할 제도나 항목을 하나씩 알려 주세요.', 'clarify')
    if not topics:
        return None
    topic = topics.pop()
    state.update(topic='policy',policy_topic=topic)
    found = [r for r in rows if r['topic']==topic and r['from']<=str(day) and
             (not r['until'] or str(day)<r['until'])]
    if not found or day>as_of or len({(r['document'],r['article']) for r in found})!=len(found):
        return None
    citations, lines = [], []
    for row in found[:5]:
        citations.append(dict(type='policy',source=row['document'],article=row['article'],effective=row['from'],
                         as_of=str(day),ref=row['id'],url='/v1/policies/'+row['id']))
        lines += [row['text'],f"{row['document']} {row['article']} · 시행일 {row['from']} · 조회 기준 {day}"]
    return result('\n'.join(lines),citations=citations)


def result(answer, reason='end_turn', citations=None, **fields):
    return dict(answer=answer, finish_reason=reason, citations=citations or [],
                escalated=reason=='escalated', **fields)


def price(message, state, data, report=False):
    if re.search(r'전세|월세|보증금|실거주|계약서|매물|수수료|전망|예측|세금|상가|오피스텔|빌라|추천',message):
        return None
    regions = data['regions']
    named = [name for name in regions if name in message]
    unknown = [m for m in re.findall(r'([가-힣]{1,8}(?:구|군))(?=에서|의|는|은|와|과|랑|도|\s|[?,.]|$)', message)
               if m not in regions and m != '친구']
    if unknown:
        return result('조회 가능한 지역은 '+', '.join(regions)+'입니다. 지역을 선택해 주세요.', 'clarify')
    if len(named) > 1 and not report:
        return result('여러 지역을 함께 보려면 지역 비교를 선택해 주세요.', 'clarify')
    area = re.search(r'(-?\d+(?:\.\d+)?)\s*(?:㎡|제곱미터|m²|m2)', message)
    months = re.search(r'(-?\d+)\s*(?:개월|달)', message)
    if months and not 1 <= int(months[1]) <= 24:
        return result('조회 기간은 1~24개월로 입력해 주세요.', 'clarify')
    if area and not 0 < Decimal(area[1]) < 10000:
        return result('전용면적을 0보다 큰 제곱미터 값으로 입력해 주세요.', 'clarify')
    if re.search(r'\d{4}[-년./]|지난주|작년|지난달|평형|\d\s*평\b', message):
        return result('거래 기간은 자료 기준일로부터 최근 1~24개월, 면적은 ㎡로 입력해 주세요.', 'clarify')
    if '지역별' in message and not report:
        return result('비교할 지역을 선택해 주세요.', 'clarify')
    names = {row['complex'] for row in data['rows']}
    complex_name = next((n for n in sorted(names,key=len,reverse=True) if n in message), None)
    if re.search(r'전체\s*단지',message):
        state.pop('complex', None)
    elif complex_name:
        state['complex'] = complex_name
    elif re.search(r'가상단지\w|[가-힣A-Za-z0-9]+아파트|래미안|자이|힐스테이트', message):
        return result('수집된 단지명과 일치하지 않습니다. 단지 목록에서 선택해 주세요.', 'clarify')
    if area:
        state['area'] = area[1]
    elif re.search(r'전체\s*면적|모든\s*면적', message):
        state.pop('area', None)
    if months:
        state['months'] = int(months[1])
    if len(named) == 1:
        state['region'] = named[0]
    state['topic'] = 'price'
    selected = (named or list(regions)) if report else [state.get('region')]
    if not all(name in regions for name in selected):
        return result('어느 지역의 거래를 볼까요? '+', '.join(regions), 'clarify')
    day = date.fromisoformat(data['as_of'])
    period = state.get('months', 3)
    year, mo = divmod(day.year*12+day.month-1-period, 12)
    lower = date(year, mo+1, min(day.day,calendar.monthrange(year,mo+1)[1]))
    note = f" · 수집 시작 {data['coverage_from']}" if lower.isoformat() < data['coverage_from'] else ''
    lines, cards = [], []
    for name in selected:
        rows = trade_lookup(data['rows'],regions[name],day,period,state.get('complex'),
                            Decimal(state['area']) if state.get('area') else None, limit=None)
        conditions = ' · '.join(filter(None,[state.get('complex'), state.get('area','')+'㎡' if 'area' in state else None]))
        lines.append(f"{name} · 최근 {period}개월 · 수집 자료 {len(rows)}건"+(' · '+conditions if conditions else '')+note)
        if report and rows:
            amounts = [r['amount_krw'] for r in rows]
            lines.append(f'최저 {min(amounts):,}원 · 최고 {max(amounts):,}원')
        elif rows:
            for r in rows[:20]:
                cards.append(dict(region=name, **r))
                lines.append(f"{r['contract_date']}  {r['complex']} {r['area_m2']}㎡  {r['amount_krw']:,}원")
            if len(rows)>20:
                lines.append('최근 거래 20건을 표시합니다.')
        else:
            lines.append('조건에 해당하는 자료가 없습니다. 기간을 늘리거나 전체 면적으로 조회해 주세요.')
    lines.append(f"출처  {data['source']} · 기준 {day}")
    return result('\n'.join(lines),citations=[dict(type='data',source=data['source'],as_of=str(day),
                  ref=data['batch_id'])],trades=cards)
