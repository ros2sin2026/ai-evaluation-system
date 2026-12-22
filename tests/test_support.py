import base64
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import _path
import support
from alerts import notifications
from evidence import catalog
from import_trades import parse_page
import test_handoff


class ServiceTests(unittest.TestCase):
    call = test_handoff.HandoffTest.call

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(support,'DB',Path(directory.name)/'service.db'))
        self.enterContext(patch.dict(os.environ,{},clear=True))
        self.enterContext(patch.object(support.Handler,'log_message',lambda *args:None))
        support.initialize()
        headers, convo = self.call('/v1/conversation')
        self.session = convo['session_id']
        self.customer = {'Cookie':headers.split('Set-Cookie: ')[1].split(';')[0]}

    def chat(self,message,**fields):
        return self.call('/v1/chat',dict(message=message,**fields),self.customer)[1]

    def test_policy_revision_and_future(self):
        old = self.chat('2026-10-31 상담 예약 준비물')
        self.assertEqual(old['citations'][0]['ref'],'reservation-v1')
        new = self.chat('2026-11-01 기준은요?')
        self.assertEqual(new['citations'][0]['ref'],'reservation-v2')
        self.assertEqual(self.chat('2028-01-01 상담 예약 준비물')['finish_reason'],'no_evidence')

    def test_unsupported_questions_and_negated_escalation(self):
        self.chat('상담원 연결하지 마세요')
        self.assertEqual(self.call('/v1/tickets',headers=self.customer)[1],[])
        self.assertEqual(self.chat('강남구 전세 시세')['finish_reason'],'no_evidence')
        self.assertTrue(self.chat('호텔 예약 준비물')['escalated'])

    def test_region_and_filter_corrections(self):
        self.assertEqual(len(self.chat('강남구는 84㎡ 얼마예요?')['trades']),1)
        self.assertIn('610,000,000',self.chat('59㎡는요?')['answer'])
        self.assertEqual(len(self.chat('전체 면적 거래')['trades']),2)
        self.assertEqual(self.chat('송파구 시세')['finish_reason'],'clarify')
        self.assertEqual(self.chat('강남구와 서초구 시세')['finish_reason'],'clarify')
        self.assertIn('최저',self.chat('강남구와 서초구 비교')['answer'])

    def test_request_replay_and_conflict(self):
        first = self.chat('상담원 연결',request_id='first')
        self.assertEqual(self.chat('상담원 연결',request_id='first'),first)
        self.assertEqual(self.chat('정책',request_id='first')['code'],'request_conflict')
        self.assertEqual(len(self.call('/v1/history',headers=self.customer)[1]),1)

    def test_sensitive_input_and_feedback(self):
        with patch.dict(os.environ,{'APIM_CHAT_URL':'https://test.invalid'}), patch.object(support,'classify') as model:
            msg = '010-1234-9876'
            turn = self.chat(msg)
            self.chat('기타문의',options={'sensitivity':'sensitive'})
            model.assert_not_called()
        history = self.call('/v1/history',headers=self.customer)[1]
        self.assertNotIn(msg,str(history))
        body = dict(turn_id=turn['turn_id'],rating='up')
        self.assertIn('404',self.call('/v1/feedback',body)[0])
        self.assertIn('202',self.call('/v1/feedback',body,self.customer)[0])

    def test_distinct_sessions_and_options(self):
        self.assertIn('404',self.call('/v1/chat',dict(message='문의',session_id=self.session))[0])
        self.assertEqual(self.chat('문의',options={'mode':'other'})['code'],'invalid_request')
        self.assertEqual(self.chat('x'*4001)['code'],'invalid_request')

    def test_subscription_and_threshold(self):
        path = '/v1/alerts/subscriptions'
        sub = dict(region='강남구',threshold_pct=10)
        self.assertIn('400',self.call(path,sub,self.customer)[0])
        sub['confirmed'] = True
        self.assertIn('201',self.call(path,sub,self.customer)[0])
        self.assertEqual(self.call('/v1/alerts',headers=self.customer)[1]['subscriptions'],[['강남구',10]])
        self.assertEqual(self.call('/v1/alerts')[1]['subscriptions'],[])
        data = dict(catalog(), rows=[dict(region='11680',contract_date='2026-11-17',amount_krw=100),
                                    dict(region='11680',contract_date='2026-11-23',amount_krw=110)])
        self.assertEqual(notifications(data,[('강남구',10)])[0]['change'],10)
        self.assertEqual(notifications(data,[('강남구',11)]),[])

    def test_cancel_before_commit(self):
        entered,release = threading.Event(),threading.Event()
        def slow(message):
            entered.set()
            release.wait(4)
            return 'unknown'
        values = []
        with patch.dict(os.environ,{'APIM_CHAT_URL':'https://test.invalid','APIM_MODEL':'test'}), patch.object(support,'classify',slow):
            thread = threading.Thread(target=lambda:values.append(self.chat('모르겠어요')))
            thread.start()
            try:
                self.assertTrue(entered.wait(2))
                url = '/v1/chat/'+self.session+'/cancel'
                self.assertTrue(self.call(url,{},self.customer)[1]['cancelled'])
                thread.join(1)
                self.assertFalse(thread.is_alive())
            finally:
                release.set()
                thread.join(4)
        self.assertEqual(values[0]['code'],'cancelled')
        self.assertEqual(self.call('/v1/history',headers=self.customer)[1],[])

    def test_authentication_and_account_switch(self):
        with patch.dict(os.environ,{'AUTH_MODE':'appservice'}):
            self.assertIn('401',self.call('/v1/conversation')[0])
            aad = {'X-MS-CLIENT-PRINCIPAL-IDP':'aad','X-MS-CLIENT-PRINCIPAL-ID':'test-a'}
            first, _ = self.call('/v1/chat',{'message':'상담원 연결'},aad)
            cookie = first.split('Set-Cookie: ')[1].split(';')[0]
            other = dict(aad,Cookie=cookie)
            other['X-MS-CLIENT-PRINCIPAL-ID']='test-b'
            self.assertEqual(self.call('/v1/history',headers=other)[1],[])
            self.assertIn('403',self.call('/v1/operator/tickets',headers=aad)[0])
            claims = {'role_typ':'roles','claims':[{'typ':'roles','val':'Support.Operator'}]}
            aad['X-MS-CLIENT-PRINCIPAL']=base64.b64encode(json.dumps(claims).encode()).decode()
            self.assertIn('200',self.call('/v1/operator/tickets',headers=aad)[0])

    def test_rate_limit_and_readiness(self):
        for n in range(20):
            self.chat('강남구 시세',request_id=str(n))
        self.assertEqual(self.chat('시세')['code'],'rate_limited')
        self.assertIn('turn_id',self.chat('강남구 시세',request_id='0'))
        with patch.dict(os.environ,{'TRADE_SNAPSHOT':'/no/such/snapshot'}):
            self.assertIn('503',self.call('/readyz')[0])
            self.assertIn('200',self.call('/healthz')[0])
            self.assertTrue(self.call('/v1/chat',{'message':'상담원 연결'})[1]['escalated'])

    def test_official_trade_unit_and_cancelled_rows(self):
        fields='<dealYear>2026</dealYear><dealMonth>11</dealMonth><dealDay>3</dealDay><sggCd>11680</sggCd><aptNm>A</aptNm><dealAmount>82,500</dealAmount><excluUseAr>84.5</excluUseAr>'
        xml='<response><header><resultCode>000</resultCode></header><body><totalCount>2</totalCount><items><item>'+fields+'</item><item>'+fields+'<cdealType>O</cdealType></item></items></body></response>'
        total,count,rows = parse_page(xml,'11680','202611')
        self.assertEqual((total,count,len(rows),rows[0]['amount_krw']),(2,2,1,825000000))
