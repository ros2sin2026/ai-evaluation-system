"""직원별 업무 에이전트.

직원마다 대화와 업무 기록이 분리되어 있고 본인에게만 보인다. 말의 의도에 따라 도구를 고른다.
  기록  : 한 일을 말하면 날짜를 읽어 업무RAG에 저장하고 빠진 내용을 한 번 되묻는다.
  검색  : 내 업무 / 평가 기준 / 내부 규정 RAG 중 맞는 곳에서 찾아 원문을 근거로 답한다.
  문제  : 회사가 고칠 문제와 고충은 성과로 저장하지 않고 접수를 제안한다.
  분석  : 쌓인 기록을 평가 항목별로 나눠 근거, 수치, 빠진 부분을 정리한다.
외부 AI를 쓰지 않는 규칙 방식이다. 기록에 없는 내용은 만들지 않고 점수도 매기지 않는다.
"""
import json
import re
from collections import Counter
from datetime import date, timedelta

import review_rag as rag
from common import Problem
from issues import related
from records import handbook, policy, today
from worklog import store

KEEP = 1000
ANALYZE = re.compile(r'분석|요약|강점|약점|부족한|돌아보|정리|자기평가.{0,6}(써|작성)')
SUBJECT = re.compile(r'업무|한\s*일|기록|성과|대화|내용|반기|분기|\d\s*월|이번|올해|내\s|강점|약점|자기평가')
REQUEST = re.compile(r'(줘요?|주세요|줄래요?|주실래요?|부탁\S*|봐|보자|볼래)[.!~\s]*$')
WHAT = re.compile(r'뭐|뭘|무엇|무슨|언제|어디|어떻게|얼마|며칠|몇|누구|누가|왜|어느|어떤')
ENDING = re.compile(r'(어|아|야|여|해|돼|지|죠|까|요|나|가|니|냐|데|은|는)[.!~\s]*$')
ASKING = re.compile(r'(나요|까요?|ㄹ까|는지|은지|되나|돼요?|되요|있어요?|있나|가능한가요?|가능해요?)[.!~\s]*$')
COUNTED = re.compile(r'몇\s*(개|건|번|가지|곳|명|군데|차례)')
RULES = re.compile(r'규정|휴가|연차|급여|월급|봉급|출장|교육비|재택|집에서|경비|식대|밥값|점심값|복지|병가|육아휴직|법인카드|법카|퇴사|퇴직|채용|승진|연봉|성과급|비밀번호|신고|한도|보너스|야근 ?수당')
ALLOWED = re.compile(r'(해도|써도|가도|봐도|받아도|일해도)\s*(돼|되)|할 수 있|쓸 수 있|받을 수 있|절차|한도|며칠|언제')
STANDARD = re.compile(r'평가\s*기준|점수|등급|어떻게\s*평가')
THANKS = re.compile(r'(고마워|고맙|감사|수고|땡큐|네|넵|응|그래|알겠|알았|오케이|ok|ㅇㅇ|ㅋ|ㅎ|좋아).{0,8}',re.I)
FUTURE = re.compile(r'내일|모레|다음\s*(주|달|분기)|예정|할\s*계획|하려고|할\s*거')
GRIEVANCE = re.compile(r'괴롭|성희롱|성추행|폭언|폭행|욕설|욕을|갑질|따돌|모욕|협박|차별|소리를?\s*(질|지르)|부당한?\s*(지시|대우)')
PREVENT = re.compile(r'교육|예방|캠페인|자료|매뉴얼|안내문')
PROBLEM = re.compile(r'(너무|자꾸|계속|매번|번번이).{0,14}(많|느리|느려|늦|나[요와]?|안\s|어렵|어려|힘들|불편|부족|복잡|끊|멈|반려)|불편|답답|비효율|힘들|부족해|막혀|안\s*돼|문제가?\s*(있|많|심)|느려서|늦어[졌지]|과도')
SKIP = re.compile(r'^(없어요?|없음|없습니다|몰라요?|모르겠\S*|아니요?|패스|건너뛰\S*|넘어가\S*)[.!]*$')
RESULT = re.compile(r'\d')
TOGETHER = re.compile(r'협업|함께|같이|협의|조율|공유|지원|인수인계|[가-힣]+(팀|부서|본부)(과|와|이랑|랑|에|에서|하고)')
FIXED = re.compile(r'해결|개선|고쳤|고침|줄였|단축|수정|복구|자동화|방지')
DONE = re.compile(r'(완료|함|됨|공유|진행|체결|작성|처리|참석|점검|개선|배포|교육|회의|지원|완성|제출|발표|달성|정리|수정|검토)[.!\s]*$')
SOLVED = re.compile(r'해결|개선|오류|장애|문제|원인|재발|줄였|줄임|단축|고쳤|수정|복구|방지|자동화|누락|지연')
CRITERIA = (('목표 달성','수치나 전후 비교가 있는 기록',RESULT,4),('협업','다른 사람이나 팀과 함께한 기록',TOGETHER,5),
            ('문제 해결','문제를 찾아 고친 기록',SOLVED,6))
HELP = ('업무를 이야기하면 기록하고, 질문하면 기록에서 찾아 답합니다. 이렇게 말해 보세요.\n'
        '· 어제 배포 오류 3건을 고쳤어\n· 고객 불만 줄인 일 찾아줘\n· 하반기 업무 분석해줘\n· 교육비 한도 알려줘\n· 승인 절차가 너무 느려서 배포가 늦어졌어 (내부 문제로 접수)')


def past(message):
    """'했어', '줄였습니다'처럼 지난 일을 말하는지 받침 ㅆ으로 판단한다. '있어', '하겠다'는 뺀다."""
    last = re.split(r'\s+',message.rstrip(' .!~'))[-1][-6:]
    return any('가'<=c<='힣' and (ord(c)-0xAC00)%28==20 and c not in '있겠' for c in last)


def asks(message):
    """물음표 없는 질문과 부탁도 알아듣는다."""
    if re.search(r'[?？]\s*$',message) or REQUEST.search(message) or ASKING.search(message) and not past(message):
        return True
    return bool(WHAT.search(message) and ENDING.search(message) and not (COUNTED.search(message) and past(message)))


def month_end(year, month):
    return date(year+month//12,month%12+1,1)-timedelta(days=1)


def spoken_day(message):
    """말에 나온 날짜와 정확도('일','월',''). 날짜가 없으면 오늘."""
    now = today()
    for word,back in (('그저께',2),('그제',2),('어제',1),('오늘',0)):
        if word in message:
            return now-timedelta(days=back),'일'
    if m := re.search(r'(\d{1,3})\s*일\s*전',message):
        return now-timedelta(days=int(m[1])),'일'
    if m := re.search(r'(지지난|저저번|지난|저번|이번)\s*주\s*([월화수목금토일])요일',message):
        monday = now-timedelta(days=now.weekday()+{'지지난':14,'저저번':14,'지난':7,'저번':7,'이번':0}[m[1]])
        day = monday+timedelta(days='월화수목금토일'.index(m[2]))
        return min(day,now),'일'
    found = re.search(r'(?:(\d{4})\s*[년.-]\s*)?(\d{1,2})\s*[월.-]\s*(\d{1,2})\s*일?(?!\d|\s*(?:%|건|명|개|시간|분))',message)
    if found and (found[1] or '월' in found[0]):
        try:
            day = date(int(found[1] or now.year),int(found[2]),int(found[3]))
            if day>now and not found[1]:
                day = day.replace(year=day.year-1)
            return day,'일'
        except ValueError:
            pass
    if m := re.search(r'([월화수목금토일])요일',message):
        return now-timedelta(days=(now.weekday()-'월화수목금토일'.index(m[1]))%7),'일'
    start,end,_ = spoken_period(message)
    if end and start[:7]==end[:7]:  # 달만 말하면 그 달의 마지막 날로 적고 알려 준다.
        return min(date.fromisoformat(end),now),'월'
    if re.search(r'(지난|저번)\s*주',message):
        return now-timedelta(days=now.weekday()+3),'월'
    return now,''


def spoken_period(message):
    now = today()
    if m := re.search(r'(지난|저번|이번)\s*주',message):
        monday = now-timedelta(days=now.weekday()+(0 if m[1]=='이번' else 7))
        return monday.isoformat(),(monday+timedelta(days=6)).isoformat(),m[0]
    year = int(m[1]) if (m := re.search(r'(\d{4})\s*년',message)) else now.year-1 if '작년' in message else now.year
    months = None
    if '상반기' in message:
        months = (1,6)
    elif '하반기' in message:
        months = (7,12)
    elif m := re.search(r'([1-4])\s*분기',message):
        months = (int(m[1])*3-2,int(m[1])*3)
    elif re.search(r'이번\s*달',message):
        months = (now.month,now.month)
    elif re.search(r'(지난|저번)\s*달',message):
        last = now.replace(day=1)-timedelta(days=1)
        year,months = last.year,(last.month,last.month)
    elif m := re.search(r'(\d{1,2})\s*월',message):
        if 1<=int(m[1])<=12:
            months = (int(m[1]),int(m[1]))
    elif '작년' in message or '올해' in message or re.search(r'\d{4}\s*년',message):
        months = (1,12)
    if not months:
        return None,None,'전체 기간'
    label = f'{year}년 {months[0]}월' if months[0]==months[1] else f'{year}년 {months[0]}~{months[1]}월'
    return date(year,months[0],1).isoformat(),month_end(year,months[1]).isoformat(),label


def line(row):
    return dict(source='업무 기록',day=row['day'],title=row['title'],body=row['body'])


class AgentRoutes:
    def agent(self, db, person):
        rows = db.execute('SELECT role,body,data,created FROM agent_messages WHERE employee_id=? ORDER BY id DESC LIMIT 100',(person.id,)).fetchall()
        return dict(help=HELP,records=db.execute('SELECT count(*) FROM work_logs WHERE employee_id=?',(person.id,)).fetchone()[0],
                    messages=[dict(role=r,body=b,created=t,**json.loads(d)) for r,b,d,t in rows[::-1]])

    def clear_agent(self, db, person, data):
        """대화만 지운다. 대화로 쌓은 업무 기록은 내 업무 기록에서 따로 지운다."""
        db.execute('DELETE FROM agent_messages WHERE employee_id=?',(person.id,))
        return dict(saved=True)

    def say(self, db, person, data):
        message = data.get('text')
        if not isinstance(message,str) or not 1<=len(message.strip())<=1000:
            raise Problem(400,'invalid_request','1~1,000자로 입력해 주세요.')
        message = message.strip()
        last = db.execute("SELECT data FROM agent_messages WHERE employee_id=? AND role='agent' ORDER BY id DESC",(person.id,)).fetchone()
        pending = json.loads(last[0]).get('pending') if last else None
        # '업무로 기록' 단추를 누르면 의도를 다시 따지지 않고 저장한다.
        body,extra = self.remember(db,person,message,None) if data.get('record') is True else self.act(db,person,message,pending)
        for role,text,value in (('me',message,{}),('agent',body,extra)):
            db.execute('INSERT INTO agent_messages(employee_id,role,body,data) VALUES(?,?,?,?)',
                       (person.id,role,text,json.dumps(value,ensure_ascii=False)))
        db.execute("""DELETE FROM agent_messages WHERE employee_id=? AND id NOT IN(
            SELECT id FROM agent_messages WHERE employee_id=? ORDER BY id DESC LIMIT ?)""",(person.id,person.id,KEEP))
        return dict(role='agent',body=body,**extra)

    def act(self, db, person, message, pending):
        """의도를 정해 도구 하나를 실행하고 (답변, 부가 자료)를 돌려준다."""
        if re.fullmatch(r'(안녕\S*|도움말|사용법|help)[\s.!?]*',message,re.I):
            return HELP,dict(tool='안내')
        asking = asks(message)
        if THANKS.fullmatch(message) and not past(message):
            return '네, 업무나 궁금한 점이 생기면 이야기해 주세요.',dict(tool='안내')
        if GRIEVANCE.search(message) and not PREVENT.search(message):
            document = handbook(db)
            hit = document and rag.lookup(document,'괴롭힘 성희롱 신고')
            if asking and hit and hit['citations']:
                lead = hit['answer']+' 아래에서 고충 담당자에게 바로 접수할 수도 있습니다.'
            else:
                lead = None
            return (lead or '힘든 일을 겪으셨다면 고충으로 접수할 수 있습니다. 업무 기록에는 저장하지 않았습니다. '
                    '급하거나 위험한 상황이면 먼저 안전한 곳으로 피하고 도움을 요청하세요.'),dict(
                tool='고충 안내',issue=dict(kind='고충',body='' if asking else message),
                citations=hit['citations'] if hit else [],document=f'{document[1]} · v{document[0]}' if document else '')
        if ANALYZE.search(message) and SUBJECT.search(message) and not past(message) and (asking or DONE.search(message) or message.endswith(('분석','요약'))):
            return self.analyze(db,person,message)
        if PROBLEM.search(message) and not FIXED.search(message) and not re.search(r'[?？]',message) and not WHAT.search(message) and not REQUEST.search(message):
            section = related(db,message)
            return ('업무 성과가 아니라 회사에서 고쳐야 할 문제로 보여 기록하지 않았습니다. 내부 문제로 접수하면 담당자와 기한을 정해 처리합니다.'
                    +(f' 관련 규정: {section}' if section else '')),dict(tool='내부 문제',issue=dict(kind='업무 개선',body=message),record=message)
        if asking:
            return self.answer(db,person,message)
        if SKIP.match(message):
            return '알겠습니다. 기록은 그대로 두었습니다. 다른 업무도 이야기해 주세요.',dict(tool='기록')
        if FUTURE.search(message) and not past(message):
            return '앞으로 할 일은 업무 기록에 넣지 않습니다. 끝난 뒤에 결과와 함께 이야기해 주세요.',dict(tool='안내',record=message)
        if past(message) or DONE.search(message) or (pending and re.search(r'\d',message)):
            return self.remember(db,person,message,pending)
        return '한 일인지 확실하지 않아 저장하지 않았습니다. 업무 기록이면 아래 단추를 눌러 주세요.',dict(tool='확인',record=message)

    def remember(self, db, person, message, pending):
        day,explicit = spoken_day(message)
        row = pending and not explicit and db.execute('SELECT id,title,body FROM work_logs WHERE id=? AND employee_id=?',(pending,person.id)).fetchone()
        if row and len(row[2])+len(message)<1000:
            db.execute('UPDATE work_logs SET body=? WHERE id=?',(row[2]+'\n'+message,row[0]))
            return f'「{row[1]}」 기록에 덧붙였습니다. 다른 업무라면 날짜를 넣어 다시 말씀해 주세요.',dict(tool='기록')
        message = re.sub(r'^(그저께|그제|어제|오늘)(은|는|에)?[\s,]+','',message) or message  # 날짜는 따로 저장한다.
        title = re.split(r'(?<=[.!。])\s|\n',message)[0]
        title = title if len(title)<=60 else title[:59]+'…'
        saved = store(db,person,[(day.isoformat(),title,message)],'대화')
        if not saved['added']:
            return '이미 같은 내용이 기록되어 있습니다.',dict(tool='기록')
        number = db.execute('SELECT max(id) FROM work_logs WHERE employee_id=?',(person.id,)).fetchone()[0]
        missing = ('결과를 숫자나 전후 비교로 말할 수 있나요?' if not re.search(r'\d',re.sub(r'\d+\s*[년월일]','',message)) else
                   '누구와 함께했고 본인은 어떤 역할이었나요?' if not TOGETHER.search(message) else '')
        reply = f'{day.month}월 {day.day}일 업무로 기록했습니다.'+(' 정확한 날짜를 말하지 않아 그 기간의 끝 무렵으로 적었습니다.' if explicit=='월' else '')
        if missing:
            return reply+f' {missing} 없으면 "없음"이라고 하셔도 됩니다.',dict(tool='기록',pending=number)
        return reply+' 수치와 협업 내용이 함께 있어 평가 근거로 쓰기 좋습니다.',dict(tool='기록')

    def answer(self, db, person, message):
        start,end,label = spoken_period(message)
        query = re.sub(r'(\d{4}\s*년|작년|올해|[상하]반기|[1-4]\s*분기|(이번|지난|저번)\s*(달|주)|\d{1,2}\s*월)(에|의|은|는)?',' ',message) if start else message
        found = self.search_work(db,person,dict(query=query,start=start,end=end))
        mine = found['items'][:5]
        # 규정이나 평가 기준을 묻는 말이면 해당 문서를 먼저 찾는다.
        own = re.search(r'내가|제가|나의|했(지|던|나)|한 일|업무|기록',message)
        rules = RULES.search(message) and (not own or ALLOWED.search(message)) or ALLOWED.search(message) and not own
        if RULES.search(message) and re.search(r'남(았|은|아)',message):
            hit = rag.lookup(handbook(db),message) if handbook(db) else None
            return '개인별 남은 일수나 금액은 이 프로그램에 없습니다. 근태 시스템이나 인사 담당자에게 확인해 주세요.',dict(
                tool='내부 규정 RAG',citations=hit['citations'] if hit else [],document=f"{hit['document']} · v{hit['revision']}" if hit else '')
        if STANDARD.search(message) and not re.search(r'내 성과',message) or rules:
            document,tool = (policy(db),'평가 기준 RAG') if STANDARD.search(message) else (handbook(db),'내부 규정 RAG')
            hit = document and (rag.search if tool=='평가 기준 RAG' else rag.lookup)(document,message)
            if hit and hit['citations']:
                return hit['answer'],dict(tool=tool,citations=hit['citations'],document=f"{hit['document']} · v{hit['revision']}")
            if document and tool=='평가 기준 RAG':  # '평가 기준 알려줘'처럼 넓게 물으면 전체 조항을 보여 준다.
                revision,name,body = document
                sections = [dict(section=n,title=r[0],quote=r[1]) for n,r in enumerate(rag.index(body)[0],1)]
                return f'평가 기준은 {len(sections)}개 조항입니다. 눌러서 내용을 확인하세요.',dict(tool=tool,citations=sections,document=f'{name} · v{revision}')
        if mine and found['recent']:
            return f'{label}의 최근 기록 {len(mine)}건입니다.',dict(tool='업무RAG',items=mine)
        if mine:
            return f'{label} 기록에서 관련 있는 {len(mine)}건을 찾았습니다.',dict(tool='업무RAG',items=mine)
        document = None if own else handbook(db)  # 내 업무를 물었으면 비슷한 규정으로 답하지 않는다.
        hit = document and rag.lookup(document,message)
        if hit and hit['citations']:
            return '내 업무 기록에는 없고 회사 문서에서 찾았습니다. '+hit['answer'],dict(tool='내부 규정 RAG',citations=hit['citations'],document=f"{hit['document']} · v{hit['revision']}")
        return '관련 기록을 찾지 못했습니다. 다른 단어로 묻거나, 했던 업무를 먼저 이야기해 주세요.',dict(tool='업무RAG')

    def analyze(self, db, person, message):
        start,end,label = spoken_period(message)
        rows = [dict(zip(('day','title','body'),r)) for r in db.execute(
            'SELECT day,title,body FROM work_logs WHERE employee_id=? AND day BETWEEN ? AND ? ORDER BY day,id',
            (person.id,start or '0001-01-01',end or '9999-12-31'))]
        if not rows:
            return f'{label}에 쌓인 업무 기록이 없습니다. 했던 일을 이야기해 주시면 기록해 두었다가 분석하겠습니다.',dict(tool='분석')
        groups,gaps = [],[]
        for name,meaning,pattern,field in CRITERIA:
            hits = [r for r in rows if pattern.search(re.sub(r'\d+\s*[년월일]','',r['title']+' '+r['body']))]
            groups.append(dict(name=name,meaning=meaning,count=len(hits),field=field,items=[line(r) for r in hits[-5:]]))
            if not hits:
                gaps.append(f'{name}: {meaning}이 없습니다.')
        bare = [r for r in rows if not re.search(r'\d',re.sub(r'\d+\s*[년월일]','',r['title']+' '+r['body']))]
        if bare:
            gaps.append(f'수치가 없는 기록이 {len(bare)}건 있습니다. 예: 「{bare[-1]["title"]}」')
        months = Counter(r['day'][:7] for r in rows)
        month,most = months.most_common(1)[0]
        if len(rows)>=5 and most*2>len(rows):
            gaps.append(f'기록의 절반 이상이 {int(month[5:])}월에 몰려 있습니다. 다른 달의 업무도 떠올려 보세요.')
        text = (f'{label} 업무 기록 {len(rows)}건을 평가 항목별로 나눴습니다. 한 기록이 여러 항목에 들어갈 수 있습니다.\n'
                +'\n'.join(f"· {g['name']}: {g['count']}건" for g in groups)
                +('\n\n보완하면 좋은 점\n'+'\n'.join('· '+g for g in gaps) if gaps else '\n\n세 항목 모두 근거가 있습니다.'))
        return text,dict(tool='분석',groups=[g for g in groups if g['count']])
