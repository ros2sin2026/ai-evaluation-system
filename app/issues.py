"""내부 문제 접수와 조치.

업무 개선: 관리자가 처리 담당자와 기한을 정하고, 담당자가 결과를 남긴다. 담당자에게는 작성자를 알리지 않는다.
고충(괴롭힘·성희롱 등): 지정된 고충 담당자만 내용을 본다. 관리자에게도 처리 중인 건수만 보인다.
작성 내용은 평가 화면, 통계, AI 평가에 제공하지 않는다.
"""
from collections import Counter
from datetime import date

import review_rag as rag
from common import Problem
from records import audit, current_cycle, employee, handbook, number_id, sentence, text, today

KINDS = ('업무 개선','고충')
OPEN = ('접수','처리 중')
FIELDS = ('id','kind','body','section','state','due','answer','created','closed')


def officer_of(db, person):
    """이 직원의 고충을 받을 담당자. 담당자가 본인이거나 본인의 평가자면 맡기지 않는다."""
    row = db.execute('SELECT e.id,e.name,e.team FROM issue_officer o JOIN employees e ON e.id=o.employee_id WHERE e.active=1').fetchone()
    if not row:
        return None,'고충 담당자가 아직 지정되지 않았습니다. 내부 규정의 익명 신고 창구를 이용해 주세요.'
    if row[0]==person.id or db.execute('SELECT 1 FROM assignments WHERE cycle_id=? AND employee_id=? AND evaluator_id=?',
                                       (current_cycle(db),person.id,row[0])).fetchone():
        return None,'고충 담당자가 본인이거나 본인의 평가자라 여기서는 접수하지 않습니다. 내부 규정의 익명 신고 창구를 이용해 주세요.'
    return row,None


def related(db, body):
    """문제와 관련 있는 내부 규정 조항 제목."""
    document = handbook(db)
    found = document and rag.lookup(document,body[:400])['citations']
    return found[0]['title'] if found else None


class IssueRoutes:
    def issues(self, db, person):
        columns = ','.join('i.'+f for f in FIELDS)
        rows = lambda where,*args: [dict(zip(FIELDS,r)) for r in db.execute(
            f"SELECT {columns} FROM issues i WHERE {where} ORDER BY i.state IN ('접수','처리 중') DESC,i.id DESC",args)]
        officer,blocked = officer_of(db,person)
        value = dict(kinds=KINDS,officer=f'{officer[1]} · {officer[2]}' if officer else None,blocked=blocked,
                     exposed=self.open_entry(),today=today().isoformat(),
                     mine=rows("i.employee_id=? AND i.state!='취소'",person.id),
                     tasks=rows("i.owner_id=? AND i.state!='취소'",person.id),
                     board=[dict(zip(('title','answer','section','state','closed'),r)) for r in db.execute(
                         "SELECT public_title,answer,section,state,closed FROM issues WHERE kind='업무 개선' AND public_title IS NOT NULL ORDER BY closed DESC,id DESC LIMIT 100")],
                     manage=None)
        if person.admin:
            items = [dict(zip((*FIELDS,'owner','name','team'),r)) for r in db.execute(
                f"""SELECT {columns},i.owner_id,e.name,e.team FROM issues i LEFT JOIN employees e ON e.id=i.employee_id
                WHERE i.kind='업무 개선' AND i.state!='취소' ORDER BY i.state IN ('접수','처리 중') DESC,i.id DESC LIMIT 500""")]
            count = Counter(i['section'] or '관련 규정 없음' for i in items)
            value['manage'] = dict(items=items,sections=count.most_common(),
                grievances=db.execute("SELECT count(*) FROM issues WHERE kind='고충' AND state IN ('접수','처리 중')").fetchone()[0],
                officer=(db.execute('SELECT employee_id FROM issue_officer').fetchone() or (None,))[0],
                people=[dict(id=i,name=n,number=m,team=t) for i,n,m,t in db.execute('SELECT id,name,number,team FROM employees WHERE active=1 ORDER BY name,id')])
        return value

    def add_issue(self, db, person, data):
        kind,anonymous = data.get('kind'),data.get('anonymous',False)
        if kind not in KINDS or type(anonymous)!=bool:
            raise ValueError
        body = sentence(data.get('body'),'문제 내용',1500)
        owner = None
        if kind=='고충':
            officer,blocked = officer_of(db,person)
            if blocked:
                raise Problem(409,'no_officer',blocked)
            owner = officer[0]
        section = related(db,body) or (related(db,'괴롭힘 성희롱 신고') if kind=='고충' else None)
        db.execute('INSERT INTO issues(employee_id,kind,body,section,owner_id) VALUES(?,?,?,?,?)',
                   (None if anonymous else person.id,kind,body,section,owner))
        # 감사 기록은 관리자가 보므로 고충과 익명 접수에는 작성자를 남기지 않는다.
        if kind=='고충' or anonymous:
            audit(db,'작성자 비공개','내부 문제 접수',kind)
        else:
            audit(db,person,'내부 문제 접수',kind)
        return dict(saved=True,section=section)

    def cancel_issue(self, db, person, data):
        if not db.execute("UPDATE issues SET state='취소',closed=CURRENT_TIMESTAMP WHERE id=? AND employee_id=? AND state='접수'",
                          (number_id(data['id']),person.id)).rowcount:
            raise Problem(409,'closed','처리가 시작되었거나 본인이 접수한 문제가 아닙니다.')
        return dict(saved=True)

    def assign_issue(self, db, person, data):
        number = number_id(data['id'])
        if not db.execute("SELECT 1 FROM issues WHERE id=? AND kind='업무 개선' AND state IN ('접수','처리 중')",(number,)).fetchone():
            raise Problem(404,'missing','이미 끝났거나 없는 문제입니다.')
        owner,active = employee(db,number_id(data['owner']))
        try:
            due = date.fromisoformat(data['due'])
        except (TypeError,ValueError):
            raise Problem(400,'invalid_request','처리 기한을 입력해 주세요.') from None
        if not active or due<today():
            raise Problem(400,'invalid_request','재직 중인 담당자와 오늘 이후의 기한을 정해 주세요.')
        db.execute("UPDATE issues SET owner_id=?,due=?,state='처리 중' WHERE id=?",(owner.id,due.isoformat(),number))
        audit(db,person,'문제 담당자 지정',f'문제 #{number} → {owner.number} · {due}까지')
        return dict(saved=True)

    def resolve_issue(self, db, person, data):
        number,done = number_id(data['id']),data.get('done')
        row = db.execute("SELECT kind FROM issues WHERE id=? AND owner_id=? AND state IN ('접수','처리 중')",(number,person.id)).fetchone()
        if not row:
            raise Problem(404,'missing','처리를 맡은 문제가 아니거나 이미 끝난 문제입니다.')
        if type(done)!=bool:
            raise ValueError
        answer = sentence(data.get('answer'),'조치 내용')
        title = text(data.get('title') or None,100,'공개 제목',False) if row[0]=='업무 개선' else None
        db.execute('UPDATE issues SET state=?,answer=?,public_title=?,closed=CURRENT_TIMESTAMP WHERE id=?',
                   ('조치 완료' if done else '조치 안 함',answer,title,number))
        if row[0]=='업무 개선':
            audit(db,person,'문제 처리',f"문제 #{number} · {'조치 완료' if done else '조치 안 함'}{' · 공개' if title else ''}")
        return dict(saved=True)

    def set_officer(self, db, person, data):
        """고충 담당자를 정한다. 이전 담당자가 퇴사한 경우에만 처리 중인 고충을 넘긴다."""
        officer,active = employee(db,number_id(data['employee']))
        if not active:
            raise Problem(409,'inactive','퇴사 처리된 직원은 지정할 수 없습니다.')
        db.execute('DELETE FROM issue_officer')
        db.execute('INSERT INTO issue_officer VALUES(?)',(officer.id,))
        db.execute("""UPDATE issues SET owner_id=? WHERE kind='고충' AND state IN ('접수','처리 중')
            AND owner_id IN (SELECT id FROM employees WHERE active=0)""",(officer.id,))
        audit(db,person,'고충 담당자 지정',officer.number)
        return dict(saved=True)
