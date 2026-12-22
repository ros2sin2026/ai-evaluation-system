"""직원 평가의 공통 기록: 사람, 감사 기록, 입력 검사, 평가 회차."""
import json
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone

import review_rag as rag
from common import Problem

KST = timezone(timedelta(hours=9))  # 마감일은 서버 위치와 관계없이 한국 날짜로 따진다.
Person = namedtuple('Person','id number name team admin address',defaults=('',))
Cycle = namedtuple('Cycle','id name starts ends decide_ends appeal_days revision')


def today():
    return datetime.now(KST).date()


def local_day(stamp):
    """DB의 UTC 시각을 한국 날짜로 바꾼다."""
    return datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).astimezone(KST).date()


FIXED = {(1,1),(3,1),(5,5),(6,6),(8,15),(10,3),(10,9),(12,25)}  # 날짜가 고정된 공휴일. 나머지는 관리자가 등록한다.


def is_workday(db, day):
    return (day.weekday()<5 and (day.month,day.day) not in FIXED and
            not db.execute('SELECT 1 FROM holidays WHERE day=?',(day.isoformat(),)).fetchone())


def workdays_after(db, day, count):
    """다음 영업일부터 세어 count번째 영업일."""
    while count:
        day += timedelta(days=1)
        count -= is_workday(db,day)
    return day


def planned_cycle(db):
    """규정의 평가 일정(6·12월 15일 집계, 18일 제출, 28일 확정)에 맞춘 다음 회차 초안. 마감이 휴일이면 다음 영업일."""
    now = today()
    year,month = next((y,m) for y in (now.year,now.year+1) for m in (6,12) if date(y,m,15)>now and
                      not db.execute('SELECT 1 FROM cycles WHERE starts<=? AND ends>=?',(f'{y}-{m:02d}-28',f'{y}-{m:02d}-15')).fetchone())
    move = lambda d: (d if is_workday(db,d) else workdays_after(db,d,1)).isoformat()
    return dict(name=f"{year}년 {'상반기' if month==6 else '하반기'}",starts=f'{year}-{month:02d}-15',
                ends=move(date(year,month,18)),decide_ends=move(date(year,month,28)),appeal_days=5)


def save_holidays(db, actor, data):
    source = data.get('days')
    if not isinstance(source,str):
        raise ValueError
    try:
        days = {date.fromisoformat(d).isoformat() for d in source.replace(',',' ').split()}
    except ValueError:
        raise Problem(400,'invalid_request','날짜를 2027-02-08 형식으로 한 줄에 하나씩 적어 주세요.') from None
    if len(days)>500:
        raise Problem(400,'invalid_request','휴일은 500개까지 등록할 수 있습니다.')
    db.execute('DELETE FROM holidays')
    db.executemany('INSERT INTO holidays VALUES(?)',[(d,) for d in sorted(days)])
    audit(db,actor,'휴일 변경',f'{len(days)}일')
    return dict(saved=len(days))


def audit(db, actor, action, target):
    known = isinstance(actor,Person)
    db.execute('INSERT INTO audit_log(actor,address,action,target) VALUES(?,?,?,?)',
               (f'{actor.name}({actor.number})' if known else actor,actor.address if known else '서버',action,str(target)))


def text(value, limit, label, required=True):
    if value is None and not required:
        return None
    if not isinstance(value,str):
        raise Problem(400,'invalid_request',f'{label}을(를) 확인해 주세요.')
    value = ' '.join(value.split())
    if len(value)>limit or not value.isprintable() or (required and not value):
        raise Problem(400,'invalid_request',f'{label}을(를) 1~{limit}자로 입력해 주세요.')
    return value or None


def sentence(value, label, limit=1000):
    """사유처럼 줄바꿈을 허용하는 글."""
    if not isinstance(value,str) or not 10<=len(value.strip())<=limit:
        raise Problem(400,'invalid_request',f'{label}를 10~{limit:,}자로 적어 주세요.')
    return value.strip()


def number_id(value):
    if type(value)!=int:
        raise ValueError
    return value


def decision_of(data):
    scores,note = data['scores'],data['note']
    if (not isinstance(scores,list) or len(scores)!=3 or any(type(x)!=int or not 1<=x<=5 for x in scores) or
        not isinstance(note,str) or not note.strip() or len(note)>1500):
        raise ValueError
    return dict(scores=scores,note=note.strip())


def employee(db, key):
    """내부 번호(int) 또는 사번(str)으로 재직 여부와 함께 찾는다."""
    column = 'id' if type(key)==int else 'number'
    row = db.execute(f'SELECT id,number,name,team,admin,active FROM employees WHERE {column}=?',(key,)).fetchone()
    if not row:
        raise Problem(404,'missing','명부에 없는 직원입니다.')
    return Person(*row[:5]),bool(row[5])


def get_cycle(db, number):
    row = db.execute('SELECT id,name,starts,ends,decide_ends,appeal_days,revision FROM cycles WHERE id=?',(number,)).fetchone()
    if not row:
        raise Problem(404,'missing','없는 평가 회차입니다.')
    return Cycle(*row)


def current_cycle(db):
    """이미 시작한 회차 중 가장 최근 것. 기간이 없는 기본 회차는 다른 회차가 시작되기 전까지 쓴다."""
    return db.execute("""SELECT id FROM cycles WHERE starts IS NULL OR starts<=?
        ORDER BY starts IS NOT NULL DESC,starts DESC,id DESC""",(today().isoformat(),)).fetchone()[0]


def cycle_state(cycle):
    now = today().isoformat()
    if cycle.starts and now<cycle.starts:
        return '예정'
    if not cycle.ends or now<=cycle.ends:
        return '제출 중'
    return '평가 중' if now<=cycle.decide_ends else '마감'


def cycle_view(db, cycle):
    count = db.execute('SELECT count(*) FROM reviews WHERE cycle_id=? AND withdrawn IS NULL',(cycle.id,)).fetchone()[0]
    return dict(cycle._asdict(),state=cycle_state(cycle),current=cycle.id==current_cycle(db),submitted=count)


def cycles(db):
    ids = [r[0] for r in db.execute('SELECT id FROM cycles ORDER BY starts IS NOT NULL DESC,starts DESC,id DESC')]
    return [cycle_view(db,get_cycle(db,i)) for i in ids]


def policy(db):
    """현재 회차에 고정된 평가 기준. 고정하지 않았으면 최신 기준."""
    fixed = get_cycle(db,current_cycle(db)).revision
    return (fixed and db.execute('SELECT id,name,body FROM rubrics WHERE id=?',(fixed,)).fetchone()) or rag.current(db)


def handbook(db):
    """내부 규정 최신본. 평가 기준과 문서, 버전, 검색 대상을 따로 관리한다."""
    return db.execute('SELECT id,name,body FROM handbooks ORDER BY id DESC LIMIT 1').fetchone()


DEMO = '[가상] 온결랩'
CRITERIA_NAME = DEMO+' 평가 기준 · 2026년 시연용'
HANDBOOK_NAME = DEMO+' 내부 규정 · 2026년 시연용'
CRITERIA_HEADS = ('목표 달성','협업','문제 해결','다음 목표','점수','목표 변경')


def split_demo(db):
    """한 문서에 섞여 있던 시연용 규정을 평가 기준과 내부 규정으로 나눈다. 이전 버전은 남긴다."""
    _,name,body = rag.current(db)
    if name!=HANDBOOK_NAME or handbook(db):
        return
    parts = [(title,quote) for title,quote,*_ in rag.index(body)[0]]
    criteria = [p for p in parts if p[0].startswith(CRITERIA_HEADS)]
    rest = [p for p in parts if p not in criteria]
    join = lambda items: '\n\n'.join(f'# {title}\n{quote}' for title,quote in items)
    if criteria and rest:
        db.execute('INSERT INTO rubrics(name,body) VALUES(?,?)',(CRITERIA_NAME,join(criteria)))
        db.execute('INSERT INTO handbooks(name,body) VALUES(?,?)',(HANDBOOK_NAME,join(rest)))


def save_cycle(db, actor, data):
    number = data.get('id')
    old = get_cycle(db,number_id(number)) if number is not None else None
    name = text(data['name'],60,'회차 이름')
    try:
        days = [date.fromisoformat(data[k]).isoformat() for k in ('starts','ends','decide_ends')]
    except (TypeError,ValueError):
        raise Problem(400,'invalid_request','시작일과 두 마감일을 모두 입력해 주세요.') from None
    starts,ends,decide_ends = days
    if not starts<=ends<=decide_ends:
        raise Problem(400,'invalid_request','시작일, 제출 마감일, 평가 마감일 순서를 확인해 주세요.')
    appeal = data['appeal_days']
    if type(appeal)!=int or not 1<=appeal<=60:
        raise Problem(400,'invalid_request','이의 제기 기간은 1~60영업일로 입력해 주세요.')
    if db.execute('SELECT 1 FROM cycles WHERE id IS NOT ? AND starts<=? AND ends>=?',(number,ends,starts)).fetchone():
        raise Problem(409,'overlap','다른 회차의 제출 기간과 겹칩니다.')
    used = old and db.execute('SELECT 1 FROM reviews WHERE cycle_id=?',(old.id,)).fetchone()
    if used and starts>today().isoformat():
        raise Problem(409,'in_use','이미 제출이 있는 회차의 시작일은 미래로 바꿀 수 없습니다.')
    latest = rag.current(db)[0]
    if not old:
        source = current_cycle(db)
        number = db.execute('INSERT INTO cycles(name,starts,ends,decide_ends,appeal_days,revision) VALUES(?,?,?,?,?,?)',
                            (name,*days,appeal,latest)).lastrowid
        db.execute("""INSERT INTO assignments SELECT ?,a.employee_id,a.evaluator_id FROM assignments a
            JOIN employees e ON e.id=a.employee_id AND e.active=1 JOIN employees v ON v.id=a.evaluator_id AND v.active=1
            WHERE a.cycle_id=?""",(number,source))
    else:
        if data.get('latest') is True and used and old.revision!=latest:
            raise Problem(409,'in_use','이미 제출이 있어 평가 기준을 바꿀 수 없습니다.')
        db.execute('UPDATE cycles SET name=?,starts=?,ends=?,decide_ends=?,appeal_days=?,revision=? WHERE id=?',
                   (name,*days,appeal,latest if data.get('latest') is True else old.revision,old.id))
    audit(db,actor,'회차 변경' if old else '회차 생성',f'{name} · {starts}~{ends} · 평가 {decide_ends}까지')
    return number


def add_version(db, review, person, decision, kind, reason=''):
    """확정·정정 결과를 덮어쓰지 않고 새 버전으로 쌓고, 최신 결과를 평가에 반영한다."""
    version = db.execute('SELECT count(*)+1 FROM decision_versions WHERE review_id=?',(review,)).fetchone()[0]
    value = json.dumps(decision)
    db.execute('INSERT INTO decision_versions(review_id,version,kind,decision,reason,reviewer,reviewer_id) VALUES(?,?,?,?,?,?,?)',
               (review,version,kind,value,reason,person.name,f'employee:{person.id}'))
    db.execute("""UPDATE reviews SET decision=?,reviewer=?,reviewer_id=?,decided=CURRENT_TIMESTAMP WHERE id=?""",
               (value,person.name,f'employee:{person.id}',review))
    return version


def versions(db, review, names=False):
    rows = db.execute("""SELECT version,kind,decision,reason,reviewer,created FROM decision_versions
        WHERE review_id=? ORDER BY version DESC""",(review,))
    return [dict(version=v,kind=k,**json.loads(d),reason=r,created=t,**(dict(reviewer=n) if names else {})) for v,k,d,r,n,t in rows]
