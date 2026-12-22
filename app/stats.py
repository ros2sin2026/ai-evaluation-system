"""평가자 화면의 직원·평가자 통계.

직원 통계는 본인이 담당하는 평가로만 계산한다. 다른 평가자의 점수는 개인이 드러나지 않을 만큼 모였을 때만
평균으로 보여 주고, 평가자별 비교표는 관리자에게만 제공한다. 답변과 피드백 내용은 포함하지 않는다.
"""
import json
from datetime import datetime

from records import audit, current_cycle, get_cycle, number_id

MIN_EVALUATORS = 3  # 본인을 뺀 평가자가 이보다 적으면 전체 평균에서 남의 점수를 역산할 수 있다.
MIN_PEOPLE = 3  # 평가한 직원이 이보다 적으면 관리자에게도 평균 점수를 감춘다.


def mean(values):
    values = list(values)
    return round(sum(values)/len(values),2) if values else None


def by_criterion(scores):
    return [mean(column) for column in zip(*scores)] or [None]*3


def evaluator_stats(rows, assigned):
    """한 평가자의 진행과 점수 경향. 이의 인용으로 바뀐 점수가 아니라 평가자 본인이 준 마지막 점수를 쓴다."""
    given = [r for r in rows if r['given']]
    return dict(assigned=assigned,submitted=len(rows),confirmed=len(given),
                average=mean(s for r in given for s in r['given']),criteria=by_criterion([r['given'] for r in given]),
                days=mean(r['days'] for r in given),corrected=sum(r['corrected'] for r in rows),
                appeals=sum(r['appeals'] for r in rows),upheld=sum(r['upheld'] for r in rows))


def reviews_of(db):
    rows = db.execute("""SELECT r.id,r.cycle_id,r.employee_id,e.name,e.number,e.team,a.evaluator_id,r.answers,r.created,r.decision,
        (SELECT count(*) FROM appeals WHERE review_id=r.id AND state!='취소'),
        (SELECT count(*) FROM decision_versions WHERE review_id=r.id AND kind='이의 인용')
        FROM reviews r JOIN assignments a ON a.cycle_id=r.cycle_id AND a.employee_id=r.employee_id
        JOIN employees e ON e.id=r.employee_id
        WHERE r.withdrawn IS NULL AND a.evaluator_id!=r.employee_id ORDER BY r.created,r.id""").fetchall()
    own = {}
    for number,kind,decision,reviewer,created in db.execute(
            "SELECT review_id,kind,decision,reviewer_id,created FROM decision_versions WHERE kind!='이의 인용' ORDER BY review_id,version"):
        own.setdefault(number,[]).append((kind,json.loads(decision)['scores'],reviewer,created))
    value = []
    for i,cycle,employee,name,number,team,evaluator,answers,created,decision,appeals,upheld in rows:
        given = own.get(i,[])
        # 담당이 바뀌었으면 실제로 점수를 준 사람의 통계로 센다.
        reviewer = given[-1][2] if given else None
        giver = int(reviewer[9:]) if (reviewer or '').startswith('employee:') else evaluator
        days = (datetime.fromisoformat(given[0][3])-datetime.fromisoformat(created)).total_seconds()/86400 if given else None
        value.append(dict(id=i,cycle=cycle,employee=employee,name=name,number=number,team=team,evaluator=evaluator,giver=giver,
                          period=json.loads(answers)[2],scores=json.loads(decision)['scores'] if decision else None,
                          given=given[-1][1] if given else None,days=days,
                          corrected=any(g[0]=='정정' for g in given),appeals=appeals,upheld=upheld))
    return value


class StatsRoutes:
    def stats(self, db, person, data):
        cycle = get_cycle(db,number_id(data['cycle'])).id if 'cycle' in data else current_cycle(db)
        everything = reviews_of(db)
        rows = [r for r in everything if r['cycle']==cycle]
        assigned = dict(db.execute("""SELECT a.evaluator_id,count(*) FROM assignments a JOIN employees e ON e.id=a.employee_id
            WHERE a.cycle_id=? AND e.active=1 AND a.employee_id!=a.evaluator_id GROUP BY a.evaluator_id""",(cycle,)))
        value = dict(employees=self.employee_stats(db,person,cycle,rows,everything),
                     me=evaluator_stats([r for r in rows if r['giver']==person.id],assigned.get(person.id,0)),
                     overall=None,evaluators=None)
        others = [r for r in rows if r['giver']!=person.id and r['given']]
        if len({r['giver'] for r in others})>=MIN_EVALUATORS:
            value['overall'] = dict(average=mean(s for r in others for s in r['given']),criteria=by_criterion([r['given'] for r in others]),
                                    days=mean(r['days'] for r in others))
        if person.admin:
            people = {i:(n,num,t) for i,n,num,t in db.execute('SELECT id,name,number,team FROM employees')}
            table = []
            for i in sorted(set(assigned)|{r['giver'] for r in rows},key=lambda i:people[i]):
                mine = [r for r in rows if r['giver']==i]
                item = evaluator_stats(mine,assigned.get(i,0))
                if i!=person.id and len({r['employee'] for r in mine if r['given']})<MIN_PEOPLE:
                    item.update(average=None,criteria=[None]*3)
                table.append(dict(item,**dict(zip(('name','number','team'),people[i]))))
            value['evaluators'] = table
        audit(db,person,'통계 열람',f'회차 #{cycle}')
        return value

    def employee_stats(self, db, person, cycle, rows, everything):
        mine = [r for r in rows if r['evaluator']==person.id]
        done = [r for r in mine if r['scores']]
        scores = [s for r in done for s in r['scores']]
        people = []
        for i,name,number,team in db.execute("""SELECT e.id,e.name,e.number,e.team FROM assignments a JOIN employees e ON e.id=a.employee_id
                WHERE a.cycle_id=? AND a.evaluator_id=? AND a.employee_id!=? AND e.active=1 ORDER BY e.name,e.id""",(cycle,person.id,person.id)):
            sent = [r for r in mine if r['employee']==i]
            latest = next((r for r in reversed(sent) if r['scores']),None)
            # 변화는 내가 담당한 지난 결과와만 비교한다. 다른 담당자가 준 과거 점수는 보여 주지 않는다.
            past = [r for r in everything if r['employee']==i and r['evaluator']==person.id and r['scores']]
            before = past[past.index(latest)-1] if latest and past.index(latest) else None
            average = mean(latest['scores']) if latest else None
            people.append(dict(name=name,number=number,team=team,submitted=len(sent),waiting=sum(not r['scores'] for r in sent),
                               period=latest['period'] if latest else None,scores=latest['scores'] if latest else None,average=average,
                               change=round(average-mean(before['scores']),2) if before else None,before=before['period'] if before else None))
        return dict(assigned=len(people),submitted=sum(p['submitted']>0 for p in people),reviews=len(mine),confirmed=len(done),
                    average=mean(scores),criteria=by_criterion([r['scores'] for r in done]),
                    spread=[scores.count(n) for n in range(1,6)],people=people)

    def overview(self, db, person, data):
        cycle = get_cycle(db,number_id(data['cycle'])).id
        rows = db.execute("""SELECT e.team,e.id,count(r.id),count(r.decision)
                FROM assignments a JOIN employees e ON e.id=a.employee_id
                LEFT JOIN reviews r ON r.employee_id=e.id AND r.cycle_id=a.cycle_id AND r.withdrawn IS NULL
                WHERE e.active=1 AND a.cycle_id=? AND (? OR a.evaluator_id=?)
                GROUP BY e.team,e.id ORDER BY e.team""",(cycle,person.admin,person.id))
        teams = {}
        for team,_,submitted,confirmed in rows:
            item = teams.setdefault(team,dict(team=team,assigned=0,sent=0,reviews=0,confirmed=0))
            item['assigned'] += 1
            item['sent'] += int(submitted>0)
            item['reviews'] += submitted
            item['confirmed'] += confirmed
        totals = {key:sum(t[key] for t in teams.values()) for key in ('assigned','sent','reviews','confirmed')}
        audit(db,person,'대시보드 열람',f'회차 #{cycle}')
        return dict(**totals,teams=list(teams.values()))
