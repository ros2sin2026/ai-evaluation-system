"""직원 평가: 명부, 담당 배정, 제출, 평가, 감사 기록."""
import json
import os
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import mvp_search
import review_rag as rag
from agent import AgentRoutes
from ai_review import AiRoutes, confirmed
from appeals import OPEN, AppealRoutes, answer_due, appeal_limit, latest_appeal
from common import BaseHandler, Problem, public_id
from issues import IssueRoutes
from stats import StatsRoutes
from worklog import WorkRoutes
from records import (Person, add_version, audit, current_cycle, cycle_state, cycles, decision_of, employee, get_cycle, handbook,
                     number_id, planned_cycle, policy, save_cycle, save_holidays, sentence, split_demo, text, today, versions)

ROOT = Path(__file__).resolve().parent
REVIEW_DB = Path(os.getenv('REVIEW_DB') or
                 Path(os.getenv('MVP_DB', ROOT.parent / 'mvp.sqlite3')).with_name('reviews.sqlite3'))
LIMITS = [60,100,60,1500,1500,1500,1500,1500]
FAIL_LIMIT, FAIL_WINDOW = 10, 300
IDLE_SECONDS, SESSION_SECONDS = 15*60, 8*3600
FAILURES = {}
FAIL_LOCK = threading.Lock()
CRITERIA = ['목표 달성','협업','문제 해결']
FILES = {'/issues':('issues.html','text/html'),'/issues.js':('issues.js','text/javascript'),
         '/dashboard':('dashboard.html','text/html'),'/dashboard.js':('dashboard.js','text/javascript'),'/ai':('ai.html','text/html'),'/ai.js':('ai.js','text/javascript'),
         '/agent':('agent.html','text/html'),'/agent.js':('agent.js','text/javascript'),'/handbook':('handbook.html','text/html'),'/handbook.js':('handbook.js','text/javascript'),'/':('mvp.html','text/html'),'/operator':('operator.html','text/html'),'/admin':('admin.html','text/html'),
         '/app.js':('app.js','text/javascript'),'/admin.js':('admin.js','text/javascript'),
         '/support.css':('support.css','text/css')}


@contextmanager
def connect(write=False):
    """한 요청을 한 트랜잭션으로 묶고 연결을 반드시 닫는다."""
    db = sqlite3.connect(REVIEW_DB,timeout=10)
    try:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA secure_delete=ON')
        if write:
            db.execute('BEGIN IMMEDIATE')
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def prepare_reviews():
    REVIEW_DB.parent.mkdir(parents=True, exist_ok=True)
    REVIEW_DB.touch(mode=0o600, exist_ok=True)
    with connect() as db:
        columns = {r[1] for r in db.execute('PRAGMA table_info(reviews)')}
        old = not db.execute("SELECT 1 FROM sqlite_master WHERE name='issues'").fetchone()
    if columns and (old or 'withdrawn' not in columns):  # 구조를 바꾸기 전에 백업한다.
        backup()
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS rubrics(id INTEGER PRIMARY KEY,name TEXT,body TEXT);
            CREATE TABLE IF NOT EXISTS handbooks(id INTEGER PRIMARY KEY,name TEXT NOT NULL,body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews(
                id INTEGER PRIMARY KEY, receipt TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
                answers TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP, decision TEXT);
            CREATE TABLE IF NOT EXISTS employees(
                id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                team TEXT NOT NULL, account TEXT UNIQUE, account_id TEXT UNIQUE, code_hash TEXT UNIQUE NOT NULL,
                admin INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS cycles(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            INSERT OR IGNORE INTO cycles(id,name) VALUES(1,'기본 회차');
            CREATE TABLE IF NOT EXISTS assignments(
                cycle_id INTEGER NOT NULL REFERENCES cycles(id), employee_id INTEGER NOT NULL REFERENCES employees(id),
                evaluator_id INTEGER NOT NULL REFERENCES employees(id),
                PRIMARY KEY(cycle_id,employee_id), CHECK(employee_id!=evaluator_id));
            CREATE TABLE IF NOT EXISTS audit_log(
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                actor TEXT NOT NULL, address TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS decision_versions(
                review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE, version INTEGER NOT NULL,
                kind TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', reviewer TEXT, reviewer_id TEXT,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(review_id,version));
            CREATE TABLE IF NOT EXISTS appeals(
                id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
                version INTEGER NOT NULL, state TEXT NOT NULL DEFAULT '접수', reason TEXT NOT NULL,
                handler_id INTEGER REFERENCES employees(id), answer TEXT,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, closed TEXT);
            CREATE TABLE IF NOT EXISTS work_logs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL REFERENCES employees(id),
                day TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, origin TEXT NOT NULL DEFAULT '직접 입력');
            CREATE TABLE IF NOT EXISTS activity(
                employee_id INTEGER NOT NULL REFERENCES employees(id), day TEXT NOT NULL, clock_in TEXT, clock_out TEXT,
                ai INTEGER, kind TEXT NOT NULL, PRIMARY KEY(employee_id,day));
            CREATE TABLE IF NOT EXISTS ai_goals(
                employee_id INTEGER NOT NULL REFERENCES employees(id), day TEXT NOT NULL, name TEXT NOT NULL,
                target REAL NOT NULL, actual REAL NOT NULL, direction TEXT NOT NULL, PRIMARY KEY(employee_id,day,name));
            CREATE TABLE IF NOT EXISTS ai_standards(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_evaluations(
                id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL REFERENCES employees(id),
                evaluator_id INTEGER NOT NULL REFERENCES employees(id), standard_id INTEGER NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
                result TEXT NOT NULL, scores TEXT NOT NULL, total REAL NOT NULL, opinion TEXT NOT NULL,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS agent_messages(
                id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL REFERENCES employees(id),
                role TEXT NOT NULL, body TEXT NOT NULL, data TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE INDEX IF NOT EXISTS agent_owner ON agent_messages(employee_id,id);
            CREATE INDEX IF NOT EXISTS work_owner ON work_logs(employee_id,day);
            CREATE TABLE IF NOT EXISTS issues(
                id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER REFERENCES employees(id), kind TEXT NOT NULL,
                body TEXT NOT NULL, section TEXT, state TEXT NOT NULL DEFAULT '접수', owner_id INTEGER REFERENCES employees(id),
                due TEXT, answer TEXT, public_title TEXT, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, closed TEXT);
            CREATE TABLE IF NOT EXISTS issue_officer(employee_id INTEGER NOT NULL REFERENCES employees(id));
            CREATE TABLE IF NOT EXISTS holidays(day TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS drafts(
                employee_id INTEGER PRIMARY KEY REFERENCES employees(id), answers TEXT NOT NULL,
                updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS sessions(
                token_hash TEXT PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id),
                started INTEGER NOT NULL, seen INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS mvps(
                cycle_id INTEGER NOT NULL REFERENCES cycles(id), evaluator_id INTEGER NOT NULL REFERENCES employees(id),
                review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
                reason TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(cycle_id,evaluator_id));
            CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
                BEGIN SELECT RAISE(ABORT,'감사 기록은 수정할 수 없습니다.'); END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
                BEGIN SELECT RAISE(ABORT,'감사 기록은 삭제할 수 없습니다.'); END;
        """)
        db.execute('BEGIN IMMEDIATE')
        columns = {r[1] for r in db.execute('PRAGMA table_info(reviews)')}
        for name,kind in (('revision','INTEGER'),('reviewer','TEXT'),('reviewer_id','TEXT'),('decided','TEXT'),
                          ('employee_id','INTEGER REFERENCES employees(id)'),('cycle_id','INTEGER REFERENCES cycles(id)'),('withdrawn','TEXT')):
            if name not in columns:
                db.execute(f'ALTER TABLE reviews ADD COLUMN {name} {kind}')
        columns = {r[1] for r in db.execute('PRAGMA table_info(cycles)')}
        for name,kind in (('starts','TEXT'),('ends','TEXT'),('decide_ends','TEXT'),('appeal_days','INTEGER NOT NULL DEFAULT 7'),
                          ('revision','INTEGER REFERENCES rubrics(id)')):
            if name not in columns:
                db.execute(f'ALTER TABLE cycles ADD COLUMN {name} {kind}')
        # 이의 제기 기간을 규정에 맞춰 영업일로 센다.
        db.execute('UPDATE cycles SET appeal_days=5 WHERE starts IS NULL AND appeal_days=7')
        db.execute("""INSERT INTO decision_versions(review_id,version,kind,decision,reviewer,reviewer_id,created)
            SELECT id,1,'확정',decision,reviewer,reviewer_id,coalesce(decided,created) FROM reviews r
            WHERE decision IS NOT NULL AND NOT EXISTS(SELECT 1 FROM decision_versions WHERE review_id=r.id)""")
        db.execute("INSERT OR IGNORE INTO rubrics VALUES(1,?,?)",('예시 평가 가이드 · 사내 규정 아님',rag.SAMPLE))
        split_demo(db)
        # 공용 평가자 키는 폐지했다. 남아 있으면 지운다.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone():
            db.execute("DELETE FROM settings WHERE name='operator_key'")


def add_employee(db, actor, number, name, team, account=None, admin=False):
    number,name,team = text(number,30,'사번'),text(name,60,'이름'),text(team,60,'소속')
    account = text(account,200,'로그인 계정',False)
    code = secrets.token_urlsafe(24)
    try:
        db.execute('INSERT INTO employees(number,name,team,account,code_hash,admin) VALUES(?,?,?,?,?,?)',
                   (number,name,team,account and account.lower(),public_id(code),int(admin is True)))
    except sqlite3.IntegrityError:
        raise Problem(409,'duplicate','이미 등록된 사번 또는 로그인 계정입니다.') from None
    audit(db,actor,'직원 등록',number+(' · 관리자' if admin is True else ''))
    return code


def update_employee(db, actor, data):
    person,_ = employee(db,number_id(data['id']))
    if type(data['admin'])!=bool or type(data['active'])!=bool:
        raise ValueError
    name,team = text(data['name'],60,'이름'),text(data['team'],60,'소속')
    account = text(data.get('account'),200,'로그인 계정',False)
    account = account and account.lower()
    old = db.execute('SELECT account FROM employees WHERE id=?',(person.id,)).fetchone()[0]
    try:
        db.execute('UPDATE employees SET name=?,team=?,admin=?,active=?,account=? WHERE id=?',
                   (name,team,int(data['admin']),int(data['active']),account,person.id))
        if account != old:
            db.execute('UPDATE employees SET account_id=NULL WHERE id=?',(person.id,))
    except sqlite3.IntegrityError:
        raise Problem(409,'duplicate','이미 등록된 로그인 계정입니다.') from None
    if not data['active'] or data['admin']!=bool(person.admin):  # 권한이 바뀌면 다시 로그인하게 한다.
        db.execute('DELETE FROM sessions WHERE employee_id=?',(person.id,))
    if not has_admin(db):
        raise Problem(409,'last_admin','재직 중인 관리자가 한 명 이상 있어야 합니다.')
    audit(db,actor,'직원 정보 변경',f"{person.number} · {'재직' if data['active'] else '퇴사'}"+(' · 관리자' if data['admin'] else ''))


def has_admin(db):
    return bool(db.execute('SELECT 1 FROM employees WHERE admin=1 AND active=1').fetchone())


def reissue(db, actor, key):
    person,active = employee(db,key)
    if not active:
        raise Problem(409,'inactive','퇴사 처리된 직원입니다.')
    code = secrets.token_urlsafe(24)
    db.execute('UPDATE employees SET code_hash=? WHERE id=?',(public_id(code),person.id))
    db.execute('DELETE FROM sessions WHERE employee_id=?',(person.id,))
    audit(db,actor,'개인 코드 재발급',person.number)
    return code


def assign(db, actor, employee_id, evaluator_id, cycle=None):
    target,_ = employee(db,number_id(employee_id))
    cycle = current_cycle(db) if cycle is None else get_cycle(db,number_id(cycle)).id
    if evaluator_id is None:
        db.execute('DELETE FROM assignments WHERE cycle_id=? AND employee_id=?',(cycle,target.id))
        return audit(db,actor,'담당 해제',target.number)
    evaluator,active = employee(db,number_id(evaluator_id))
    if evaluator.id==target.id:
        raise Problem(400,'self_review','본인을 평가자로 지정할 수 없습니다.')
    if not active:
        raise Problem(409,'inactive','퇴사 처리된 직원은 평가자로 지정할 수 없습니다.')
    db.execute('INSERT OR REPLACE INTO assignments VALUES(?,?,?)',(cycle,target.id,evaluator.id))
    audit(db,actor,'담당 배정',f'{target.number} → {evaluator.number}')


def backup(target=None):
    """실행 중에도 안전한 SQLite 백업을 만들고 무결성을 확인한다."""
    if target is None:
        folder = REVIEW_DB.parent/'backups'
        folder.mkdir(mode=0o700,exist_ok=True)
        target = folder/f'reviews-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite3'
    target = Path(target)
    if target.exists():
        raise ValueError('같은 이름의 파일이 이미 있습니다.')
    target.touch(mode=0o600)
    copy(REVIEW_DB,target)
    return target


def copy(source, target):
    a = sqlite3.connect(f'{Path(source).resolve().as_uri()}?mode=ro',uri=True)
    b = sqlite3.connect(target)
    try:
        a.backup(b)
        if b.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise ValueError('백업 무결성 검사에 실패했습니다.')
    finally:
        a.close()
        b.close()


def daily_backup():
    folder = REVIEW_DB.parent/'backups'
    if not list(folder.glob(f'reviews-{date.today():%Y%m%d}-*.sqlite3')):
        return backup()


def restore(source):
    """백업본을 검사한 뒤 교체한다. 교체 전 상태도 백업한다."""
    try:
        db = sqlite3.connect(f'{Path(source).resolve().as_uri()}?mode=ro',uri=True)
        try:
            valid = (db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and
                     db.execute("SELECT count(*) FROM sqlite_master WHERE name IN ('reviews','rubrics')").fetchone()[0]==2)
        finally:
            db.close()
    except sqlite3.Error:
        valid = False
    if not valid:
        raise ValueError('직원 평가 백업 파일이 아니거나 손상되었습니다.')
    previous = backup()
    copy(source,REVIEW_DB)
    prepare_reviews()
    with connect(True) as db:
        db.execute('DELETE FROM sessions')
        audit(db,'서버 명령','백업 복원',Path(source).name)
    return previous


def purge(before, confirm=False):
    """기준일 이전에 제출된 평가를 센다. confirm이면 삭제한다."""
    day = date.fromisoformat(before).isoformat()
    with connect(True) as db:
        # 처리 중인 이의 제기가 있는 평가는 남긴다.
        old = """FROM reviews WHERE created<? AND NOT EXISTS(
            SELECT 1 FROM appeals WHERE review_id=reviews.id AND state IN ('접수','검토 중'))"""
        count = db.execute('SELECT count(*) '+old,(day,)).fetchone()[0]
        if confirm:
            db.execute('DELETE '+old,(day,))
            db.execute('DELETE FROM drafts WHERE updated<?',(day,))
            db.execute('DELETE FROM work_logs WHERE day<?',(day,))
            db.execute('DELETE FROM agent_messages WHERE created<?',(day,))
            db.execute("DELETE FROM issues WHERE created<? AND state NOT IN ('접수','처리 중')",(day,))
            db.execute('DELETE FROM activity WHERE day<?',(day,))
            db.execute('DELETE FROM ai_goals WHERE day<?',(day,))
            db.execute('DELETE FROM ai_evaluations WHERE created<?',(day,))
            audit(db,'서버 명령','보관 기간 경과 삭제',f'{day} 이전 {count}건')
    return count


class ReviewHandler(IssueRoutes, StatsRoutes, AiRoutes, AppealRoutes, AgentRoutes, WorkRoutes, BaseHandler):
    def address(self):
        return self.client_address[0]

    def limited(self, failed=False):
        """개인 코드 추측을 막기 위해 주소별 실패 횟수를 제한한다."""
        now = time.monotonic()
        with FAIL_LOCK:
            for key in [k for k,v in FAILURES.items() if v[-1]<=now-FAIL_WINDOW]:
                del FAILURES[key]
            recent = [t for t in FAILURES.get(self.address(),[]) if t>now-FAIL_WINDOW]
            if failed:
                recent.append(now)
                FAILURES[self.address()] = recent
            return len(recent)>=FAIL_LIMIT

    def person(self, db, admin=False):
        query = 'SELECT id,number,name,team,admin FROM employees WHERE active=1 AND '
        account_id = self.principal()
        if account_id:
            row = db.execute(query+'account_id=?',(account_id,)).fetchone()
            if not row:
                # 첫 로그인 때 명부의 이메일과 연결하고, 이후에는 변하지 않는 계정 ID만 쓴다.
                account = self.headers.get('X-MS-CLIENT-PRINCIPAL-NAME','').strip().lower()
                row = db.execute(query+'account=? AND account_id IS NULL',(account,)).fetchone() if account else None
                if row:
                    db.execute('UPDATE employees SET account_id=? WHERE id=?',(account_id,row[0]))
                    audit(db,Person(*row,self.address()),'로그인 계정 연결',row[1])
            if not row:
                raise Problem(403,'forbidden','직원 명부에 없는 계정입니다. 관리자에게 문의해 주세요.')
        else:
            token = public_id(self.headers.get('Authorization','').removeprefix('Bearer '))
            now = int(time.time())
            row = db.execute(query+'id=(SELECT employee_id FROM sessions WHERE token_hash=? AND seen>? AND started>?)',
                             (token,now-IDLE_SECONDS,now-SESSION_SECONDS)).fetchone()
            if not row:
                raise Problem(401,'unauthorized','로그인이 필요하거나 시간이 지나 로그아웃되었습니다. 다시 로그인해 주세요.')
            db.execute('UPDATE sessions SET seen=? WHERE token_hash=?',(now,token))
        person = Person(*row,self.address())
        if admin and not person.admin:
            raise Problem(403,'forbidden','관리자 권한이 필요합니다.')
        return person

    def open_entry(self):
        """코드 없이 이름만 골라 들어가는 방식. 관리자도 포함하므로 이 컴퓨터에서만 쓰는 서버일 때만 켤 수 있다."""
        local = ('127.0.0.1','localhost','::1')
        return (os.getenv('OPEN_ENTRY')=='1' and os.getenv('HOST','127.0.0.1') in local and not self.principal() and
                self.address() in ('127.0.0.1','::1') and urlsplit('//'+self.headers.get('Host','')).hostname in local)

    def entry_people(self):
        if not self.open_entry():
            raise Problem(403,'forbidden','개인 코드로 로그인해 주세요.')
        with connect() as db:
            return [dict(id=i,name=n,number=m,team=t,admin=bool(a),evaluator=bool(e)) for i,n,m,t,a,e in db.execute(
                """SELECT id,name,number,team,admin,EXISTS(SELECT 1 FROM assignments WHERE evaluator_id=employees.id)
                OR EXISTS(SELECT 1 FROM appeals WHERE handler_id=employees.id AND state!='취소')
                FROM employees WHERE active=1 ORDER BY admin,name,id""")]

    def start_session(self, db, row, action):
        now,token = int(time.time()),secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE seen<=? OR started<=?',(now-IDLE_SECONDS,now-SESSION_SECONDS))
        db.execute('INSERT INTO sessions VALUES(?,?,?,?)',(public_id(token),row[0],now,now))
        audit(db,Person(*row,self.address()),action,row[1])
        return dict(token=token)

    def enter(self, data):
        if not self.open_entry():
            raise Problem(403,'forbidden','개인 코드로 로그인해 주세요.')
        with connect(True) as db:
            row = db.execute('SELECT id,number,name,team,admin FROM employees WHERE active=1 AND id=?',(number_id(data['id']),)).fetchone()
            if not row:
                raise Problem(404,'missing','명부에 없는 직원입니다.')
            return self.start_session(db,row,'코드 없이 입장')

    def login(self, data):
        """개인 코드를 짧게 유지되는 로그인 토큰으로 바꾼다."""
        if self.principal():
            raise Problem(409,'unsupported','Microsoft 계정으로 로그인해 주세요.')
        if self.limited():
            raise Problem(429,'rate_limited','코드를 여러 번 잘못 입력했습니다. 5분 뒤 다시 시도해 주세요.')
        code = data.get('code')
        if not isinstance(code,str):
            raise ValueError
        with connect(True) as db:
            row = db.execute('SELECT id,number,name,team,admin FROM employees WHERE active=1 AND code_hash=?',
                             (public_id(code),)).fetchone()
            if row:
                return self.start_session(db,row,'로그인')
            audit(db,Person(0,'-','알 수 없음','',0,self.address()),'로그인 실패','-')
        self.limited(failed=True)
        raise Problem(401,'unauthorized','개인 코드를 확인해 주세요.')

    def logout(self, db, person, data):
        db.execute('DELETE FROM sessions WHERE token_hash=?',
                   (public_id(self.headers.get('Authorization','').removeprefix('Bearer ')),))
        return dict(done=True)

    def do_DELETE(self):
        self.fail(405,'unsupported','지원하지 않는 요청입니다.')

    def do_GET(self):
        if self.path == '/healthz':
            return self.reply(200,dict(status='ok'))
        if self.path == '/readyz':
            with connect() as db:
                db.execute('SELECT id FROM reviews LIMIT 1')
            return self.reply(200,dict(status='ready'))
        if self.path in FILES:
            self.principal()
            file,mime = FILES[self.path]
            return self.reply(200,(ROOT/'web'/file).read_bytes(),mime)
        if self.path == '/v1/auth':
            return self.reply(200,dict(auth='entra' if self.principal() else 'code',open=self.open_entry()))
        if self.path == '/v1/people':
            return self.reply(200,self.entry_people())
        if self.path.startswith('/admin/data/'):
            with connect(True) as db:
                value = self.admin_data(db,self.person(db,admin=True),int(self.path.removeprefix('/admin/data/')))
            return self.reply(200,value)
        routes = {'/status':self.status,'/cycles':self.cycle_list,'/appeals':self.appeals,'/work':self.work,'/issues/data':self.issues,'/agent/data':self.agent,'/ai/data':self.ai_data,'/ai/mine':self.ai_mine,'/rubric/latest':self.latest_rubric,'/handbook/data':self.handbook_data,
                  '/me':self.me,'/mine':self.mine,'/rubric':self.rubric,'/reviews':self.assigned,'/mvp':self.selected,'/draft':self.draft,'/admin/data':self.admin_data}
        if self.path not in routes:
            raise Problem(404,'missing','페이지를 찾을 수 없습니다.')
        with connect(True) as db:
            value = routes[self.path](db,self.person(db,admin=self.path=='/admin/data'))
        self.reply(200,value)

    def me(self, db, person):
        return dict(number=person.number,name=person.name,team=person.team,admin=bool(person.admin))

    def cycle_list(self, db, person):
        return cycles(db)

    def status(self, db, person):
        """직원이 지금 제출할 수 있는지와 그 이유."""
        cycle = get_cycle(db,current_cycle(db))
        state = cycle_state(cycle)
        row = db.execute('SELECT id,withdrawn FROM reviews WHERE cycle_id=? AND employee_id=? ORDER BY withdrawn IS NOT NULL,id DESC',
                         (cycle.id,person.id)).fetchone()
        submitted = bool(row and not row[1])
        upcoming = db.execute('SELECT name,starts FROM cycles WHERE starts>? ORDER BY starts',(today().isoformat(),)).fetchone()
        return dict(cycle=cycle.name,ends=cycle.ends,state=state,submitted=submitted,can_submit=state=='제출 중' and not submitted,
                    next=dict(name=upcoming[0],starts=upcoming[1]) if upcoming else None)

    def mine(self, db, person):
        rows = db.execute('''SELECT id,answers,created,decision,cycle_id FROM reviews
            WHERE employee_id=? AND withdrawn IS NULL ORDER BY id DESC''',(person.id,)).fetchall()
        value = []
        for i,a,t,d,c in rows:
            cycle = get_cycle(db,c)
            appeals = db.execute('SELECT id,state,reason,answer,created,closed FROM appeals WHERE review_id=? ORDER BY id DESC',(i,))
            value.append(dict(id=i,answers=json.loads(a),created=t,decision=json.loads(d) if d else None,cycle=cycle.name,
                              can_withdraw=not d and c==current_cycle(db) and cycle_state(cycle)=='제출 중',
                              versions=versions(db,i),appeal_until=appeal_limit(db,i),
                              appeals=[dict(zip(('id','state','reason','answer','created','closed'),r)) for r in appeals]))
        return value

    def ai_mine(self, db, person):
        return confirmed(db,person.id)

    def rubric(self, db, person, latest=False):
        return self.document(rag.current(db) if latest else policy(db))

    def handbook_data(self, db, person):
        return self.document(handbook(db) or (0,'',''))

    def document(self, row):
        revision,name,body = row
        sections = [dict(section=n,title=row[0],quote=row[1]) for n,row in enumerate(rag.index(body)[0] if body else [],1)]
        return dict(revision=revision,name=name,body=body,sections=sections)

    def latest_rubric(self, db, person):
        return self.rubric(db,person,latest=True)

    def assigned(self, db, person):
        rows = db.execute("""SELECT r.id,e.id,e.number,e.name,e.team,r.answers,r.created,r.decision IS NOT NULL,c.id,c.name,
            (SELECT state FROM appeals p WHERE p.review_id=r.id AND p.state!='취소' ORDER BY p.id DESC LIMIT 1)
            FROM reviews r JOIN assignments a ON a.cycle_id=r.cycle_id AND a.employee_id=r.employee_id
            JOIN employees e ON e.id=r.employee_id JOIN cycles c ON c.id=r.cycle_id
            WHERE a.evaluator_id=? AND r.employee_id!=? AND r.withdrawn IS NULL ORDER BY e.name,e.id,r.id DESC""",(person.id,person.id))
        return [dict(id=i,employee=e,number=n,name=name,team=team,period=json.loads(a)[2],created=t,done=bool(d),
                     cycle=c,cycle_name=label,appeal=p) for i,e,n,name,team,a,t,d,c,label,p in rows]

    def admin_data(self, db, person, cycle=None):
        cycle = current_cycle(db) if cycle is None else get_cycle(db,cycle).id
        people = db.execute("""SELECT e.id,e.number,e.name,e.team,e.account,e.admin,e.active,a.evaluator_id,
            (SELECT count(*) FROM reviews r WHERE r.employee_id=e.id AND r.cycle_id=? AND r.withdrawn IS NULL)
            FROM employees e LEFT JOIN assignments a ON a.employee_id=e.id AND a.cycle_id=? ORDER BY e.active DESC,e.name,e.id""",(cycle,cycle))
        unlinked = db.execute('SELECT id,answers,created FROM reviews WHERE employee_id IS NULL ORDER BY id')
        log = db.execute('SELECT at,actor,address,action,target FROM audit_log ORDER BY id DESC LIMIT 200')
        appeals = db.execute("""SELECT p.id,p.state,p.created,p.handler_id,e.name,e.number,c.name FROM appeals p
            JOIN reviews r ON r.id=p.review_id JOIN employees e ON e.id=r.employee_id JOIN cycles c ON c.id=r.cycle_id
            WHERE p.state!='취소' ORDER BY p.state IN ('접수','검토 중') DESC,p.id DESC""")
        return dict(
            cycle=cycle,cycles=cycles(db),latest=rag.current(db)[0],
            appeals=[dict(zip(('id','state','created','handler','name','number','cycle'),r),**answer_due(db,r[1],r[2])) for r in appeals.fetchall()],
            planned=planned_cycle(db),holidays=[r[0] for r in db.execute('SELECT day FROM holidays ORDER BY day')],
            employees=[dict(id=i,number=n,name=name,team=t,account=c,admin=bool(m),active=bool(v),evaluator=e,submitted=s)
                       for i,n,name,t,c,m,v,e,s in people],
            unlinked=[dict(id=i,name=json.loads(a)[0],team=json.loads(a)[1],created=t) for i,a,t in unlinked],
            mvps=[dict(evaluator=v,name=n,number=m,reason=r,created=t) for v,n,m,r,t in db.execute(
                """SELECT v.name,e.name,e.number,m.reason,m.created FROM mvps m JOIN employees v ON v.id=m.evaluator_id
                JOIN reviews r ON r.id=m.review_id JOIN employees e ON e.id=r.employee_id WHERE m.cycle_id=? ORDER BY v.name""",(cycle,))],
            audit=[dict(at=t,actor=a,address=i,action=x,target=g) for t,a,i,x,g in log])

    def do_POST(self):
        self.same_origin()
        self.principal()
        data = self.payload(2_000_000 if self.path=='/admin/ai/import' else 64000)
        if self.path == '/login':
            return self.reply(200,self.login(data))
        if self.path == '/enter':
            return self.reply(200,self.enter(data))
        routes = {'/issues/add':self.add_issue,'/issues/cancel':self.cancel_issue,'/issues/resolve':self.resolve_issue,
                  '/admin/issue':self.assign_issue,'/admin/officer':self.set_officer,'/admin/holidays':self.set_holidays,
                  '/overview':self.overview,'/stats':self.stats,'/guide':self.guide,'/submit':self.submit,'/review':self.review,'/decision':self.decide,'/correct':self.correct,'/withdraw':self.withdraw,
                  '/ai/stats':self.ai_stats,'/ai/draft':self.ai_draft,'/ai/confirm':self.ai_confirm,'/admin/ai/standard':self.ai_standard,'/admin/ai/import':self.ai_import,
                  '/admin/ai/demo':self.ai_demo,'/agent/say':self.say,'/agent/clear':self.clear_agent,'/work/add':self.add_work,'/work/import':self.import_work,'/work/delete':self.delete_work,'/work/search':self.search_work,
                  '/appeal':self.appeal,'/appeal/cancel':self.cancel_appeal,'/appeal/view':self.appeal_view,'/appeal/resolve':self.resolve,
                  '/admin/cycle':self.cycle,'/admin/appeal':self.assign_appeal,
                  '/logout':self.logout,'/draft':self.keep,
                  '/mvp/search':self.find,'/mvp/select':self.select,
                  '/rubric':self.publish,'/handbook/ask':self.ask_handbook,'/admin/handbook':self.publish_handbook,'/admin/employee':self.create,'/admin/employee/update':self.change,
                  '/admin/code':self.code,'/admin/assign':self.assignment,'/admin/link':self.link}
        if self.path not in routes:
            raise Problem(404,'missing','요청을 확인해 주세요.')
        with connect(True) as db:
            person = self.person(db,admin=self.path.startswith('/admin/') or self.path=='/rubric')
            value = routes[self.path](db,person,data)
        self.reply(200,value)

    def guide(self, db, person, data):
        """평가 기준 RAG."""
        return self.ask(policy(db),data,'내부 규정에 관한 질문이라면 내부 규정 탭에서 찾아 주세요.')

    def ask_handbook(self, db, person, data):
        """내부 규정 RAG."""
        row = handbook(db)
        if not row:
            raise Problem(409,'empty','등록된 내부 규정이 없습니다. 관리자에게 등록을 요청해 주세요.')
        return self.ask(row,data,'평가 방법에 관한 질문이라면 자기평가나 평가자 화면의 평가 기준에서 찾아 주세요.',rag.lookup)

    def ask(self, document, data, hint, search=rag.search):
        query = data.get('query')
        if not isinstance(query,str) or not 1<=len(query.strip())<=500:
            raise ValueError
        found = search(document,query)
        if not found['citations']:
            found['answer'] = '관련 조항을 찾지 못했습니다. 핵심 단어로 다시 검색해 주세요. '+hint
        return found

    def draft(self, db, person):
        row = db.execute('SELECT answers FROM drafts WHERE employee_id=?',(person.id,)).fetchone()
        return dict(answers=json.loads(row[0]) if row else [])

    def keep(self, db, person, data):
        """작성 중인 답변을 본인만 볼 수 있게 보관한다. 제출하면 지운다."""
        answers = data.get('answers')
        if (not isinstance(answers,list) or len(answers)>8 or
            any(not isinstance(a,str) or len(a)>limit for a,limit in zip(answers,LIMITS))):
            raise ValueError
        db.execute('INSERT OR REPLACE INTO drafts(employee_id,answers) VALUES(?,?)',(person.id,json.dumps(answers)))
        return dict(saved=True)

    def submit(self, db, person, data):
        answers = data.get('answers')
        if not isinstance(answers,list) or len(answers)!=8:
            raise ValueError
        answers = [person.name,*answers[1:]]  # 이름은 입력값이 아니라 명부를 따른다.
        for a,limit in zip(answers,LIMITS):
            if not isinstance(a,str) or not a.strip() or len(a)>limit:
                raise ValueError
        now = self.status(db,person)
        if now['submitted']:
            raise Problem(409,'duplicate','이번 회차에 이미 제출했습니다. 고치려면 내 평가 결과에서 회수해 주세요.')
        if not now['can_submit']:
            raise Problem(409,'closed','지금은 제출 기간이 아닙니다. 마감 연장은 관리자에게 문의해 주세요.')
        revision,cycle = policy(db)[0],current_cycle(db)
        if data.get('revision',revision)!=revision:
            raise Problem(409,'changed','평가 기준이 변경되었습니다. 답변을 수정한 뒤 전체 검토에서 새 기준을 확인해 주세요.')
        again = db.execute('SELECT id FROM reviews WHERE cycle_id=? AND employee_id=? AND withdrawn IS NOT NULL',(cycle,person.id)).fetchone()
        if again:
            number = again[0]
            db.execute('UPDATE reviews SET answers=?,revision=?,created=CURRENT_TIMESTAMP,withdrawn=NULL WHERE id=?',
                       (json.dumps(answers),revision,number))
        else:
            number = db.execute('INSERT INTO reviews(receipt,owner,answers,revision,employee_id,cycle_id) VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16),'',json.dumps(answers),revision,person.id,cycle)).lastrowid
        db.execute('DELETE FROM drafts WHERE employee_id=?',(person.id,))
        audit(db,person,'자기평가 제출',f'평가 #{number}')
        return dict(id=number)

    def withdraw(self, db, person, data):
        """확정 전 제출을 마감 전에 거둬들여 다시 쓴다. 같은 번호로 다시 제출된다."""
        number = number_id(data['id'])
        row = db.execute('''SELECT answers,cycle_id,decision FROM reviews
            WHERE id=? AND employee_id=? AND withdrawn IS NULL''',(number,person.id)).fetchone()
        if not row:
            raise Problem(404,'missing','본인의 제출이 아니거나 없는 제출입니다.')
        if row[2] or row[1]!=current_cycle(db) or cycle_state(get_cycle(db,row[1]))!='제출 중':
            raise Problem(409,'closed','평가가 확정되었거나 제출 기간이 끝나 회수할 수 없습니다.')
        db.execute('UPDATE reviews SET withdrawn=CURRENT_TIMESTAMP WHERE id=?',(number,))
        db.execute('INSERT OR REPLACE INTO drafts(employee_id,answers) VALUES(?,?)',(person.id,row[0]))
        audit(db,person,'제출 회수',f'평가 #{number}')
        return dict(saved=True)

    def allowed(self, db, person, number):
        """담당자에게만 평가를 돌려준다. 권한이 없으면 존재 여부도 알리지 않는다."""
        row = db.execute("""SELECT r.id,r.answers,r.created,r.decision,r.reviewer,r.decided,b.id,b.name,b.body,r.cycle_id
            FROM reviews r JOIN assignments a ON a.cycle_id=r.cycle_id AND a.employee_id=r.employee_id
            LEFT JOIN rubrics b ON b.id=r.revision
            WHERE r.id=? AND a.evaluator_id=? AND r.employee_id!=? AND r.withdrawn IS NULL""",(number_id(number),person.id,person.id)).fetchone()
        if not row:
            raise Problem(404,'missing','담당하는 평가가 아니거나 없는 평가입니다.')
        return row

    def review(self, db, person, data):
        i,a,t,d,reviewer,decided,v,name,body,_ = self.allowed(db,person,data['id'])
        audit(db,person,'답변 열람',f'평가 #{i}')
        answers = json.loads(a)
        return dict(id=i,answers=answers,created=t,decision=json.loads(d) if d else None,reviewer=reviewer,decided=decided,
                    revision=v,document=name,evidence=rag.evidence((v,name,body),answers) if v else [],
                    ai=next(iter(confirmed(db,db.execute('SELECT employee_id FROM reviews WHERE id=?',(i,)).fetchone()[0])),None),**self.view(db,i))

    def view(self, db, number):
        """평가자 화면에 보일 결과 이력과 이의 제기 상태(내용은 제외)."""
        appeal = latest_appeal(db,number)
        return dict(versions=versions(db,number,names=True),appeal=appeal,locked=bool(appeal and appeal['state'] in OPEN))

    def decide(self, db, person, data):
        row = self.allowed(db,person,data['id'])
        number,value = row[0],decision_of(data)
        if row[3]:
            raise Problem(409,'closed','이미 확정된 평가입니다. 목록을 새로고침해 주세요.')
        cycle = get_cycle(db,row[-1])
        if cycle_state(cycle)=='마감':
            raise Problem(409,'closed','평가 마감일이 지났습니다. 관리자에게 기간 연장을 요청해 주세요.')
        add_version(db,number,person,value,'확정')
        audit(db,person,'평가 확정',f'평가 #{number}')
        return self.view(db,number)

    def selected(self, db, person):
        rows = db.execute("""SELECT m.cycle_id,m.review_id,e.name,e.number,m.reason,m.created FROM mvps m JOIN reviews r ON r.id=m.review_id
            JOIN employees e ON e.id=r.employee_id WHERE m.evaluator_id=? ORDER BY m.cycle_id DESC""",(person.id,))
        return [dict(zip(('cycle','id','name','number','reason','created'),r)) for r in rows]

    def find(self, db, person, data):
        """담당 직원의 고른 회차의 최신 제출에서만 후보를 찾는다."""
        query = data.get('query')
        if not isinstance(query,str) or len(query)>200:
            raise ValueError
        cycle = get_cycle(db,number_id(data['cycle'])).id if 'cycle' in data else current_cycle(db)
        rows = db.execute("""SELECT r.id,e.name,e.number,e.team,r.answers,r.decision FROM assignments a
            JOIN employees e ON e.id=a.employee_id AND e.active=1
            JOIN reviews r ON r.id=(SELECT max(id) FROM reviews WHERE employee_id=a.employee_id AND cycle_id=a.cycle_id AND withdrawn IS NULL)
            WHERE a.cycle_id=? AND a.evaluator_id=? AND a.employee_id!=?""",(cycle,person.id,person.id)).fetchall()
        revision,name,body = policy(db)
        # 질문이 비어 있으면 급여·휴가 등은 빼고 평가 항목에 해당하는 조항 제목으로 찾는다.
        cited = [rag.search((revision,name,body),topic)['citations'][:1] for topic in CRITERIA]
        titles = ' '.join(CRITERIA+[c['title'] for group in cited for c in group])
        info = {r[0]:r for r in rows}
        found = mvp_search.search([(r[0],json.loads(r[4])) for r in rows],query,titles)
        audit(db,person,'MVP 후보 검색',', '.join(f'평가 #{i}' for i,_ in found) or '결과 없음')
        items = []
        for i,evidence in found:
            _,who,number,team,_,decision = info[i]
            items.append(dict(id=i,name=who,number=number,team=team,evidence=evidence,
                              scores=json.loads(decision)['scores'] if decision else None))
        return dict(candidates=items,searched=len(rows),document=name,revision=revision,
                    by_rubric=not mvp_search.words(query))

    def select(self, db, person, data):
        row = self.allowed(db,person,data['id'])
        number = row[0]
        reason,cycle = sentence(data.get('reason'),'선정 사유'),row[-1]
        if not row[3]:
            raise Problem(409,'not_decided','평가를 먼저 확정한 직원만 MVP로 선정할 수 있습니다.')
        db.execute('INSERT OR REPLACE INTO mvps(cycle_id,evaluator_id,review_id,reason) VALUES(?,?,?,?)',
                   (cycle,person.id,number,reason))
        audit(db,person,'MVP 선정',f'평가 #{number}')
        return next(m for m in self.selected(db,person) if m['cycle']==cycle)

    def publish(self, db, person, data):
        return self.save_document(db,person,data,'rubrics',rag.current(db)[0],'평가 기준 공개')

    def publish_handbook(self, db, person, data):
        return self.save_document(db,person,data,'handbooks',(handbook(db) or (0,))[0],'내부 규정 공개')

    def save_document(self, db, person, data, table, latest, action):
        name,body = data['name'],data['body']
        if (not isinstance(name,str) or not 1<=len(name.strip())<=80 or
            not isinstance(body,str) or not 1<=len(body)<=20000):
            raise ValueError
        try:
            rag.index(body)
        except ValueError:
            raise Problem(400,'format','각 항목에 # 제목과 다음 줄에 본문을 넣어주세요. 항목당 1,800자, 최대 60개입니다.') from None
        if data['revision']!=latest:
            raise Problem(409,'changed','다른 관리자가 문서를 변경했습니다. 새로고침해 주세요.')
        revision = db.execute(f'INSERT INTO {table}(name,body) VALUES(?,?)',(name.strip(),body)).lastrowid
        audit(db,person,action,f'v{revision}')
        return dict(revision=revision)

    def create(self, db, person, data):
        code = add_employee(db,person,data['number'],data['name'],data['team'],data.get('account'),data.get('admin'))
        return dict(code=None if self.principal() else code)

    def change(self, db, person, data):
        update_employee(db,person,data)
        return dict(saved=True)

    def code(self, db, person, data):
        if self.principal():
            raise Problem(409,'unsupported','Microsoft 계정 로그인에서는 개인 코드를 쓰지 않습니다.')
        return dict(code=reissue(db,person,number_id(data['id'])))

    def assignment(self, db, person, data):
        assign(db,person,data['employee'],data['evaluator'],data.get('cycle'))
        return dict(saved=True)

    def set_holidays(self, db, person, data):
        return save_holidays(db,person,data)

    def cycle(self, db, person, data):
        return dict(id=save_cycle(db,person,data))

    def link(self, db, person, data):
        target,_ = employee(db,number_id(data['employee']))
        changed = db.execute('UPDATE reviews SET employee_id=?,cycle_id=? WHERE id=? AND employee_id IS NULL',
                             (target.id,current_cycle(db),number_id(data['review']))).rowcount
        if not changed:
            raise Problem(409,'closed','이미 연결되었거나 없는 제출입니다.')
        audit(db,person,'이전 제출 연결',f"평가 #{data['review']} → {target.number}")
        return dict(saved=True)
