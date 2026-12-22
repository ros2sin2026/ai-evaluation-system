"""Publish a complete multi-region MOLIT snapshot using the decoded data.go.kr key."""
import argparse
import calendar
import json
import os
import tempfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from evidence import REGIONS

ENDPOINT = 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade'


def parse_page(body, region, month):
    doc = ET.fromstring(body)
    if doc.findtext('./header/resultCode', '').strip() not in ('00', '000'):
        raise ValueError('공공데이터 API 응답 오류. 키와 이용 승인을 확인하세요.')
    total = int(doc.findtext('./body/totalCount'))
    items = doc.findall('./body/items/item')
    rows = []
    for item in items:
        def field(key):
            return (item.findtext(key) or '').strip()
        if field('cdealType') or field('cdealDay'):
            continue
        day = date(int(field('dealYear')), int(field('dealMonth')), int(field('dealDay')))
        amount = int(field('dealAmount').replace(',','')) * 10000
        if (amount <= 0 or not field('aptNm') or day.strftime('%Y%m') != month
                or field('sggCd') != region or not 0 < Decimal(field('excluUseAr')) < 10000):
            raise ValueError('거래 원천의 지역·날짜·단위 검증 실패')
        rows.append(dict(region=region, complex=field('aptNm'), area_m2=field('excluUseAr'),
                         amount_krw=amount, contract_date=str(day)))
    return total, len(items), rows


def collect(key, months, today):
    if not 1 <= months <= 24:
        raise ValueError('수집 범위는 1~24개월입니다.')
    rows = []
    start = today.replace(day=1)
    for offset in range(months):
        if offset:
            start = (start-timedelta(days=1)).replace(day=1)
        month = start.strftime('%Y%m')
        for region in REGIONS.values():
            seen = 0
            expected = None
            for page in range(1, 10001):
                query = urlencode(dict(serviceKey=key, LAWD_CD=region, DEAL_YMD=month,
                                       pageNo=page,numOfRows=1000))
                with urlopen(ENDPOINT+'?'+query,timeout=20) as response:
                    total, count, values = parse_page(response.read(),region,month)
                if expected not in (None,total) or seen+count > total:
                    raise ValueError('수집 중 원천 건수가 변경되었습니다. 다시 수집하세요.')
                expected = total
                seen += count
                rows.extend(values)
                if seen == total:
                    break
                if count == 0:
                    raise ValueError('불완전한 페이지')
            else:
                raise ValueError('수집 페이지 상한 초과')
    return dict(source='국토교통부 아파트 매매 실거래가',regions=REGIONS, rows=rows,
                as_of=str(today),coverage_from=str(start))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--months',type=int,default=3)
    args = parser.parse_args()
    key = os.getenv('DATA_GO_KR_KEY')
    if not key:
        parser.error('DATA_GO_KR_KEY에 디코딩된 공공데이터 활용 키가 필요합니다.')
    try:
        snapshot = collect(key,args.months,date.today())
        with tempfile.NamedTemporaryFile(dir=args.output.parent,mode='w',encoding='utf-8',delete=False) as temp:
            json.dump(snapshot,temp,ensure_ascii=False)
        os.replace(temp.name,args.output)
    except Exception as exc:
        parser.exit(1,f'배치 실패 ({type(exc).__name__}). 이전 배치가 유지됩니다.\n')
