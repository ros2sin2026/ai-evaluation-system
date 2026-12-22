"""평가 정정과 이의 제기.

이의 제기는 그 평가에 관여하지 않은 검토자가 처리한다. 원래 평가자에게는 진행 상태만 보이고
직원이 적은 내용은 보이지 않는다. 결과가 나온 이의 제기는 다시 제기할 수 없다.
"""
import json

import review_rag as rag
from common import Problem
from records import (add_version, audit, decision_of, employee, get_cycle, local_day, number_id, sentence, today, versions,
                     workdays_after)

OPEN = ('접수','검토 중')
ANSWER_DAYS = 10  # 내부 규정: 접수 후 10영업일 안에 답변


def answer_due(db, state, created):
    """답변 기한과 지났는지 여부. 끝난 이의 제기에는 없다."""
    if state not in OPEN:
        return dict(due=None,late=False)
    due = workdays_after(db,local_day(created),ANSWER_DAYS)
    return dict(due=due.isoformat(),late=today()>due)


def latest_appeal(db, review):
    row = db.execute("SELECT id,state,created,closed FROM appeals WHERE review_id=? AND state!='취소' ORDER BY id DESC",(review,)).fetchone()
    return dict(zip(('id','state','created','closed'),row)) if row else None


def appeal_limit(db, review):
    """이의 제기를 할 수 있으면 마지막 날짜를, 할 수 없으면 None을 돌려준다."""
    cycle,decided = db.execute('SELECT cycle_id,decided FROM reviews WHERE id=? AND decision IS NOT NULL',(review,)).fetchone() or (None,None)
    history = versions(db,review)
    if not cycle or not decided or not history or history[0]['kind']=='이의 인용':
        return None
    if db.execute("SELECT 1 FROM appeals WHERE review_id=? AND version=? AND state!='취소'",(review,history[0]['version'])).fetchone():
        return None
    last = workdays_after(db,local_day(decided),get_cycle(db,cycle).appeal_days)  # 규정: 통지 다음 영업일부터
    return last.isoformat() if today()<=last else None


def involved(db, review, person_id):
    """평가 대상자, 점수를 매긴 사람, 현재 담당 평가자는 이의 제기를 검토할 수 없다."""
    return bool(db.execute("""SELECT 1 FROM reviews r WHERE r.id=:r AND (r.employee_id=:p
        OR EXISTS(SELECT 1 FROM decision_versions v WHERE v.review_id=r.id AND v.reviewer_id=:e)
        OR EXISTS(SELECT 1 FROM assignments a WHERE a.cycle_id=r.cycle_id AND a.employee_id=r.employee_id AND a.evaluator_id=:p))""",
        dict(r=review,p=person_id,e=f'employee:{person_id}')).fetchone())


class AppealRoutes:
    def correct(self, db, person, data):
        """담당 평가자가 사유를 남기고 확정 결과를 고친다."""
        row = self.allowed(db,person,data['id'])
        number,value,reason = row[0],decision_of(data),sentence(data.get('reason'),'정정 사유')
        if not row[3]:
            raise Problem(409,'not_decided','아직 확정하지 않은 평가입니다.')
        appeal = latest_appeal(db,number)
        if appeal and appeal['state'] in OPEN:
            raise Problem(409,'appeal_open','이의 제기를 검토하는 동안에는 검토자만 결과를 바꿀 수 있습니다.')
        history = versions(db,number)
        if data.get('version')!=history[0]['version']:
            raise Problem(409,'changed','그사이 결과가 바뀌었습니다. 새로고침한 뒤 다시 확인해 주세요.')
        if value==dict(scores=history[0]['scores'],note=history[0]['note']):
            raise Problem(400,'invalid_request','바뀐 점수나 의견이 없습니다.')
        add_version(db,number,person,value,'정정',reason)
        audit(db,person,'평가 정정',f'평가 #{number}')
        return self.view(db,number)

    def appeal(self, db, person, data):
        number,reason = number_id(data['review']),sentence(data.get('reason'),'이의 제기 내용',1500)
        if not db.execute('SELECT 1 FROM reviews WHERE id=? AND employee_id=?',(number,person.id)).fetchone():
            raise Problem(404,'missing','본인의 평가가 아니거나 없는 평가입니다.')
        if not appeal_limit(db,number):
            raise Problem(409,'closed','이의 제기 기간이 지났거나 이미 처리된 결과입니다.')
        version = versions(db,number)[0]['version']
        db.execute('INSERT INTO appeals(review_id,version,reason) VALUES(?,?,?)',(number,version,reason))
        audit(db,person,'이의 제기 접수',f'평가 #{number}')
        return dict(saved=True)

    def cancel_appeal(self, db, person, data):
        changed = db.execute("""UPDATE appeals SET state='취소',closed=CURRENT_TIMESTAMP WHERE id=? AND state='접수'
            AND review_id IN (SELECT id FROM reviews WHERE employee_id=?)""",(number_id(data['id']),person.id)).rowcount
        if not changed:
            raise Problem(409,'closed','검토가 시작되었거나 없는 이의 제기입니다.')
        audit(db,person,'이의 제기 취소',f"이의 #{data['id']}")
        return dict(saved=True)

    def assign_appeal(self, db, person, data):
        number = number_id(data['id'])
        row = db.execute('SELECT review_id,state FROM appeals WHERE id=?',(number,)).fetchone()
        if not row or row[1] not in OPEN:
            raise Problem(409,'closed','이미 끝났거나 없는 이의 제기입니다.')
        handler,active = employee(db,number_id(data['handler']))
        if not active:
            raise Problem(409,'inactive','퇴사 처리된 직원은 검토자로 지정할 수 없습니다.')
        if involved(db,row[0],handler.id):
            raise Problem(409,'conflict','본인이나 이 평가에 참여한 평가자는 검토자로 지정할 수 없습니다.')
        db.execute("UPDATE appeals SET handler_id=?,state='검토 중' WHERE id=?",(handler.id,number))
        audit(db,person,'이의 검토자 지정',f'이의 #{number} → {handler.number}')
        return dict(saved=True)

    def appeals(self, db, person):
        rows = db.execute("""SELECT p.id,p.state,p.created,e.name,e.number,e.team,c.name FROM appeals p
            JOIN reviews r ON r.id=p.review_id JOIN employees e ON e.id=r.employee_id JOIN cycles c ON c.id=r.cycle_id
            WHERE p.handler_id=? AND p.state!='취소' ORDER BY p.state='검토 중' DESC,p.id DESC""",(person.id,))
        return [dict(zip(('id','state','created','name','number','team','cycle'),r),**answer_due(db,r[1],r[2])) for r in rows.fetchall()]

    def handled(self, db, person, number):
        row = db.execute('SELECT id,review_id,state,reason,answer,created FROM appeals WHERE id=? AND handler_id=?',
                         (number_id(number),person.id)).fetchone()
        if not row or row[2]=='취소' or involved_only_as_party(db,row[1],person.id):
            raise Problem(404,'missing','검토를 맡은 이의 제기가 아닙니다.')
        return row

    def appeal_view(self, db, person, data):
        number,review,state,reason,answer,created = self.handled(db,person,data['id'])
        answers,v,name,body = db.execute("""SELECT r.answers,b.id,b.name,b.body FROM reviews r
            LEFT JOIN rubrics b ON b.id=r.revision WHERE r.id=?""",(review,)).fetchone()
        answers = json.loads(answers)
        audit(db,person,'이의 제기 열람',f'이의 #{number} · 평가 #{review}')
        return dict(id=number,state=state,reason=reason,answer=answer,created=created,answers=answers,
                    versions=versions(db,review,names=True),evidence=rag.evidence((v,name,body),answers) if v else [])

    def resolve(self, db, person, data):
        number,review,state,*_ = self.handled(db,person,data['id'])
        if state!='검토 중':
            raise Problem(409,'closed','이미 처리한 이의 제기입니다.')
        if involved(db,review,person.id):
            raise Problem(409,'conflict','이 평가의 담당 평가자가 되어 검토할 수 없습니다. 관리자에게 검토자 변경을 요청해 주세요.')
        accept = data.get('accept')
        if type(accept)!=bool:
            raise ValueError
        answer = sentence(data.get('answer'),'직원에게 보낼 답변',1500)
        if accept:
            value,last = decision_of(data),versions(db,review)[0]
            if value==dict(scores=last['scores'],note=last['note']):
                raise Problem(400,'invalid_request','인용하려면 점수나 의견을 고쳐 주세요. 바꿀 것이 없으면 기각을 선택하세요.')
            add_version(db,review,person,value,'이의 인용',answer)
        state = '인용' if accept else '기각'
        db.execute('UPDATE appeals SET state=?,answer=?,closed=CURRENT_TIMESTAMP WHERE id=?',(state,answer,number))
        audit(db,person,'이의 제기 '+state,f'이의 #{number} · 평가 #{review}')
        return dict(state=state)


def involved_only_as_party(db, review, person_id):
    return bool(db.execute('SELECT 1 FROM reviews WHERE id=? AND employee_id=?',(review,person_id)).fetchone())
