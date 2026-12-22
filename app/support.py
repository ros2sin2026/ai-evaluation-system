"""AI 고객센터. 현재 실행 파일에는 연결되어 있지 않고 테스트로만 유지한다."""
import base64
import hashlib
import threading
import time
import json
import os
import re
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.cookies import CookieError, SimpleCookie
from pathlib import Path

from evidence import catalog, clauses, policy, price, result
from intent_router import classify
from alerts import notifications
from common import BaseHandler, Problem, public_id

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('MVP_DB', ROOT.parent / 'mvp.sqlite3'))
def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, state TEXT);
        CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, sid TEXT, question TEXT, answer TEXT);
        CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY, sid TEXT UNIQUE, summary TEXT);
        CREATE TABLE IF NOT EXISTS responses(turn_id INTEGER PRIMARY KEY, sid TEXT NOT NULL,
          request_key TEXT, fingerprint TEXT, created INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(sid,request_key));
        CREATE INDEX IF NOT EXISTS response_rate ON responses(sid,created);
        CREATE TABLE IF NOT EXISTS feedback(turn_id INTEGER PRIMARY KEY, rating TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS subscriptions(sid TEXT,region TEXT,threshold INTEGER, PRIMARY KEY(sid,region));
        CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        db.execute('BEGIN IMMEDIATE')
        if 'owner' not in {r[1] for r in db.execute('PRAGMA table_info(sessions)')}:
            db.execute("ALTER TABLE sessions ADD COLUMN owner TEXT DEFAULT ''")
        if 'status' not in {row[1] for row in db.execute('PRAGMA table_info(tickets)')}:
            db.execute('ALTER TABLE tickets RENAME TO tickets_old')
            db.execute("""CREATE TABLE tickets(id INTEGER PRIMARY KEY, sid TEXT NOT NULL,
                       summary TEXT NOT NULL, status TEXT DEFAULT '접수', answer TEXT DEFAULT '')""")
            db.execute('INSERT INTO tickets(id,sid,summary) SELECT id,sid,summary FROM tickets_old')
            db.execute('DROP TABLE tickets_old')
            db.execute("CREATE UNIQUE INDEX active_ticket ON tickets(sid) WHERE status != '완료'")
        db.execute("INSERT OR IGNORE INTO settings VALUES('operator_key',?)", (secrets.token_urlsafe(32),))


PII = re.compile(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)01[016789][ -]?\d{3,4}[ -]?\d{4}(?!\d)|(?<!\d)\d{6}[ -]?[1-8]\d{6}(?!\d)')
CLASSIFIERS = ThreadPoolExecutor(max_workers=8)
ACTIVE = {}
ACTIVE_LOCK = threading.Lock()


def clean(value):
    if not isinstance(value,str) or not 0 < len(value) <= 4000:
        raise ValueError
    value = ''.join(c for c in value if c.isprintable() or c in '\n\t').strip()
    if not value:
        raise ValueError
    value.encode('utf-8')
    return PII.sub('[개인정보]', value)


def handoff(db, sid, message, state):
    history = list(db.execute('SELECT question,answer FROM turns WHERE sid=? ORDER BY id DESC LIMIT 6',(sid,)))
    summary = {'질문':message,'상담 조건':state.copy(),'최근 문답':history[::-1]}
    db.execute('INSERT OR IGNORE INTO tickets(sid,summary) VALUES(?,?)',(sid,json.dumps(summary,ensure_ascii=False)))
    number, status = db.execute("SELECT id,status FROM tickets WHERE sid=? AND status!='완료'",(sid,)).fetchone()
    state['miss'] = 0
    return result(f'상담 접수번호 H-{number:05d} · {status}\n내 상담 접수 내역에서 답변을 확인할 수 있습니다.',
                  'escalated',ticket_id=number)


def intent(message, mode, state):
    if re.search(r'상담원|사람.{0,3}(연결|상담)|직원.{0,3}연결',message):
        if re.search(r'필요\s*없|말고|하지\s*마|원치|취소|싫|안\s*(할|해|원)',message):
            return 'skip'
        if re.search(r'연결|이관|요청|바꿔|부탁|통화|상담원\s*[.!]?$', message):
            return 'handoff'
    if mode != 'auto':
        return mode
    if any(alias in message for row in clauses() for alias in [row['topic'],*row.get('aliases',[])]):
        return 'policy'
    if re.search(r'정책|예약|지원|자격|대출|조항|준비물|세금|청약',message):
        return 'policy'
    if state.get('topic')=='policy' and re.search(r'\d{4}|당시|그때',message):
        return 'policy'
    if re.search(r'비교|보고서',message):
        return 'report'
    if re.search(r'거래|시세|매매|얼마|가격|㎡|m2|제곱미터|개월|[가-힣](구|군)|전체\s*(단지|면적)',message):
        return 'price'
    return 'unknown'


def respond(db, sid, message, state, route, data):
    if route == 'handoff':
        return handoff(db,sid,message,state)
    if route == 'skip':
        answer = result('상담원 연결 요청을 접수하지 않았습니다. 궁금한 내용을 입력해 주세요.')
    elif route in ('price','report'):
        answer = price(message,state,data,report=route=='report')
    elif route in ('policy','reservation'):
        answer = policy(message if route=='policy' else '상담 예약 준비물',state,date.fromisoformat(data['as_of']))
    else:
        answer = None
    if answer:
        state['miss'] = 0
        return answer
    state['miss'] = state.get('miss',0)+1
    if state['miss'] >= 2:
        answer = handoff(db,sid,message,state)
        answer['answer'] = '두 차례 근거를 찾지 못했습니다. '+answer['answer']
        return answer
    return result('적용할 근거를 찾지 못했습니다. 기준일과 궁금한 제도를 알려 주시거나 상담원 연결을 선택해 주세요.', 'no_evidence')


class Handler(BaseHandler):
    operator_role = 'Support.Operator'
    def session(self,db,create=True):
        owner = self.principal()
        try:
            cookies = SimpleCookie(self.headers.get('Cookie',''))
        except CookieError:
            cookies = {}
        sid = cookies['sid'].value if 'sid' in cookies else ''
        row = db.execute('SELECT state FROM sessions WHERE id=? AND owner=?',(sid,owner)).fetchone()
        if row:
            return sid,json.loads(row[0])
        if not create:
            raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
        sid = secrets.token_urlsafe(32)
        db.execute('INSERT INTO sessions(id,state,owner) VALUES(?,?,?)',(sid,'{}',owner))
        return sid,{}

    def authorize_operator(self,db):
        if self.principal():
            try:
                info = json.loads(base64.b64decode(self.headers.get('X-MS-CLIENT-PRINCIPAL',''),validate=True))
                role = info['role_typ']
                if any(c.get('typ')==role and c.get('val')==self.operator_role for c in info['claims']):
                    return
            except (ValueError,TypeError,KeyError):
                pass
            raise Problem(403,'forbidden','평가자 역할이 필요합니다.')
        key = db.execute("SELECT value FROM settings WHERE name='operator_key'").fetchone()[0]
        if not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()):
            raise Problem(401,'unauthorized','평가자 키를 확인해 주세요.')

    def snapshot(self):
        try:
            return catalog()
        except (OSError,TypeError,KeyError,ValueError,ArithmeticError) as exc:
            raise Problem(503,'data_unavailable','거래 자료를 읽을 수 없습니다.') from exc

    def do_GET(self):
        if self.path not in ('/healthz','/readyz'):
            self.principal()
        if self.path == '/v1/auth':
            return self.reply(200,{'operator_auth':'entra' if self.principal() else 'key'})
        files = {'/':('mvp.html','text/html'),'/operator':('operator.html','text/html'),
                 '/app.js':('app.js','text/javascript'),'/support.css':('support.css','text/css')}
        if self.path in files:
            file,mime = files[self.path]
            return self.reply(200,(ROOT/'web'/file).read_bytes(),mime)
        if self.path == '/healthz':
            return self.reply(200,{'status':'ok'})
        if self.path == '/readyz':
            try:
                self.snapshot()
                clauses()
                with sqlite3.connect(DB) as db:
                    db.execute('SELECT id FROM sessions LIMIT 1').fetchone()
            except (Problem,ValueError,KeyError,OSError,sqlite3.Error):
                return self.fail(503,'not_ready','상담 자료 또는 데이터베이스를 확인해 주세요.')
            return self.reply(200,{'status':'ready'})
        if self.path.startswith('/v1/policies/'):
            for row in clauses():
                if self.path=='/v1/policies/'+row['id']:
                    return self.reply(200,row)
        if self.path == '/v1/alerts':
            data = self.snapshot()
            with sqlite3.connect(DB) as db:
                sid,_ = self.session(db)
                subs = list(db.execute('SELECT region,threshold FROM subscriptions WHERE sid=? ORDER BY region',(sid,)))
            return self.reply(200,dict(subscriptions=subs,alerts=notifications(data,subs),as_of=data['as_of']),cookie=sid)
        if self.path == '/v1/catalog':
            data = self.snapshot()
            return self.reply(200,dict(regions=list(data['regions']),complexes=sorted({r['complex'] for r in data['rows']}),
                                       as_of=data['as_of'],source=data['source']))
        if self.path == '/v1/operator/tickets':
            with sqlite3.connect(DB) as db:
                self.authorize_operator(db)
                rows = db.execute('SELECT id,status,summary,answer FROM tickets ORDER BY id DESC')
                return self.reply(200,[dict(id=i,status=t,summary=json.loads(s),answer=a) for i,t,s,a in rows])
        if self.path in ('/v1/tickets','/v1/history','/v1/conversation') or self.path.startswith('/v1/sessions/'):
            with sqlite3.connect(DB) as db:
                sid,state = self.session(db,create=not self.path.startswith('/v1/sessions/'))
                if self.path == '/v1/tickets':
                    value = list(db.execute('SELECT id,status,answer FROM tickets WHERE sid=? ORDER BY id DESC',(sid,)))
                elif self.path == '/v1/history':
                    value = list(db.execute('SELECT question,answer FROM turns WHERE sid=? ORDER BY id',(sid,)))
                elif self.path == '/v1/conversation':
                    rows = db.execute("""SELECT t.id,t.question,t.answer,r.data,f.rating FROM turns t
                        LEFT JOIN responses r ON r.turn_id=t.id LEFT JOIN feedback f ON f.turn_id=t.id
                        WHERE t.sid=? ORDER BY t.id""",(sid,))
                    value = dict(session_id=public_id(sid),turns=[dict(id=i,question=q,answer=a,
                        citations=json.loads(d)['citations'] if d else [],rating=v) for i,q,a,d,v in rows])
                elif self.path == '/v1/sessions/'+public_id(sid):
                    value = dict(session_id=public_id(sid),facts=state)
                else:
                    raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
            return self.reply(200,value,cookie=sid)
        self.fail(404,'not_found','요청한 경로가 없습니다.')

    def do_DELETE(self):
        self.same_origin()
        with sqlite3.connect(DB) as db:
            db.execute('BEGIN IMMEDIATE')
            sid,_ = self.session(db,False)
            if self.path!='/v1/sessions/'+public_id(sid):
                raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
            db.execute('DELETE FROM feedback WHERE turn_id IN (SELECT id FROM turns WHERE sid=?)',(sid,))
            for table in ('responses','turns','tickets','subscriptions'):
                db.execute(f'DELETE FROM {table} WHERE sid=?',(sid,))
            db.execute('DELETE FROM sessions WHERE id=?',(sid,))
        self.reply(204,b'',cookie='')

    def event(self,name,data):
        self.wfile.write(f'event: {name}\ndata: {json.dumps(data,ensure_ascii=False)}\n\n'.encode())
        self.wfile.flush()

    def do_POST(self):
        self.same_origin()
        if re.fullmatch(r'/v1/chat/[a-f0-9]{32}/cancel',self.path):
            with sqlite3.connect(DB) as db:
                sid,_ = self.session(db,False)
            if self.path != f'/v1/chat/{public_id(sid)}/cancel':
                raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
            with ACTIVE_LOCK:
                pending = ACTIVE.get(sid)
                if pending:
                    pending.set()
            return self.reply(202,{'cancelled':bool(pending)})
        body = self.payload()
        if self.path in ('/v1/chat','/v1/chat/stream'):
            return self.chat(body,self.path.endswith('/stream'))
        if self.path == '/v1/alerts/subscriptions':
            data = self.snapshot()
            region,threshold = body.get('region'),body.get('threshold_pct')
            if region not in data['regions'] or body.get('confirmed') is not True:
                raise ValueError
            remove = body.get('remove') is True
            if not remove and (type(threshold)!=int or not 5<=threshold<=30):
                raise ValueError
            with sqlite3.connect(DB) as db:
                sid,_ = self.session(db)
                if remove:
                    db.execute('DELETE FROM subscriptions WHERE sid=? AND region=?',(sid,region))
                else:
                    db.execute('INSERT OR REPLACE INTO subscriptions VALUES(?,?,?)',(sid,region,threshold))
            return self.reply(200 if remove else 201,dict(region=region,subscribed=not remove),cookie=sid)
        if self.path == '/v1/feedback':
            rating = body.get('rating')
            if rating not in ('up','down') or type(body.get('turn_id'))!=int:
                raise ValueError
            with sqlite3.connect(DB) as db:
                db.execute('BEGIN IMMEDIATE')
                sid,_ = self.session(db,False)
                if not db.execute('SELECT 1 FROM turns WHERE id=? AND sid=?',(body['turn_id'],sid)).fetchone():
                    raise Problem(404,'not_found','답변을 찾을 수 없습니다.')
                db.execute('INSERT OR REPLACE INTO feedback VALUES(?,?)',(body['turn_id'],rating))
            return self.reply(202,{'rating':rating})
        if self.path == '/v1/operator/update':
            with sqlite3.connect(DB) as db:
                self.authorize_operator(db)
                target,number = body['status'],body['id']
                if target not in ('처리 중','완료') or type(number)!=int:
                    raise ValueError
                answer = clean(body.get('answer','')) if target=='완료' else ''
                before = '접수' if target=='처리 중' else '처리 중'
                changed = db.execute('UPDATE tickets SET status=?,answer=? WHERE id=? AND status=?',
                                     (target,answer,number,before)).rowcount
            return self.reply(200 if changed else 409,{'updated':bool(changed)})
        self.fail(404,'not_found','요청한 경로가 없습니다.')

    def chat(self,body,stream):
        message = clean(body['message'])
        options = body.get('options',{})
        if not isinstance(options,dict):
            raise ValueError
        mode = options.get('mode','auto')
        sensitivity = options.get('sensitivity','normal')
        if mode not in ('auto','price','policy','report') or sensitivity not in ('normal','sensitive'):
            raise ValueError
        key = body.get('request_id')
        if key is not None and (not isinstance(key,str) or not re.fullmatch(r'[\w-]{1,80}',key)):
            raise ValueError
        fingerprint = hashlib.sha256(json.dumps([message,mode,sensitivity]).encode()).hexdigest()
        with sqlite3.connect(DB) as db:
            sid,state = self.session(db,create=not body.get('session_id'))
            if 'session_id' in body and body['session_id']!=public_id(sid):
                raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
        cancelled = threading.Event()
        with ACTIVE_LOCK:
            if sid in ACTIVE:
                raise Problem(409,'in_progress','이전 응답을 기다려 주세요.')
            ACTIVE[sid] = cancelled
        try:
            with sqlite3.connect(DB) as db:
                sid_row = db.execute('SELECT state FROM sessions WHERE id=?',(sid,)).fetchone()
                if not sid_row:
                    raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
                state = json.loads(sid_row[0])
                cached = db.execute('SELECT fingerprint,data FROM responses WHERE sid=? AND request_key=?',(sid,key)).fetchone()
                if cached and cached[0]!=fingerprint:
                    raise Problem(409,'request_conflict','같은 요청 번호에 다른 내용이 있습니다.')
                count = db.execute('SELECT count(*) FROM responses WHERE sid=? AND created>?',(sid,time.time()-60,)).fetchone()[0]
                if not cached and count>=20:
                    raise Problem(429,'rate_limited','잠시 후 다시 요청해 주세요.')
            if stream:
                self.headers_for(200,'text/event-stream',sid)
                self.send_header('X-Accel-Buffering','no')
                self.send_header('X-Session-Id',public_id(sid))
                self.end_headers()
                self.streaming = True
            if cached:
                response = json.loads(cached[1])
            else:
                route = intent(message,mode,state)
                model = 'local-rules'
                if (route=='unknown' and sensitivity=='normal' and '[개인정보]' not in message
                        and os.getenv('APIM_CHAT_URL')):
                    future = CLASSIFIERS.submit(classify,message)
                    deadline = time.monotonic()+12
                    while not future.done() and time.monotonic()<deadline:
                        if cancelled.wait(.1):
                            future.cancel()
                            raise Problem(409,'cancelled','요청을 취소했습니다.')
                    if future.done():
                        try:
                            route = future.result()
                            model = os.environ['APIM_MODEL']
                        except (ValueError, OSError, KeyError, IndexError):
                            route = 'unknown'
                    else:
                        future.cancel()
                tool = {'price':'trade_lookup','report':'market_report','policy':'policy_search',
                        'reservation':'policy_search','handoff':'escalation'}.get(route)
                if stream and tool:
                    self.event('tool_start',dict(tool=tool,call_id=self.trace,input={}))
                data = self.snapshot() if route in ('price','report','policy','reservation') else {}
                with sqlite3.connect(DB) as db:
                    db.execute('BEGIN IMMEDIATE')
                    if not db.execute('SELECT 1 FROM sessions WHERE id=?',(sid,)).fetchone():
                        raise Problem(404,'session_not_found','상담 세션을 찾을 수 없습니다.')
                    response = respond(db,sid,message,state,route,data)
                    db.execute('UPDATE sessions SET state=? WHERE id=?',(json.dumps(state),sid))
                    turn = db.execute('INSERT INTO turns(sid,question,answer) VALUES(?,?,?)',
                                      (sid,message,response['answer'])).lastrowid
                    status = 'ok' if response['citations'] or response['escalated'] else 'partial'
                    response.update(session_id=public_id(sid),turn_id=turn,
                                    tool_calls=[dict(tool=tool,status=status)] if tool else [],
                                    versions=dict(spec='local-v2',model=model,build=os.getenv('BUILD_SHA','local')))
                    db.execute('INSERT INTO responses VALUES(?,?,?,?,?,?)',(turn,sid,key,fingerprint,
                               int(time.time()),json.dumps(response,ensure_ascii=False)))
                    with ACTIVE_LOCK:
                        if cancelled.is_set():
                            raise Problem(409,'cancelled','요청을 취소했습니다.')
                        db.commit()
                        ACTIVE.pop(sid,None)
                if stream and tool:
                    self.event('tool_result',dict(call_id=self.trace,status=status,summary=response['finish_reason']))
            if stream:
                for line in response['answer'].splitlines(keepends=True):
                    self.event('token',{'text':line})
                self.event('done',{k:v for k,v in response.items() if k!='answer'})
            else:
                self.reply(200,response,cookie=sid)
        finally:
            with ACTIVE_LOCK:
                if ACTIVE.get(sid) is cancelled:
                    ACTIVE.pop(sid,None)
