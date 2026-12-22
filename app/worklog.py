"""내 업무 RAG: 직원이 자신의 업무 기록에 질문하고 자기평가로 불러온다.

기록과 검색 결과는 본인에게만 보인다. 평가자와 관리자에게 제공하는 경로는 없다.
"""
import json
import re
from collections import Counter
from datetime import date

from common import Problem
from mvp_search import passages, rank, words
from records import local_day, number_id, text
from review_rag import terms

LIMIT = 3000
LINE = re.compile(r'(\d{4}-\d{1,2}-\d{1,2})[\s,]+([^:,\t]+?)\s*(?:[:,\t]\s*(.*))?')
FILLER = {'최근','최근에','최근의','이번에','내가','나는','제가','했던','했던일','한일','하던','업무','무엇','뭐','뭘','했지','했나','정리','정리해줘','불러와','불러와줘','기록','관련','기간','보여','보여줘','알려','알려줘','찾아','찾아줘','확인해줘','한','일','있어','있나','최근','최근에'}


def entry(day, title, body):
    try:
        year,month,number = map(int,day.split('-'))
        day = date(year,month,number).isoformat()
    except (AttributeError,TypeError,ValueError):
        raise Problem(400,'invalid_request','날짜를 2026-12-22 형식으로 입력해 주세요.') from None
    title = text(title,100,'업무 제목')
    if not isinstance(body,str) or len(body)>1000:
        raise Problem(400,'invalid_request','업무 내용은 1,000자까지 입력할 수 있습니다.')
    return day,title,body.strip()


def store(db, person, entries, origin='직접 입력'):
    count = db.execute('SELECT count(*) FROM work_logs WHERE employee_id=?',(person.id,)).fetchone()[0]
    if count+len(entries)>LIMIT:
        raise Problem(409,'full',f'업무 기록은 {LIMIT:,}건까지 보관할 수 있습니다. 지난 기록을 정리해 주세요.')
    added = 0
    for day,title,body in entries:
        # 같은 파일을 다시 붙여넣어도 중복되지 않게 한다.
        added += db.execute("""INSERT INTO work_logs(employee_id,day,title,body,origin) SELECT ?,?,?,?,? WHERE NOT EXISTS(
            SELECT 1 FROM work_logs WHERE employee_id=? AND day=? AND title=? AND body=?)""",
            (person.id,day,title,body,origin,person.id,day,title,body)).rowcount
    return dict(added=added,skipped=len(entries)-added)


class WorkRoutes:
    def work(self, db, person):
        rows = db.execute('SELECT id,day,title,body,origin FROM work_logs WHERE employee_id=? ORDER BY day DESC,id DESC',(person.id,))
        return [dict(id=i,day=d,title=t,body=b,origin=o) for i,d,t,b,o in rows]

    def add_work(self, db, person, data):
        return store(db,person,[entry(data.get('day'),data.get('title'),data.get('body',''))])

    def import_work(self, db, person, data):
        """한 줄에 한 건. 잘못된 줄이 하나라도 있으면 아무것도 저장하지 않는다."""
        source = data.get('text')
        if not isinstance(source,str):
            raise ValueError
        entries,bad = [],[]
        for n,line in enumerate(source.lstrip('\ufeff').splitlines(),1):
            if not line.strip():
                continue
            found = LINE.fullmatch(line.strip())
            try:
                if not found:
                    raise ValueError
                entries.append(entry(found[1],found[2],found[3] or ''))
            except (Problem,ValueError):
                bad.append(str(n))
        if bad:
            raise Problem(400,'format',f"{', '.join(bad[:10])}번째 줄의 형식을 확인해 주세요. 저장하지 않았습니다.")
        if not entries:
            raise Problem(400,'format','붙여넣은 업무 기록이 없습니다.')
        return store(db,person,entries)

    def delete_work(self, db, person, data):
        if not db.execute('DELETE FROM work_logs WHERE id=? AND employee_id=?',(number_id(data['id']),person.id)).rowcount:
            raise Problem(404,'missing','본인의 기록이 아니거나 없는 기록입니다.')
        return dict(saved=True)

    def search_work(self, db, person, data):
        query = data.get('query')
        if not isinstance(query,str) or len(query)>300:
            raise ValueError
        start,end = data.get('start') or '0001-01-01',data.get('end') or '9999-12-31'
        date.fromisoformat(start), date.fromisoformat(end)
        items = [dict(source='업무 기록',day=d,title=t,body=b) for d,t,b in db.execute(
            'SELECT day,title,body FROM work_logs WHERE employee_id=? AND day BETWEEN ? AND ? ORDER BY day DESC,id DESC',(person.id,start,end))]
        for a,created in db.execute('SELECT answers,created FROM reviews WHERE employee_id=? AND withdrawn IS NULL ORDER BY id DESC',(person.id,)):
            day = local_day(created).isoformat()
            if start<=day<=end:
                items += [dict(source='지난 자기평가',day=day,title=p['field'],body=p['quote']) for p,_ in passages(json.loads(a))]
        wanted = words(query,FILLER)
        if not wanted:  # '이번에 뭐 했지?'처럼 찾을 단어가 없으면 최근 기록을 보여 준다.
            return dict(items=[i for i in items if i['source']=='업무 기록'][:20],searched=len(items),recent=True)
        ranked = rank([(n,None,Counter(terms(i['title']+' '+i['body']))) for n,i in enumerate(items)],wanted)
        ranked.sort(key=lambda x:-x[0])
        return dict(items=[items[n] for _,n,_ in ranked[:12]],searched=len(items),recent=False)
