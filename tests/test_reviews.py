import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch

import _path
import ai_review
import appeals
import mvp
import mvp_search
import records
import reviews
import support
import test_handoff


class ReviewTests(unittest.TestCase):
    call = test_handoff.HandoffTest.call

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{},clear=True))
        self.enterContext(patch.object(reviews,'REVIEW_DB',Path(folder)/'reviews.db'))
        self.enterContext(patch.object(support,'Handler',reviews.ReviewHandler))
        self.enterContext(patch.object(reviews.ReviewHandler,'log_message',lambda *args:None))
        reviews.FAILURES.clear()
        reviews.prepare_reviews()
        with reviews.connect(True) as db:
            self.codes = [reviews.add_employee(db,'시험',*row) for row in (
                ('A1','관리자','인사팀',None,True),('E1','이평가','지원팀'),('E2','최평가','품질팀'),
                ('K1','김하늘','지원팀'),('K2','김하늘','품질팀'))]
        self.admin,self.lee,self.choi,self.kim,self.kim2 = map(self.login,self.codes)

    def login(self,code):
        return {'Authorization':'Bearer '+self.call('/login',dict(code=code))[1]['token']}

    def ok(self,path,data=None,headers=None):
        head,value = self.call(path,data,headers)
        self.assertIn(' 200 ',head.splitlines()[0],value)
        return value

    def denied(self,status,path,data=None,headers=None):
        self.assertIn(str(status),self.call(path,data,headers)[0].splitlines()[0],path)

    def submit(self,who,result='성과',**extra):
        return self.ok('/submit',dict(answers=['사칭','팀','하반기','목표',result,'협업','개선점','다음'],**extra),who)['id']

    def assign(self,employee,evaluator):
        return self.ok('/admin/assign',dict(employee=employee,evaluator=evaluator),self.admin)

    def test_review_flow(self):
        self.assign(4,2)
        number = self.submit(self.kim)
        row, = self.ok('/reviews',headers=self.lee)
        self.assertNotIn('answers',row)
        detail = self.ok('/review',dict(id=number),self.lee)
        self.assertEqual(detail['answers'][0],'김하늘')  # 이름은 명부를 따른다.
        body = dict(id=number,scores=[3,4,5],note=' 피드백 ')
        self.denied(400,'/decision',dict(body,scores=[0,4,3]),self.lee)
        self.denied(400,'/decision',dict(body,scores=[True,4,3]),self.lee)
        self.assertEqual(self.ok('/decision',dict(body,reviewer='사칭'),self.lee)['versions'][0]['reviewer'],'이평가')
        self.denied(409,'/decision',body,self.lee)
        mine, = self.ok('/mine',headers=self.kim)
        self.assertEqual(mine['decision'],dict(scores=[3,4,5],note='피드백'))
        self.assertNotIn('reviewer',mine)

    def test_only_assigned_evaluator(self):
        self.assign(4,2)
        number = self.submit(self.kim)
        body = dict(id=number,scores=[3,4,5],note='x')
        for who in (self.choi,self.admin,self.kim,self.kim2):
            self.assertEqual(self.ok('/reviews',headers=who),[])
            self.denied(404,'/review',dict(id=number),who)
            self.denied(404,'/decision',body,who)
            self.denied(404,'/mvp/select',dict(id=number,reason='열 글자가 넘는 사유입니다'),who)
        self.assertEqual(self.ok('/mine',headers=self.kim2),[])  # 동명이인
        self.assign(4,3)
        self.denied(404,'/review',dict(id=number),self.lee)
        self.ok('/review',dict(id=number),self.choi)
        self.denied(400,'/admin/assign',dict(employee=4,evaluator=4),self.admin)

    def test_login_required_and_admin_only(self):
        for path in ('/me','/mine','/rubric','/reviews','/mvp','/draft','/admin/data'):
            self.denied(401,path)
        posts = ('/admin/employee','/admin/employee/update','/admin/code','/admin/assign','/admin/link','/rubric')
        for path in posts:
            self.denied(401,path,{})
            self.denied(403,path,{},self.lee)
        self.denied(403,'/admin/data',headers=self.lee)
        self.denied(401,'/me',headers={'Authorization':'Bearer '+self.codes[0]})  # 코드는 토큰이 아니다.

    def test_shared_key_removed(self):
        with sqlite3.connect(reviews.REVIEW_DB) as db:
            db.executescript("CREATE TABLE settings(name TEXT,value TEXT);INSERT INTO settings VALUES('operator_key','shared')")
        reviews.prepare_reviews()
        self.denied(401,'/reviews',headers={'Authorization':'Bearer shared'})
        with sqlite3.connect(reviews.REVIEW_DB) as db:
            self.assertFalse(db.execute('SELECT * FROM settings').fetchall())

    def test_code_reissue_and_leave(self):
        code = self.ok('/admin/code',dict(id=4),self.admin)['code']
        self.denied(401,'/me',headers=self.kim)
        self.denied(401,'/login',dict(code=self.codes[3]))
        kim = self.login(code)
        info = dict(id=4,name='김하늘',team='지원팀',account='',admin=False,active=False)
        self.ok('/admin/employee/update',info,self.admin)
        self.denied(401,'/me',headers=kim)
        self.denied(401,'/login',dict(code=code))
        self.denied(409,'/admin/employee/update',dict(info,id=1,name='관리자'),self.admin)  # 마지막 관리자

    def test_session_expiry(self):
        now = reviews.time.time()
        with patch.object(reviews.time,'time',lambda:now+reviews.IDLE_SECONDS+1):
            self.denied(401,'/me',headers=self.kim)
        self.ok('/logout',dict(done=True),self.lee)
        self.denied(401,'/me',headers=self.lee)

    def test_login_limit(self):
        for _ in range(reviews.FAIL_LIMIT):
            self.denied(401,'/login',dict(code='wrong'))
        self.denied(429,'/login',dict(code=self.codes[3]))
        self.ok('/me',headers=self.kim)  # 이미 로그인한 사람은 막지 않는다.
        now = reviews.time.monotonic()
        with patch.object(reviews.time,'monotonic',lambda:now+reviews.FAIL_WINDOW+1):
            self.ok('/login',dict(code=self.codes[3]))

    def test_audit(self):
        self.assign(4,2)
        number = self.submit(self.kim,'비밀 성과')
        self.ok('/review',dict(id=number),self.lee)
        log = self.ok('/admin/data',headers=self.admin)['audit']
        self.assertEqual([r['action'] for r in log[:3]],['답변 열람','자기평가 제출','담당 배정'])
        self.assertEqual((log[0]['actor'],log[0]['address']),('이평가(E1)','127.0.0.1'))
        self.assertNotIn('비밀',json.dumps(log,ensure_ascii=False))
        with sqlite3.connect(reviews.REVIEW_DB) as db:
            for sql in ('DELETE FROM audit_log',"UPDATE audit_log SET actor='x'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)

    def test_draft(self):
        self.ok('/draft',dict(answers=['김하늘','지원팀']),self.kim)
        self.assertEqual(self.ok('/draft',headers=self.kim)['answers'],['김하늘','지원팀'])
        self.assertEqual(self.ok('/draft',headers=self.kim2)['answers'],[])
        self.denied(400,'/draft',dict(answers=['x'*61]),self.kim)
        self.submit(self.kim)
        self.assertEqual(self.ok('/draft',headers=self.kim)['answers'],[])

    def test_mvp(self):
        self.assign(4,2)
        self.assign(5,3)
        mine,other = self.submit(self.kim,'고객 불만을 30% 줄였습니다.'),self.submit(self.kim2,'고객 불만을 90% 줄였습니다.')
        found = self.ok('/mvp/search',dict(query='고객 불만을 줄인 직원'),self.lee)
        self.assertEqual([c['id'] for c in found['candidates']],[mine])  # 담당 밖 직원은 나오지 않는다.
        self.assertEqual(found['candidates'][0]['evidence'][0]['quote'],'고객 불만을 30% 줄였습니다.')
        self.assertTrue(self.ok('/mvp/search',dict(query='MVP 추천해줘'),self.lee)['by_rubric'])
        self.assertFalse(self.ok('/mvp/search',dict(query='주택 청약'),self.lee)['candidates'])
        pick = dict(id=mine,reason='고객 불만 감소 사례가 구체적입니다.')
        self.denied(409,'/mvp/select',pick,self.lee)  # 평가 확정 전
        self.ok('/decision',dict(id=mine,scores=[4,4,4],note='좋음'),self.lee)
        self.denied(400,'/mvp/select',dict(pick,reason='짧음'),self.lee)
        self.assertEqual(self.ok('/mvp/select',pick,self.lee)['number'],'K1')
        self.assertEqual(self.ok('/mvp',headers=self.choi),[])
        self.assertEqual(self.ok('/admin/data',headers=self.admin)['mvps'][0]['evaluator'],'이평가')

    def test_mvp_search_bias(self):
        def answers(result): return ['','','','',result,'-','-','']
        short,long = '고객 불만을 줄였습니다.',' '.join(['고객 불만을 줄였습니다.']+['여러 가지 다양한 일을 열심히 했습니다.']*20)
        found = mvp_search.search([(1,answers(long)),(2,answers(short))],'고객 불만','')
        self.assertEqual({k for k,_ in found},{1,2})
        boast = mvp_search.search([(1,answers('선택: 목표 초과 달성\n맡은 일을 했습니다'))],'목표 초과 달성','')
        self.assertEqual(boast,[])  # 스스로 고른 항목만으로는 후보가 되지 않는다.
        many = mvp_search.search([(1,answers('고객 불만 감소. '*10))],'고객 불만','')
        self.assertEqual(len(many[0][1]),2)

    def test_rubric_version(self):
        policy = dict(revision=1,name='품질팀 공개 기준',body='# 품질 검증\n오류율의 변화를 기록하세요.')
        self.assign(4,2)
        number = self.submit(self.kim,revision=1)
        self.denied(400,'/rubric',dict(policy,body='빈 문서'),self.admin)
        self.assertEqual(self.ok('/rubric',policy,self.admin)['revision'],2)
        self.denied(409,'/rubric',policy,self.admin)
        self.denied(409,'/submit',dict(answers=['a']*8,revision=1),self.kim)
        self.assertEqual(self.ok('/guide',dict(query='품질 검증'),self.kim)['citations'][0]['quote'],'오류율의 변화를 기록하세요.')
        old = self.ok('/review',dict(id=number),self.lee)
        self.assertEqual((old['revision'],old['evidence'][2][0]['title']),(1,'협업 · 소통'))

    def test_guide_boundary(self):
        for question in ['주택 청약','승진 평가 기준','연봉 인상률']:
            result = self.call('/guide',dict(query=question),self.kim)[1]
            self.assertEqual(result['finish_reason'],'no_evidence')
            self.assertFalse(result['citations'])
        for question,section in [('협업은 어떻게 평가하나요?',2),('문제 해결',3),('점수 기준',5)]:
            result = self.call('/guide',dict(query=question),self.kim)[1]
            self.assertEqual(result['citations'][0]['section'],section)

    def test_migration_and_link(self):
        with sqlite3.connect(reviews.REVIEW_DB) as db:
            db.executescript("""PRAGMA foreign_keys=OFF; DROP TABLE reviews; CREATE TABLE reviews(
                id INTEGER PRIMARY KEY, receipt TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
                answers TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP, decision TEXT);
                INSERT INTO reviews(receipt,owner,answers) VALUES('r','','["김하늘","팀","기간","","","","",""]');""")
        reviews.prepare_reviews()
        reviews.prepare_reviews()
        self.assertEqual(len(list((reviews.REVIEW_DB.parent/'backups').iterdir())),1)
        old, = self.ok('/admin/data',headers=self.admin)['unlinked']
        self.ok('/admin/link',dict(review=old['id'],employee=4),self.admin)
        self.denied(409,'/admin/link',dict(review=old['id'],employee=5),self.admin)
        self.assertEqual(len(self.ok('/mine',headers=self.kim)),1)

    def test_backup_restore_purge(self):
        self.submit(self.kim)
        saved = reviews.backup()
        self.assertEqual(saved.stat().st_mode&0o777,0o600)
        self.submit(self.kim2)
        reviews.restore(saved)
        self.assertEqual(len(self.ok('/mine',headers=self.login(self.codes[3]))),1)
        bad = saved.with_name('bad.sqlite3')
        bad.write_bytes(b'broken')
        with self.assertRaises(ValueError):
            reviews.restore(bad)
        self.assertEqual(reviews.purge('2000-01-01',True),0)
        self.assertEqual(reviews.purge('2999-01-01'),1)
        self.assertEqual(len(self.ok('/mine',headers=self.login(self.codes[3]))),1)
        self.assertEqual(reviews.purge('2999-01-01',True),1)

    def test_demo_roster_and_mvp(self):
        import demo_roster
        import seed_demo
        count = seed_demo.seed()
        self.assertEqual((count,seed_demo.seed()),(len(seed_demo.ROWS),0))
        with reviews.connect(True) as db:
            linked,code = demo_roster.enroll(db)
        with reviews.connect(True) as db:
            self.assertEqual(demo_roster.enroll(db),(0,None))
        self.assertEqual(linked,count)
        who = self.login(code)
        rows = self.ok('/reviews',headers=who)
        self.assertEqual(len(rows),count)
        self.assertTrue(all(r['name'].startswith('[가상]') for r in rows))
        for query,name in [('장애 복구 시간을 단축한 직원','이도윤'),('첫 응답 시간','김하늘'),('경비 정산 반려','최가온'),('가입 완료율','박서진'),('재고 오차율','배현우'),('신규 제휴사','서지율')]:
            found = self.ok('/mvp/search',dict(query=query),who)['candidates']
            self.assertIn(name,found[0]['name'],query)

    def test_mvp_default_uses_review_criteria_only(self):
        import seed_demo
        seed_demo.seed()
        self.assign(4,2)
        self.submit(self.kim,'급여 지급일과 휴가 신청을 안내했습니다.')
        with patch.object(mvp_search,'search',return_value=[]) as search:
            self.ok('/mvp/search',dict(query=''),self.lee)
        self.assertIn('협업',search.call_args.args[2])
        self.assertNotIn('급여',search.call_args.args[2])

    def test_demo_preserves_custom_policy(self):
        import seed_demo
        self.ok('/rubric',dict(name='별도 규정',revision=1,body='# 성과\n목표와 비교합니다.'),self.admin)
        with self.assertRaises(ValueError):
            seed_demo.seed()

    def test_microsoft_account(self):
        with reviews.connect(True) as db:
            reviews.add_employee(db,'시험','M1','박바다','지원팀','Sea@Example.com')
        with patch.dict(os.environ,{'AUTH_MODE':'appservice'}):
            def who(identity,name): return {'X-MS-CLIENT-PRINCIPAL-IDP':'aad','X-MS-CLIENT-PRINCIPAL-ID':identity,'X-MS-CLIENT-PRINCIPAL-NAME':name}
            self.assertEqual(self.ok('/me',headers=who('id-1','sea@example.com'))['number'],'M1')
            self.assertEqual(self.ok('/me',headers=who('id-1','renamed@example.com'))['number'],'M1')
            self.denied(403,'/me',headers=who('id-2','sea@example.com'))  # 재사용된 이메일
            self.denied(403,'/me',headers=who('id-3','nobody@example.com'))
            self.denied(401,'/me',headers=self.admin)

    def test_pages_and_public_bind(self):
        for path in reviews.FILES:
            with patch.object(reviews.ReviewHandler,'reply',autospec=True) as reply:
                with self.assertRaises(Exception):
                    self.call(path)  # reply를 가로채므로 응답 본문은 없다.
            self.assertEqual(reply.call_args.args[1],200,path)
        self.assertIn("frame-ancestors 'none'",self.call('/healthz')[0])
        with patch.dict(os.environ,{'HOST':'0.0.0.0'}), self.assertRaises(SystemExit):
            mvp.serve()

    def cycle(self,**extra):
        return self.ok('/admin/cycle',dict(dict(name='하반기',starts='2027-01-01',ends='2027-01-10',decide_ends='2027-01-20',appeal_days=5),**extra),self.admin)['id']

    @contextmanager
    def day(self,value):
        fixed = lambda: date.fromisoformat(value)
        with patch.object(records,'today',fixed), patch.object(reviews,'today',fixed), patch.object(appeals,'today',fixed):
            yield

    def decided(self,scores=(3,3,3)):
        self.assign(4,2)
        number = self.submit(self.kim)
        self.ok('/decision',dict(id=number,scores=list(scores),note='처음 의견'),self.lee)
        return number

    def test_cycle_deadlines(self):
        self.assign(4,2)
        first = self.submit(self.kim)
        second = self.cycle()
        body = dict(answers=['a']*8)
        self.denied(409,'/submit',body,self.kim)  # 기본 회차에 이미 제출
        with self.day('2026-12-31'):
            self.assertEqual(self.ok('/status',headers=self.kim)['next']['name'],'하반기')
        with self.day('2027-01-10'):
            number = self.ok('/submit',body,self.kim)['id']
            self.assertNotEqual(number,first)
            self.denied(409,'/submit',body,self.kim)
            rows = self.ok('/reviews',headers=self.lee)  # 담당 배정이 새 회차로 복사된다.
            self.assertEqual({r['cycle'] for r in rows},{1,second})
        with self.day('2027-01-11'):
            self.denied(409,'/submit',body,self.kim2)
            self.denied(409,'/withdraw',dict(id=number),self.kim)
            self.assertEqual(self.ok('/status',headers=self.kim2)['state'],'평가 중')
        decision = dict(id=number,scores=[3,3,3],note='x')
        with self.day('2027-01-21'):
            self.denied(409,'/decision',decision,self.lee)
        with self.day('2027-01-20'):
            self.ok('/decision',decision,self.lee)

    def test_cycle_validation(self):
        base = dict(name='하반기',starts='2027-01-01',ends='2027-01-10',decide_ends='2027-01-20',appeal_days=5)
        for bad in (dict(ends='2026-12-31'),dict(decide_ends='2027-01-09'),dict(starts=''),dict(appeal_days=0),dict(name=' ')):
            self.denied(400,'/admin/cycle',dict(base,**bad),self.admin)
        self.denied(403,'/admin/cycle',base,self.lee)
        number = self.cycle()
        self.denied(409,'/admin/cycle',dict(base,starts='2027-01-10',ends='2027-01-15'),self.admin)
        self.assertEqual(self.cycle(id=number,ends='2027-01-12'),number)
        with self.day('2027-01-05'):
            self.submit(self.kim)
            self.denied(409,'/admin/cycle',dict(base,id=number,starts='2027-01-06'),self.admin)
            # 제출이 시작된 회차의 평가 기준은 바뀌지 않는다.
            self.ok('/rubric',dict(name='새 기준',revision=1,body='# 새 항목\n새 본문입니다.'),self.admin)
            self.assertEqual(self.ok('/rubric',headers=self.kim)['revision'],1)
            self.assertEqual(self.ok('/rubric/latest',headers=self.admin)['revision'],2)
            self.denied(409,'/admin/cycle',dict(base,id=number,latest=True),self.admin)

    def test_withdraw_and_resubmit(self):
        self.assign(4,2)
        number = self.submit(self.kim,'처음 성과')
        self.denied(404,'/withdraw',dict(id=number),self.kim2)
        self.ok('/withdraw',dict(id=number),self.kim)
        self.assertEqual(self.ok('/draft',headers=self.kim)['answers'][4],'처음 성과')
        self.assertEqual(self.ok('/reviews',headers=self.lee),[])
        self.denied(404,'/review',dict(id=number),self.lee)
        self.assertEqual(self.ok('/mvp/search',dict(query='처음 성과'),self.lee)['searched'],0)
        self.assertEqual(self.submit(self.kim,'고친 성과'),number)
        self.ok('/decision',dict(id=number,scores=[3,3,3],note='x'),self.lee)
        self.denied(409,'/withdraw',dict(id=number),self.kim)

    def test_correction_keeps_history(self):
        number = self.decided()
        body = dict(id=number,scores=[4,3,3],note='고친 의견',reason='집계 오류를 바로잡았습니다.',version=1)
        self.denied(404,'/correct',body,self.choi)
        self.denied(400,'/correct',dict(body,reason='짧음'),self.lee)
        self.denied(400,'/correct',dict(body,scores=[3,3,3],note='처음 의견'),self.lee)
        self.assertEqual(len(self.ok('/correct',body,self.lee)['versions']),2)
        self.denied(409,'/correct',dict(body,scores=[5,5,5]),self.lee)  # 옛 버전을 보고 고침
        mine, = self.ok('/mine',headers=self.kim)
        self.assertEqual(mine['decision'],dict(scores=[4,3,3],note='고친 의견'))
        self.assertEqual([(v['kind'],v['scores']) for v in mine['versions']],[('정정',[4,3,3]),('확정',[3,3,3])])
        self.assertNotIn('이평가',json.dumps(mine,ensure_ascii=False))

    def test_appeal_accepted(self):
        number = self.decided()
        body = dict(review=number,reason='고객 불만 감소 실적이 빠졌습니다.')
        self.denied(404,'/appeal',body,self.kim2)
        self.ok('/appeal',body,self.kim)
        self.denied(409,'/appeal',body,self.kim)
        seen = self.ok('/review',dict(id=number),self.lee)
        self.assertTrue(seen['locked'])
        self.assertNotIn('빠졌습니다',json.dumps(seen,ensure_ascii=False))  # 원래 평가자에게 내용은 숨긴다.
        self.denied(409,'/correct',dict(id=number,scores=[5,5,5],note='x',reason='열 글자가 넘는 사유입니다',version=1),self.lee)
        listed = self.ok('/admin/data',headers=self.admin)['appeals'][0]
        self.assertNotIn('reason',listed)
        for person in (2,4):  # 원래 평가자, 본인
            self.denied(409,'/admin/appeal',dict(id=listed['id'],handler=person),self.admin)
        self.denied(404,'/appeal/view',dict(id=listed['id']),self.choi)
        self.ok('/admin/appeal',dict(id=listed['id'],handler=3),self.admin)
        self.denied(409,'/appeal/cancel',dict(id=listed['id']),self.kim)
        self.assertEqual(self.ok('/appeal/view',dict(id=listed['id']),self.choi)['reason'],body['reason'])
        answer = dict(id=listed['id'],accept=True,answer='자료를 확인해 점수를 고쳤습니다.')
        self.denied(404,'/appeal/resolve',dict(answer,scores=[4,3,3],note='반영'),self.lee)
        self.denied(400,'/appeal/resolve',dict(answer,scores=[3,3,3],note='처음 의견'),self.choi)
        self.ok('/appeal/resolve',dict(answer,scores=[4,3,3],note='반영'),self.choi)
        self.denied(409,'/appeal/resolve',dict(answer,scores=[5,3,3],note='반영'),self.choi)
        mine, = self.ok('/mine',headers=self.kim)
        self.assertEqual((mine['decision']['scores'],mine['appeals'][0]['state'],mine['appeal_until']),([4,3,3],'인용',None))
        self.assertEqual(mine['versions'][1]['scores'],[3,3,3])

    def test_appeal_rejected_cancelled_and_late(self):
        number = self.decided()
        body = dict(review=number,reason='다시 확인해 주시기 바랍니다.')
        self.ok('/appeal',body,self.kim)
        first = self.ok('/admin/data',headers=self.admin)['appeals'][0]['id']
        self.ok('/appeal/cancel',dict(id=first),self.kim)
        self.ok('/appeal',body,self.kim)
        second = self.ok('/admin/data',headers=self.admin)['appeals'][0]['id']
        self.ok('/admin/appeal',dict(id=second,handler=3),self.admin)
        self.assign(4,3)  # 검토자가 담당 평가자가 되면 처리할 수 없다.
        answer = dict(id=second,accept=False,answer='기준에 맞게 평가되었습니다.')
        self.denied(409,'/appeal/resolve',answer,self.choi)
        self.assign(4,2)
        self.assertEqual(reviews.purge('2999-01-01'),0)  # 처리 중에는 삭제하지 않는다.
        self.ok('/appeal/resolve',answer,self.choi)
        self.assertEqual(self.ok('/mine',headers=self.kim)[0]['decision']['scores'],[3,3,3])
        self.denied(409,'/appeal',body,self.kim)
        with self.day('2099-01-01'):
            self.ok('/correct',dict(id=number,scores=[4,4,4],note='x',reason='열 글자가 넘는 사유입니다',version=1),self.lee)
            self.denied(409,'/appeal',body,self.kim)
        self.ok('/appeal',body,self.kim)  # 정정된 결과에는 새로 제기할 수 있다.
        self.assertEqual(reviews.purge('2999-01-01'),0)

    def test_two_separate_rags(self):
        self.denied(401,'/handbook/ask',dict(query='휴가'))
        self.denied(409,'/handbook/ask',dict(query='휴가'),self.kim)
        body = dict(name='내부 규정',revision=0,body='# 휴가 신청\n휴가는 3일 전에 신청합니다.')
        self.denied(403,'/admin/handbook',body,self.lee)
        self.ok('/admin/handbook',body,self.admin)
        self.denied(409,'/admin/handbook',body,self.admin)
        self.assertEqual(self.ok('/handbook/ask',dict(query='휴가 신청'),self.kim)['document'],'내부 규정')
        self.assertFalse(self.ok('/handbook/ask',dict(query='협업'),self.kim)['citations'])
        self.assertFalse(self.ok('/guide',dict(query='휴가 신청'),self.kim)['citations'])
        self.assertEqual(self.ok('/rubric',headers=self.kim)['revision'],1)  # 평가 기준 버전은 그대로다.

    def test_demo_document_split(self):
        import seed_demo
        seed_demo.seed()
        criteria,rules = self.ok('/rubric',headers=self.kim),self.ok('/handbook/data',headers=self.kim)
        source = reviews.rag.index((reviews.ROOT/'data/demo_handbook.md').read_text(encoding='utf-8'))[0]
        self.assertEqual(len(criteria['sections'])+len(rules['sections']),len(source))
        self.assertIn('점수 · 등급과 평가 근거',[c['title'] for c in criteria['sections']])
        self.assertIn('급여 · 월급 지급일과 명세서',[c['title'] for c in rules['sections']])
        for path,doc in (('/guide',criteria),('/handbook/ask',rules)):
            for section in doc['sections']:
                with self.subTest(title=section['title']):
                    self.assertEqual(self.ok(path,dict(query=section['title']),self.kim)['citations'][0],section)
        for query,expected in [('이의 신청','5영업일'),('교육비 지원 한도','60만 원'),('재택근무','주 2일'),('출장비 정산','12만 원')]:
            self.assertIn(expected,self.ok('/handbook/ask',dict(query=query),self.kim)['answer'])

    def test_work_log_rag(self):
        source = '2026-10-05 응답 양식 개선: 고객 불만 유형별 양식 6종을 만듦\n2026-11-02, 배포 점검, 오류 3건을 찾음\n\n2026-03-01 상반기 업무'
        self.assertEqual(self.ok('/work/import',dict(text=source),self.kim),dict(added=3,skipped=0))
        self.assertEqual(self.ok('/work/import',dict(text=source),self.kim),dict(added=0,skipped=3))
        self.denied(400,'/work/import',dict(text='2026-12-01 정상\n날짜 없음'),self.kim)
        self.denied(400,'/work/import',dict(text='2026-02-30 없는 날짜'),self.kim)
        self.assertEqual(len(self.ok('/work',headers=self.kim)),3)  # 일부만 저장되지 않는다.
        found = self.ok('/work/search',dict(query='고객 불만을 줄인 일'),self.kim)['items']
        self.assertEqual([(i['day'],i['title']) for i in found],[('2026-10-05','응답 양식 개선')])
        recent = self.ok('/work/search',dict(query='내가 뭐 했지?',start='2026-07-01',end='2026-12-31'),self.kim)
        self.assertEqual((recent['recent'],[i['title'] for i in recent['items']]),(True,['배포 점검','응답 양식 개선']))
        self.assertFalse(self.ok('/work/search',dict(query='해외 영업'),self.kim)['items'])

    def test_work_log_is_private(self):
        self.assign(4,2)
        self.ok('/work/add',dict(day='2026-12-01',title='비공개 업무',body='비공개 내용'),self.kim)
        number = self.ok('/work',headers=self.kim)[0]['id']
        for who in (self.lee,self.admin,self.kim2):
            self.assertEqual(self.ok('/work',headers=who),[])
            self.assertEqual(self.ok('/work/search',dict(query='비공개 업무'),who)['searched'],0)
            self.denied(404,'/work/delete',dict(id=number),who)
        self.denied(401,'/work')
        review = self.submit(self.kim)
        for value in (self.ok('/review',dict(id=review),self.lee),self.ok('/admin/data',headers=self.admin),
                      self.ok('/mvp/search',dict(query='비공개 업무'),self.lee)['candidates']):
            self.assertNotIn('비공개',json.dumps(value,ensure_ascii=False))
        self.ok('/work/delete',dict(id=number),self.kim)
        self.assertEqual(self.ok('/work',headers=self.kim),[])

    def say(self,message,who=None):
        return self.ok('/agent/say',dict(text=message),who or self.kim)

    def test_agent_remembers_and_answers(self):
        with self.day('2026-12-22'):
            first = self.say('어제 배포 오류를 고쳤어')
            self.assertIn('12월 21일',first['body'])
            self.assertIn('숫자',first['body'])
            self.assertIn('덧붙였습니다',self.say('오류가 5건에서 1건으로 줄었어')['body'])
            self.assertIn('쓰기 좋습니다',self.say('12월 3일에 영업팀과 함께 고객 문의 40건을 분석했습니다')['body'])
            self.assertEqual(self.say('없음')['tool'],'기록')
            self.say('작년 이야기: 2025-11-02 신규 과제 3건 완료')
            rows = {r['day']:r for r in self.ok('/work',headers=self.kim)}
            self.assertIn('5건에서 1건',rows['2026-12-21']['body'])
            self.assertEqual({r['origin'] for r in rows.values()},{'대화'})
            self.assertIn('2025-11-02',rows)
            found = self.say('배포 오류 고친 일 찾아줘')
            self.assertEqual((found['tool'],found['items'][0]['day']),('업무RAG','2026-12-21'))
            self.assertEqual({i['day'][:4] for i in self.say('올해 내가 뭐 했지?')['items']},{'2026'})

    def test_agent_analysis_and_routing(self):
        import seed_demo
        seed_demo.seed()
        with self.day('2026-12-22'):
            self.assertIn('기록이 없습니다',self.say('하반기 업무 분석해줘')['body'])
            self.ok('/work/import',dict(text='2026-10-01 양식 개선: 불만을 40건에서 25건으로 줄임\n2026-03-01 상반기 일\n2026-11-01 회의 참석'),self.kim)
            result = self.say('하반기 업무 분석해줘')
            self.assertIn('기록 2건',result['body'])
            self.assertIn('협업: 다른 사람이나 팀과 함께한 기록이 없습니다',result['body'])
            self.assertEqual([(g['name'],g['count']) for g in result['groups']],[('목표 달성',1),('문제 해결',1)])
            self.assertEqual(self.say('교육비 한도 알려줘')['tool'],'내부 규정 RAG')
            self.assertEqual(self.say('협업은 어떻게 평가하나요?')['tool'],'평가 기준 RAG')
            self.assertGreaterEqual(len(self.say('평가 기준 알려줘')['citations']),3)

    def test_agent_is_private(self):
        self.assign(4,2)
        self.say('비공개 업무 3건을 품질팀과 처리했어')
        for who in (self.lee,self.admin,self.kim2):
            self.assertEqual(self.ok('/agent/data',headers=who)['messages'],[])
            self.assertNotIn('비공개 업무 3건',json.dumps(self.say('비공개 업무 찾아줘',who),ensure_ascii=False))
        self.assertNotIn('비공개',json.dumps(self.ok('/admin/data',headers=self.admin),ensure_ascii=False))
        self.denied(401,'/agent/data')
        self.ok('/agent/clear',dict(done=True),self.kim)
        self.assertEqual(self.ok('/agent/data',headers=self.kim)['messages'],[])
        self.assertEqual(len(self.ok('/work',headers=self.kim)),1)

    def load(self,kind,text,who=None):
        return self.ok('/admin/ai/import',dict(kind=kind,text=text),who or self.admin)

    def test_ai_review_calculation(self):
        rule = ai_review.DEFAULT
        days = [dict(day=f'2026-12-{n:02d}',clock_in='09:10',clock_out='18:00',ai=n%2,kind='근무') for n in range(1,11)]
        days[0]['clock_in'] = '09:11'  # 허용 10분을 1분 넘김
        days[1]['clock_out'] = '17:49'
        days += [dict(day='2026-12-11',clock_in=None,clock_out=None,ai=None,kind='휴가'),
                 dict(day='2026-12-12',clock_in='09:00',clock_out=None,ai=None,kind='근무')]
        goals = [dict(name='처리',target=30.0,actual=20.0,direction='낮음'),dict(name='건수',target=10.0,actual=9.0,direction='높음')]
        result = ai_review.evaluate(rule,days,goals)
        self.assertEqual([(i['key'],i['value'],i['score']) for i in result['items']],[('result',120.0,5),('attendance',80.0,2),('ai',50.0,3)])
        self.assertEqual(result['total'],4.0)
        self.assertEqual(len(result['notes']),2)
        late_night = [dict(d,clock_out='23:30') for d in days[2:10]]
        self.assertEqual(ai_review.evaluate(rule,late_night,[])['items'][1]['value'],100.0)  # 야근은 가점이 없다.
        only = ai_review.evaluate(rule,[],goals)
        self.assertEqual((only['total'],[i['score'] for i in only['items']]),(5.0,[5,None,None]))
        self.assertIsNone(ai_review.evaluate(rule,[],[])['total'])

    def test_ai_review_flow(self):
        self.assign(4,2)
        rows = '\n'.join(f'K1,2026-12-{n:02d},08:55,18:05,3,근무' for n in range(1,9))
        self.assertEqual(self.load('activity','사번,날짜,출근,퇴근,AI사용횟수,구분\n'+rows)['saved'],8)
        self.load('goals','K1,2026-12-31,건수,10,11,높음')
        for bad in ('없음,2026-12-01,09:00,18:00,1,근무','K1,2026-12-01,25:00,18:00,1,근무','K1,2026-12-01,09:00,18:00,1,야근'):
            self.denied(400,'/admin/ai/import',dict(kind='activity',text=rows+'\n'+bad),self.admin)
        self.denied(403,'/admin/ai/import',dict(kind='activity',text=rows),self.lee)
        body = dict(employee=4,start='2026-07-01',end='2026-12-31')
        for who in (self.choi,self.admin,self.kim):
            self.denied(404,'/ai/draft',body,who)
        made = self.ok('/ai/draft',body,self.lee)
        self.assertEqual([i['score'] for i in made['items']],[4,5,5])
        self.assertEqual(self.ok('/ai/mine',headers=self.kim),[])  # 초안은 결과로 남지 않는다.
        final = dict(body,snapshot=made['snapshot'],version=made['version'],total=made['total'],scores=dict(result=4,attendance=5,ai=4),opinion='자료를 확인하고 조정했습니다.',checked=True)
        self.denied(400,'/ai/confirm',dict(final,checked=False),self.lee)
        self.denied(400,'/ai/confirm',dict(final,scores=dict(result=4)),self.lee)
        self.denied(409,'/ai/confirm',dict(final,total=1.0),self.lee)
        self.denied(404,'/ai/confirm',final,self.choi)
        self.assertEqual(self.ok('/ai/confirm',final,self.lee)['total'],4.2)
        self.denied(409,'/ai/confirm',final,self.lee)
        stats = self.ok('/ai/stats',body,self.lee)
        self.assertEqual((stats['confirmed'],stats['average'],stats['criteria']),(1,4.2,[4,5,4]))
        self.assertIsNone(self.ok('/ai/stats',dict(body,company=True),self.admin)['average'])
        mine, = self.ok('/ai/mine',headers=self.kim)
        self.assertEqual((mine['scores']['ai'],mine['items'][2]['score']),(4,5))
        self.assertEqual(self.ok('/ai/mine',headers=self.kim2),[])
        number = self.submit(self.kim)
        self.assertEqual(self.ok('/review',dict(id=number),self.lee)['ai']['total'],4.2)

    def test_ai_standard_and_demo(self):
        rule = json.loads(json.dumps(ai_review.DEFAULT))
        self.denied(403,'/admin/ai/standard',rule,self.lee)
        for bad in (dict(weights=dict(result=50,attendance=20,ai=20)),dict(start='19:00'),dict(cutoffs=dict(rule['cutoffs'],ai=[20,20,60,80]))):
            self.denied(400,'/admin/ai/standard',dict(rule,**bad),self.admin)
        self.assertEqual(self.ok('/admin/ai/standard',dict(rule,weights=dict(result=100,attendance=0,ai=0)),self.admin)['version'],1)
        self.denied(409,'/admin/ai/demo',dict(done=True),self.admin)
        import demo_roster
        import seed_demo
        seed_demo.seed()
        with reviews.connect(True) as db:
            code = demo_roster.enroll(db)[1]
        self.ok('/admin/ai/demo',dict(done=True),self.admin)
        people = self.ok('/ai/data',headers=self.login(code))['people']
        self.assertTrue(people and all(p['days']>=30 and p['goals']==2 for p in people))
        with reviews.connect() as db:
            self.assertFalse(db.execute("SELECT 1 FROM activity a JOIN employees e ON e.id=a.employee_id WHERE e.number NOT LIKE 'DEMO-%'").fetchone())

    def test_stats_for_evaluator(self):
        self.assign(4,2)
        self.assign(5,2)
        self.assertIsNone(self.ok('/stats',{},self.lee)['employees']['average'])
        number = self.submit(self.kim,'비밀 성과')
        self.submit(self.kim2)
        self.ok('/decision',dict(id=number,scores=[3,4,5],note='비밀 피드백'),self.lee)
        value = self.ok('/stats',{},self.lee)
        e = value['employees']
        self.assertEqual((e['assigned'],e['submitted'],e['reviews'],e['confirmed'],e['average']),(2,2,2,1,4.0))
        self.assertEqual((e['criteria'],e['spread']),([3.0,4.0,5.0],[0,0,1,1,1]))
        self.assertEqual(sorted((p['number'],p['waiting'],p['average']) for p in e['people']),[('K1',0,4.0),('K2',1,None)])
        self.assertEqual((value['me']['confirmed'],value['me']['average'],value['overall'],value['evaluators']),(1,4.0,None,None))
        self.assertNotIn('비밀',json.dumps(value,ensure_ascii=False))
        # 정정은 새 점수로, 이의 인용은 직원 점수에만 반영한다.
        self.ok('/correct',dict(id=number,scores=[2,2,2],note='고침',reason='입력 실수를 바로잡습니다.',version=1),self.lee)
        with reviews.connect(True) as db:
            records.add_version(db,number,records.employee(db,3)[0],dict(scores=[5,5,5],note='인용'),'이의 인용','x')
        value = self.ok('/stats',{},self.lee)
        self.assertEqual((value['employees']['average'],value['me']['average'],value['me']['corrected'],value['me']['upheld']),(5.0,2.0,1,1))
        self.denied(401,'/stats',{})
        self.denied(404,'/stats',dict(cycle=99),self.lee)

    def test_stats_hide_other_evaluators(self):
        self.assign(4,2)
        self.ok('/decision',dict(id=self.submit(self.kim),scores=[1,1,1],note='x'),self.lee)
        other = self.ok('/stats',{},self.choi)
        self.assertEqual((other['employees']['people'],other['employees']['reviews'],other['me']['confirmed'],other['overall'],other['evaluators']),([],0,0,None,None))
        row, = self.ok('/stats',{},self.admin)['evaluators']
        self.assertEqual((row['number'],row['confirmed'],row['average'],row['criteria']),('E1',1,None,[None]*3))  # 한 명의 점수는 관리자에게도 감춘다.

        with reviews.connect(True) as db:
            for n in range(6,12):  # 평가자 3명이 직원 1명씩 더 평가한다.
                reviews.add_employee(db,'시험',f'X{n}',f'직원{n}','팀')
            for employee,evaluator in ((9,6),(10,7),(11,8)):
                reviews.assign(db,'시험',employee,evaluator)
                i = db.execute("INSERT INTO reviews(receipt,owner,answers,employee_id,cycle_id) VALUES(?,?,?,?,1)",
                               (f'r{employee}','x',json.dumps(['a','b','하반기']+['c']*5),employee)).lastrowid
                records.add_version(db,i,records.employee(db,evaluator)[0],dict(scores=[3,4,5],note='x'),'확정')
        value = self.ok('/stats',{},self.lee)
        self.assertEqual((value['me']['average'],value['overall']['average'],value['evaluators']),(1.0,4.0,None))

    def test_open_entry(self):
        self.denied(403,'/enter',dict(id=4))  # 켜지 않으면 코드가 필요하다.
        self.denied(403,'/v1/people')
        local = {'Host':'127.0.0.1:8766'}
        with patch.dict(os.environ,{'OPEN_ENTRY':'1'}):
            self.assertEqual([p['number'] for p in self.ok('/v1/people',headers=local)],['K1','K2','E1','E2','A1'])
            token = self.ok('/enter',dict(id=4),local)['token']
            kim = {'Authorization':'Bearer '+token}
            self.assertEqual(self.ok('/me',headers=kim)['number'],'K1')
            self.denied(403,'/admin/data',headers=kim)
            boss = {'Authorization':'Bearer '+self.ok('/enter',dict(id=1),local)['token']}
            self.ok('/admin/data',headers=boss)
            self.denied(404,'/enter',dict(id=99),local)
            self.denied(403,'/enter',dict(id=1),{'Host':'evil.example'})
            self.denied(403,'/enter',dict(id=4),{'Host':'evil.example'})
            self.denied(401,'/admin/data')
            info = dict(id=4,name='김하늘',team='지원팀',account='',admin=True,active=True)
            self.ok('/admin/employee/update',info,self.admin)
            self.denied(401,'/me',headers=kim)  # 코드 없이 들어온 로그인이 관리자 권한을 얻지 못한다.
            with patch.dict(os.environ,{'HOST':'0.0.0.0'}):
                self.denied(403,'/enter',dict(id=5),local)
                self.denied(403,'/enter',dict(id=1),local)

    def test_agent_examples_and_dashboard(self):
        import demo_roster
        import seed_demo
        seed_demo.seed()
        with reviews.connect(True) as db:
            code = demo_roster.enroll(db)[1]
        who = self.login(code)
        initial = self.ok('/admin/ai/demo',{},self.admin)
        self.assertEqual((initial['logs'],initial['days'],initial['goals']),(120,825,30))
        second = self.ok('/admin/ai/demo',{},self.admin)
        self.assertEqual((second['logs'],second['days'],second['goals']),(0,0,0))
        period = dict(start='2026-07-01',end='2026-12-31',company=True)
        summary = self.ok('/ai/stats',period,self.admin)
        self.assertEqual(summary['coverage'],[15]*3)
        self.assertEqual(summary['metrics'],[107.16,88.85,59.57])
        self.assertIsNone(summary['average'])
        self.assertEqual(self.ok('/ai/stats',dict(period,end='2026-09-30'),self.admin)['ready'],0)
        self.assertEqual(self.ok('/ai/stats',period,self.lee)['assigned'],0)
        self.assertEqual(self.ok('/overview',dict(cycle=1),self.lee)['teams'],[])
        all_data = self.ok('/overview',dict(cycle=1),self.admin)
        self.assertEqual((all_data['sent'],all_data['reviews'],all_data['confirmed']),(15,23,16))
        for p in self.ok('/ai/data',headers=who)['people']:
            result = self.ok('/ai/draft',dict(period,employee=p['id']),who)
            self.assertTrue(all(i['score'] is not None for i in result['items']))
        self.assertEqual(self.ok('/ai/stats',period,who)['confirmed'],0)
        local = {'Host':'127.0.0.1:8766'}
        with patch.dict(os.environ,{'OPEN_ENTRY':'1'}):
            people = {p['number']:p['id'] for p in self.ok('/v1/people',headers=local)}
            for name,query,answer in [('강민재','권한 회수','대체 승인자'),('김하늘','야간 대기열','긴급 문의'),
                                      ('임나래','기술 문서','약어'),('신다은','초기화 도구','50회')]:
                token = self.ok('/enter',dict(id=people['DEMO-'+name]),local)['token']
                auth = {'Authorization':'Bearer '+token}
                found = self.say('2026년 8월 '+query+' 찾아줘',auth)
                self.assertEqual(found['tool'],'업무RAG')
                self.assertIn(answer,found['items'][0]['body'])
                self.assertEqual(len(self.say('2026년 하반기 업무 분석해줘',auth)['groups']),3)
                self.assertTrue(self.say('최근에 뭐 했지?',auth)['items'])
        self.assertFalse(self.ok('/work',headers=self.kim))

    def test_issue_flow(self):
        self.assign(4,2)
        text = '승인 절차가 너무 느려서 배포가 늦어졌습니다.'
        self.denied(400,'/issues/add',dict(kind='업무 개선',body='짧음'),self.kim)
        self.ok('/issues/add',dict(kind='업무 개선',body=text),self.kim)
        self.ok('/issues/add',dict(kind='업무 개선',body='회의실이 부족해서 회의를 못 합니다.',anonymous=True),self.kim)
        for who in (self.lee,self.choi,self.kim2):  # 평가자에게도 보이지 않는다.
            self.assertNotIn('승인 절차',json.dumps(self.ok('/issues/data',headers=who),ensure_ascii=False))
        manage = self.ok('/issues/data',headers=self.admin)['manage']
        self.assertEqual([(i['name'],i['state']) for i in manage['items']],[(None,'접수'),('김하늘','접수')])
        number = manage['items'][1]['id']
        assign = dict(id=number,owner=3,due=records.today().isoformat())
        self.denied(403,'/admin/issue',assign,self.lee)
        self.denied(400,'/admin/issue',dict(assign,due='2020-01-01'),self.admin)
        self.ok('/admin/issue',assign,self.admin)
        self.denied(409,'/issues/cancel',dict(id=number),self.kim)
        task = self.ok('/issues/data',headers=self.choi)['tasks']
        self.assertNotIn('김하늘',json.dumps(task,ensure_ascii=False))
        body = dict(id=number,done=True,answer='승인 단계를 두 단계로 줄였습니다.',title='배포 승인 단계 축소')
        self.denied(404,'/issues/resolve',body,self.lee)
        self.ok('/issues/resolve',body,self.choi)
        self.denied(404,'/issues/resolve',body,self.choi)
        value = self.ok('/issues/data',headers=self.kim2)
        self.assertEqual((value['board'][0]['title'],value['mine']),('배포 승인 단계 축소',[]))
        self.assertNotIn('느려서',json.dumps(value,ensure_ascii=False))
        self.assertEqual(self.ok('/issues/data',headers=self.kim)['mine'][0]['answer'],body['answer'])
        audit = json.dumps(self.ok('/admin/data',headers=self.admin)['audit'],ensure_ascii=False)
        self.assertNotIn('느려서',audit)
        self.denied(401,'/issues/data')

    def test_grievance_is_restricted(self):
        self.assign(4,2)
        body = dict(kind='고충',body='팀장이 회의에서 소리를 질렀습니다.')
        self.denied(409,'/issues/add',body,self.kim)
        self.ok('/admin/officer',dict(employee=2),self.admin)
        self.denied(409,'/issues/add',body,self.kim)  # 본인의 평가자에게는 맡기지 않는다.
        self.ok('/admin/officer',dict(employee=3),self.admin)
        self.ok('/issues/add',body,self.kim)
        for who in (self.admin,self.lee,self.kim2):
            self.assertNotIn('소리를',json.dumps(self.ok('/issues/data',headers=who),ensure_ascii=False))
        data = self.ok('/admin/data',headers=self.admin)
        self.assertEqual([a['actor'] for a in data['audit'] if a['action']=='내부 문제 접수'],['작성자 비공개'])
        self.assertEqual(self.ok('/issues/data',headers=self.admin)['manage']['grievances'],1)
        task, = self.ok('/issues/data',headers=self.choi)['tasks']
        self.denied(404,'/admin/issue',dict(id=task['id'],owner=2,due='2099-01-01'),self.admin)
        self.ok('/issues/resolve',dict(id=task['id'],done=True,answer='보호 조치를 협의했습니다.',title='공개 시도'),self.choi)
        self.assertEqual(self.ok('/issues/data',headers=self.kim)['board'],[])  # 고충은 공개되지 않는다.

    def test_agent_understands_intent(self):
        import seed_demo
        seed_demo.seed()
        count = lambda: len(self.ok('/work',headers=self.kim))
        with self.day('2026-12-22'):
            for text,tool in (('고마워','안내'),('연차 며칠 남았어','내부 규정 RAG'),('집에서 일해도 돼','내부 규정 RAG'),('내일 회의 예정','안내'),
                              ('승인 절차가 너무 느려서 배포가 3일 늦어졌어','내부 문제'),('경비 시스템이 자꾸 오류가 나요','내부 문제'),
                              ('팀장이 소리를 질렀어요','고충 안내'),('회의실 예약','확인'),('지난달 업무 보여줘','업무RAG')):
                self.assertEqual((self.say(text)['tool'],count()),(tool,0),text)
            self.assertEqual(self.say('팀장이 소리를 질렀어요')['issue']['kind'],'고충')
            self.assertEqual(self.ok('/agent/say',dict(text='회의실 예약',record=True),self.kim)['tool'],'기록')
            for text in ('지난주 금요일에 서버 점검했어','요약본을 팀에 공유','오류가 자꾸 나서 원인을 찾아 고쳤어','괴롭힘 예방 교육을 진행했어'):
                self.assertEqual(self.say('없음')['tool'],'기록')
                self.assertEqual(self.say(text)['tool'],'기록',text)
            self.assertIn('2026-12-18',{r['day'] for r in self.ok('/work',headers=self.kim)})
            self.assertEqual(count(),5)

    def test_handbook_search_quality(self):
        import seed_demo
        seed_demo.seed()
        for query,title in (('점심값 지원','식대'),('집에서 일해도 되나요','재택근무'),('아플 때 쉬는 방법','병가'),('야근 수당','연장근무'),('법카 분실','법인카드'),('대표 연락처',None),('오늘 점심 뭐 먹지',None)):
            found = self.ok('/handbook/ask',dict(query=query),self.kim)['citations']
            self.assertEqual(found[0]['title'].startswith(title) if title else not found,True,query)

    def test_schedule_follows_handbook(self):
        with self.day('2026-12-22'):
            plan = self.ok('/admin/data',headers=self.admin)['planned']
            self.assertEqual((plan['name'],plan['starts'],plan['ends'],plan['decide_ends'],plan['appeal_days']),('2027년 상반기','2027-06-15','2027-06-18','2027-06-28',5))
            self.ok('/admin/holidays',dict(days='2027-06-18, 2027-06-28'),self.admin)
            plan = self.ok('/admin/data',headers=self.admin)['planned']
            self.assertEqual((plan['ends'],plan['decide_ends']),('2027-06-21','2027-06-29'))
            self.denied(400,'/admin/holidays',dict(days='내일'),self.admin)
            self.denied(403,'/admin/holidays',dict(days=''),self.lee)
        with reviews.connect(True) as db:  # 12월 24일(목) 다음 영업일부터 5일: 25일 성탄절과 주말을 뺀다.
            self.assertEqual(records.workdays_after(db,date(2026,12,24),5),date(2027,1,4))
            db.execute("INSERT INTO holidays VALUES('2026-12-28')")
            self.assertEqual(records.workdays_after(db,date(2026,12,24),5),date(2027,1,5))
            self.assertEqual(appeals.answer_due(db,'기각','2026-12-22 01:00:00'),dict(due=None,late=False))


    def test_ai_same_total_requires_new_draft(self):
        self.assign(4,2)
        period = dict(employee=4,start='2026-07-01',end='2026-12-31')
        self.load('goals','K1,2026-12-10,계약,100,110,높음')
        old = self.ok('/ai/draft',period,self.lee)
        self.load('goals','K1,2026-12-10,계약,100,111,높음')
        new = self.ok('/ai/draft',period,self.lee)
        self.assertEqual(old['total'],new['total'])
        self.assertNotEqual(old['snapshot'],new['snapshot'])
        request = dict(period,version=old['version'],total=old['total'],scores={'result':4},
                       checked=True,opinion='근거를 확인했습니다.',snapshot=old['snapshot'])
        self.denied(409,'/ai/confirm',request,self.lee)
        self.assertEqual(self.ok('/ai/mine',headers=self.kim),[])
        self.ok('/ai/confirm',dict(request,snapshot=new['snapshot']),self.lee)
