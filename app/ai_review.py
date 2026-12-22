"""AI 평가: 업무 성과, 출퇴근, AI 활용 자료에 공개된 기준을 적용해 평가 초안을 만든다.

계산식이 정해진 규칙 방식이며 외부 AI를 쓰지 않는다. 초안은 저장되지 않고, 담당 평가자가 원자료를
확인하고 점수와 의견을 확정해야 기록된다. 확정 결과와 계산 근거는 직원 본인도 볼 수 있다.
"""
import json
import re
from datetime import date

from common import Problem, public_id
from records import audit, current_cycle, employee, number_id, sentence, text

ITEMS = (('result','업무 성과'),('attendance','출퇴근'),('ai','AI 활용'))
DEFAULT = dict(start='09:00',end='18:00',grace=10,weights=dict(result=60,attendance=20,ai=20),
               cutoffs=dict(result=[70,90,105,120],attendance=[80,90,95,99],ai=[20,40,60,80]))
KINDS = ('근무','재택','출장','휴가','병가','휴직')
COUNTED = ('근무','재택')  # 출장·휴가·병가·휴직은 출퇴근과 AI 활용 계산에서 뺀다.
MIN_DAYS = 5
CLOCK = re.compile(r'([01]?\d|2[0-3]):([0-5]\d)')


def minutes(value):
    found = CLOCK.fullmatch(value)
    if not found:
        raise ValueError
    return int(found[1])*60+int(found[2])


def standard(db):
    row = db.execute('SELECT id,body FROM ai_standards ORDER BY id DESC LIMIT 1').fetchone()
    return (row[0],json.loads(row[1])) if row else (0,DEFAULT)


def grade(value, cutoffs):
    return 1+sum(value>=c for c in cutoffs)


def achievement(target, actual, direction):
    """목표 대비 달성률. 낮을수록 좋은 지표는 뒤집어 계산하고 150%를 넘지 않게 한다."""
    rate = actual/target if direction=='높음' else target/actual if actual else 1.5
    return max(0,min(150,round(rate*100,1)))


def evaluate(rule, days, goals):
    """원자료로 항목별 점수와 근거를 계산한다. 자료가 없는 항목은 점수를 매기지 않는다."""
    worked = [d for d in days if d['kind'] in COUNTED]
    start,end,grace = minutes(rule['start']),minutes(rule['end']),rule['grace']
    clocked = [d for d in worked if d['clock_in'] and d['clock_out']]
    late = [d['day'] for d in clocked if minutes(d['clock_in'])>start+grace]
    early = [d['day'] for d in clocked if minutes(d['clock_out'])<end-grace]
    used = [d for d in worked if d['ai'] is not None]
    items = {}
    if goals:
        rates = [dict(g,rate=achievement(g['target'],g['actual'],g['direction'])) for g in goals]
        value = round(sum(g['rate'] for g in rates)/len(rates),1)
        items['result'] = dict(value=value,detail=f'지표 {len(rates)}개의 평균 달성률 {value}%',
            evidence=[f"{g['name']}: 목표 {g['target']:g}, 실적 {g['actual']:g} ({'높을수록' if g['direction']=='높음' else '낮을수록'} 좋음) → {g['rate']}%" for g in rates])
    if len(clocked)>=MIN_DAYS:
        value = round(100*(len(clocked)-len(set(late)|set(early)))/len(clocked),1)
        items['attendance'] = dict(value=value,detail=f'출퇴근 기록 {len(clocked)}일 중 정시 {value}% · 지각 {len(late)}일 · 조퇴 {len(early)}일',
            evidence=[f'기준 {rule["start"]}~{rule["end"]}, 허용 {grace}분']+([f"지각: {', '.join(late[:10])}"+(' 외' if len(late)>10 else '')] if late else [])
                     +([f"조퇴: {', '.join(early[:10])}"+(' 외' if len(early)>10 else '')] if early else []))
    if len(used)>=MIN_DAYS:
        active = sum(d['ai']>0 for d in used)
        value = round(100*active/len(used),1)
        items['ai'] = dict(value=value,detail=f'근무 {len(used)}일 중 AI를 쓴 날 {active}일({value}%)',
            evidence=[f"총 사용 {sum(d['ai'] for d in used)}회. 사용 횟수가 아니라 쓴 날의 비율로 계산합니다."])
    for key,item in items.items():
        item['score'] = grade(item['value'],rule['cutoffs'][key])
    result = [dict(key=k,name=n,weight=rule['weights'][k],**items.get(k,dict(score=None,value=None,detail='자료가 부족해 계산에서 뺐습니다.',evidence=[]))) for k,n in ITEMS]
    notes = []
    if skipped := len(worked)-len(clocked):
        notes.append(f'출근이나 퇴근 시각이 없는 {skipped}일은 출퇴근 계산에서 뺐습니다.')
    if away := len(days)-len(worked):
        notes.append(f'휴가·병가·출장·휴직 {away}일은 계산에서 뺐습니다.')
    return dict(items=result,total=total(result,{i['key']:i['score'] for i in result}),notes=notes,opinion=opinion(result))


def total(items, scores):
    rated = [(i['weight'],scores[i['key']]) for i in items if i['score'] is not None and i['weight']]
    weight = sum(w for w,_ in rated)
    return round(sum(w*s for w,s in rated)/weight,2) if weight else None


def opinion(items):
    rated = [i for i in items if i['score'] is not None]
    lines = [f"{i['name']}: {i['detail']}." for i in rated]
    good,poor = [i['name'] for i in rated if i['score']>=4],[i['name'] for i in rated if i['score']<=2]
    if good:
        lines.append(f"강점은 {', '.join(good)}입니다.")
    if poor:
        lines.append(f"{', '.join(poor)}은(는) 원인을 면담에서 확인하고 필요한 지원을 협의하겠습니다.")
    missing = [i['name'] for i in items if i['score'] is None]
    if missing:
        lines.append(f"{', '.join(missing)}은(는) 자료가 부족해 평가하지 않았습니다.")
    return '\n'.join(lines)


def confirmed(db, employee_id):
    rows = db.execute('SELECT id,start,end,result,scores,total,opinion,created FROM ai_evaluations WHERE employee_id=? ORDER BY id DESC',(employee_id,))
    return [dict(id=i,start=s,end=e,items=json.loads(r)['items'],notes=json.loads(r)['notes'],scores=json.loads(c),total=t,opinion=o,created=d)
            for i,s,e,r,c,t,o,d in rows]


class AiRoutes:
    def ai_data(self, db, person):
        number,rule = standard(db)
        people = db.execute("""SELECT e.id,e.number,e.name,e.team,
            (SELECT count(*) FROM activity WHERE employee_id=e.id),(SELECT count(*) FROM ai_goals WHERE employee_id=e.id)
            FROM assignments a JOIN employees e ON e.id=a.employee_id AND e.active=1
            WHERE a.cycle_id=? AND a.evaluator_id=? ORDER BY e.name,e.id""",(current_cycle(db),person.id)).fetchall()
        value = dict(admin=bool(person.admin),standard=rule,version=number,
                     people=[dict(id=i,number=n,name=name,team=t,days=d,goals=g,done=confirmed(db,i)) for i,n,name,t,d,g in people])
        if person.admin:
            value['stored'] = dict(days=db.execute('SELECT count(*) FROM activity').fetchone()[0],goals=db.execute('SELECT count(*) FROM ai_goals').fetchone()[0],
                                   demo=bool(db.execute("SELECT 1 FROM employees WHERE number LIKE 'DEMO-%'").fetchone()))
        return value

    def compute(self, db, person, data):
        target,_ = employee(db,number_id(data['employee']))
        if target.id==person.id or not db.execute('SELECT 1 FROM assignments WHERE cycle_id=? AND employee_id=? AND evaluator_id=?',
                                                  (current_cycle(db),target.id,person.id)).fetchone():
            raise Problem(404,'missing','담당하는 직원이 아닙니다.')
        try:
            start,end = (date.fromisoformat(data[k]).isoformat() for k in ('start','end'))
        except (TypeError,ValueError):
            raise Problem(400,'invalid_request','평가 기간을 입력해 주세요.') from None
        if start>end:
            raise Problem(400,'invalid_request','시작일이 종료일보다 늦습니다.')
        version,rule = standard(db)
        days,goals = self.period_data(db,target.id,start,end)
        latest = db.execute('SELECT max(id) FROM ai_evaluations WHERE employee_id=? AND start=? AND end=?',
                            (target.id,start,end)).fetchone()[0]
        # 같은 점수라도 자료가 달라지거나 다른 창에서 먼저 확정하면 다시 검토한다.
        snapshot = public_id(json.dumps([person.id,target.id,start,end,version,rule,days,goals,latest],sort_keys=True))
        return target,start,end,version,evaluate(rule,days,goals),snapshot

    @staticmethod
    def period_data(db,owner,start,end):
        days = [dict(zip(('day','clock_in','clock_out','ai','kind'),r)) for r in db.execute(
            'SELECT day,clock_in,clock_out,ai,kind FROM activity WHERE employee_id=? AND day BETWEEN ? AND ? ORDER BY day',(owner,start,end))]
        goals = [dict(zip(('day','name','target','actual','direction'),r)) for r in db.execute(
            'SELECT day,name,target,actual,direction FROM ai_goals WHERE employee_id=? AND day BETWEEN ? AND ? ORDER BY day,name',(owner,start,end))]
        return days,goals

    def ai_draft(self, db, person, data):
        target,start,end,version,result,snapshot = self.compute(db,person,data)
        audit(db,person,'AI 평가 초안 생성',f'{target.number} · {start}~{end}')
        return dict(result,start=start,end=end,version=version,snapshot=snapshot)

    def ai_confirm(self, db, person, data):
        target,start,end,version,result,snapshot = self.compute(db,person,data)
        if data.get('checked') is not True:
            raise Problem(400,'invalid_request','원자료와 계산 근거를 확인했다는 항목에 표시해 주세요.')
        if data.get('snapshot')!=snapshot or data.get('version')!=version or data.get('total')!=result['total']:
            raise Problem(409,'changed','자료나 기준이 바뀌었거나 이미 확정된 평가입니다. 초안을 다시 만들어 주세요.')
        rated = [i['key'] for i in result['items'] if i['score'] is not None]
        if not rated:
            raise Problem(409,'empty','이 기간에는 평가할 자료가 없습니다.')
        scores = data.get('scores')
        if not isinstance(scores,dict) or set(scores)!=set(rated) or any(type(v)!=int or not 1<=v<=5 for v in scores.values()):
            raise ValueError
        final,note = total(result['items'],scores),sentence(data.get('opinion'),'평가 의견',1500)
        db.execute("""INSERT INTO ai_evaluations(employee_id,evaluator_id,standard_id,start,end,result,scores,total,opinion)
            VALUES(?,?,?,?,?,?,?,?,?)""",(target.id,person.id,version,start,end,json.dumps(result,ensure_ascii=False),json.dumps(scores),final,note))
        audit(db,person,'AI 평가 확정',f'{target.number} · {start}~{end}')
        return dict(saved=True,total=final)

    def ai_standard(self, db, person, data):
        try:
            rule = dict(start=data['start'],end=data['end'],grace=data['grace'],
                        weights={k:data['weights'][k] for k,_ in ITEMS},cutoffs={k:data['cutoffs'][k] for k,_ in ITEMS})
            good = (minutes(rule['start'])<minutes(rule['end']) and type(rule['grace'])==int and 0<=rule['grace']<=120 and
                    all(type(w)==int and 0<=w<=100 for w in rule['weights'].values()) and sum(rule['weights'].values())==100 and
                    all(isinstance(c,list) and len(c)==4 and all(type(x) in (int,float) and 0<=x<=150 for x in c) and
                        all(a<b for a,b in zip(c,c[1:])) for c in rule['cutoffs'].values()))
        except (KeyError,TypeError,ValueError):
            good = False
        if not good:
            raise Problem(400,'invalid_request','근무 시각, 합계 100인 비중, 점점 커지는 점수 구간 4개를 확인해 주세요.')
        number = db.execute('INSERT INTO ai_standards(body) VALUES(?)',(json.dumps(rule),)).lastrowid
        audit(db,person,'AI 평가 기준 변경',f'v{number}')
        return dict(version=number)

    def ai_import(self, db, person, data):
        """CSV를 검사해 한 줄이라도 잘못되면 저장하지 않는다. 같은 직원·날짜(지표)는 새 값으로 바꾼다."""
        kind,source = data.get('kind'),data.get('text')
        if kind not in ('activity','goals') or not isinstance(source,str):
            raise ValueError
        ids = dict(db.execute('SELECT number,id FROM employees'))
        rows,bad = [],[]
        for n,line in enumerate(source.lstrip('\ufeff').splitlines(),1):
            cells = [c.strip().strip('"') for c in re.split(r'[,\t]',line)]
            if not any(cells) or cells[0]=='사번':
                continue
            try:
                owner,day = ids[cells[0]],date.fromisoformat(cells[1]).isoformat()
                if kind=='activity':
                    _,_,came,left,ai,label = (cells+['']*6)[:6]
                    label = label or '근무'
                    if label not in KINDS or len(cells)>6:
                        raise ValueError
                    for clock in (came,left):
                        clock and minutes(clock)
                    ai = int(ai) if ai else None
                    if ai is not None and not 0<=ai<=100000:
                        raise ValueError
                    rows.append((owner,day,came or None,left or None,ai,label))
                else:
                    _,_,name,target,actual,direction = cells
                    target,actual = float(target),float(actual)
                    if not (0<target<1e12 and 0<=actual<1e12) or direction not in ('높음','낮음'):
                        raise ValueError
                    rows.append((owner,day,text(name,60,'지표'),target,actual,direction))
            except (KeyError,ValueError,Problem):
                bad.append(str(n))
        if bad:
            raise Problem(400,'format',f"{', '.join(bad[:10])}번째 줄{' 외' if len(bad)>10 else ''}의 사번, 날짜, 형식을 확인해 주세요. 저장하지 않았습니다.")
        if not rows:
            raise Problem(400,'format','가져올 자료가 없습니다.')
        table = 'activity(employee_id,day,clock_in,clock_out,ai,kind)' if kind=='activity' else 'ai_goals(employee_id,day,name,target,actual,direction)'
        db.executemany(f'INSERT OR REPLACE INTO {table} VALUES(?,?,?,?,?,?)',rows)
        audit(db,person,'AI 평가 자료 가져오기',f"{'출퇴근·AI 사용' if kind=='activity' else '업무 성과'} {len(rows)}건")
        return dict(saved=len(rows))

    def ai_demo(self, db, person, data):
        from demo_work import populate
        from seed_demo import ROWS
        result = populate(db,person,ROWS)
        if not result['saved']:
            raise Problem(409,'empty','연결된 온결랩 가상 직원이 없습니다.')
        return result

    def ai_stats(self, db, person, data):
        from stats import mean, MIN_PEOPLE
        start,end = (date.fromisoformat(data[k]).isoformat() for k in ('start','end'))
        if start>end:
            raise Problem(400,'invalid_request','평가 기간을 확인해 주세요.')
        company = bool(person.admin and data.get('company') is True)
        ids = {i for i, in db.execute("""SELECT e.id FROM employees e JOIN assignments a ON e.id=a.employee_id
                 WHERE e.active=1 AND a.cycle_id=? AND (? OR a.evaluator_id=?)""",
                 (current_cycle(db),company,person.id))}
        rule = standard(db)[1]
        metrics = [[] for _ in ITEMS]
        ready = partial = 0
        for owner in ids:
            result = evaluate(rule,*self.period_data(db,owner,start,end))
            available = 0
            for column,item in zip(metrics,result['items']):
                if item['value'] is not None:
                    column.append(item['value'])
                    available += 1
            ready += available == len(ITEMS)
            partial += 0 < available < len(ITEMS)
        final = {}
        for i,scores,total_score in db.execute("""SELECT employee_id,scores,total FROM ai_evaluations
                WHERE start=? AND end=? ORDER BY id DESC""",(start,end)):
            if i in ids and i not in final:
                final[i] = (json.loads(scores),total_score)
        def average(values):
            return None if company and len(values)<MIN_PEOPLE else mean(values)
        audit(db,person,'AI 통계 열람',f'{start}~{end} · '+('전체' if company else '담당'))
        return dict(assigned=len(ids),ready=ready,partial=partial,
                    coverage=list(map(len,metrics)),metrics=list(map(average,metrics)),
                    confirmed=len(final),average=average([t for _,t in final.values()]),
                    criteria=[average([s[k] for s,_ in final.values() if k in s]) for k,_ in ITEMS])
