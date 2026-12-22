"""시연 자료(owner가 'demo:'인 제출)를 가상 직원 명부와 담당 배정에 연결한다."""
import json

import reviews

EVALUATOR = 'DEMO-평가자'


def enroll(db):
    """연결한 제출 건수와, 새로 만든 가상 평가자의 개인 코드를 돌려준다."""
    rows = db.execute("SELECT id,owner,answers,reviewer FROM reviews WHERE employee_id IS NULL AND owner LIKE 'demo:%' ORDER BY id").fetchall()
    if not rows:
        return 0,None
    code = None
    if not db.execute('SELECT 1 FROM employees WHERE number=?',(EVALUATOR,)).fetchone():
        name = next((r[3] for r in rows if r[3]),'[가상] 평가자')
        code = reviews.add_employee(db,'시연 자료',EVALUATOR,name,'[가상] 시연팀')
    evaluator = reviews.employee(db,EVALUATOR)[0].id
    for number,owner,answers,_ in rows:
        name,role = json.loads(answers)[:2]
        key = 'DEMO-'+owner.removeprefix('demo:')[:24]
        if not db.execute('SELECT 1 FROM employees WHERE number=?',(key,)).fetchone():
            reviews.add_employee(db,'시연 자료',key,name,role.split(' · ')[0])
        person = reviews.employee(db,key)[0]
        db.execute('UPDATE reviews SET employee_id=?,cycle_id=? WHERE id=?',(person.id,reviews.current_cycle(db),number))
        if not db.execute('SELECT 1 FROM assignments WHERE employee_id=?',(person.id,)).fetchone():
            reviews.assign(db,'시연 자료',person.id,evaluator)
    return len(rows),code
