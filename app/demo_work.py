"""온결랩 2026년 하반기 시연 자료. 가상 사번과 기존 시연 제출이 일치하는 직원만 대상으로 한다."""
from datetime import date, timedelta

from records import audit, employee
from worklog import entry, store

# 핵심 지표, 보조 지표, 확인 작업, AI 활용 사례. 개인 메모는 읽지 않는다.
CASES = {
    '김하늘': (('첫 응답 시간(초)',420,400,'낮음'),('당일 해결률(%)',90,93,'높음'),
             '야간 대기열에서 긴급 문의가 뒤로 밀리는 사례 14건을 분류했습니다.',
             '익명 문의로 답변 초안을 만들고 환불 안내 문구 3곳을 직접 수정했습니다.'),
    '이도윤': (('모의 장애 복구 시간(분)',30,26,'낮음'),('복구 훈련(회)',6,6,'높음'),
             '복구 훈련에서 경보가 겹치는 구간 4곳을 찾아 호출 순서를 바꿨습니다.',
             '가상 장애 로그를 요약하고 복구 시각 2건을 원본과 대조해 수정했습니다.'),
    '박서진': (('가입 완료율(%)',75,76,'높음'),('오류 문구 적용 팀(개)',2,3,'높음'),
             '가입 화면 사용성 검사에서 인증 버튼을 찾지 못한 사례 5건을 관찰했습니다.',
             '오류 안내 후보 12개를 생성하고 접근성 지침에 맞는 4개를 골랐습니다.'),
    '최가온': (('경비 정산 반려율(%)',7,8,'낮음'),('증빙 누락(건)',10,14,'낮음'),
             '정산 반려 사례를 유형별로 검토해 영수증 누락 14건을 확인했습니다.',
             '가상 영수증으로 증빙 안내를 만들고 숙박 한도 예시를 수정했습니다.'),
    '정유진': (('신규 계약(건)',12,14,'높음'),('계약 소요 기간(일)',32,30,'낮음'),
             '제품 시연 후 48시간 내 상담한 고객군과 다른 고객군의 전환을 비교했습니다.',
             '가상 고객 질문으로 시연 대본을 만들고 지원 범위를 벗어난 약속 2개를 삭제했습니다.'),
    '한지호': (('주간 보고서 작성 시간(분)',60,45,'낮음'),('매출 대조 완료(주)',8,8,'높음'),
             '매출 데이터 중복 검증에서 취소 후 재결제된 거래 7건을 분리했습니다.',
             '합성 거래로 검증 쿼리 초안을 만들고 취소 거래 테스트 5개를 보강했습니다.'),
    '오수아': (('신입 교육 수료율(%)',95,96,'높음'),('기한 내 미수료(명)',1,2,'낮음'),
             '실습 계정 발급 지연이 수료에 미치는 영향을 확인하려고 입사 첫 주 일정을 검토했습니다.',
             '교육 퀴즈 20개를 생성하고 실제 실습 절차와 다른 문항 4개를 교체했습니다.'),
    '강민재': (('권한 회수 기간(일)',1,1.2,'낮음'),('권한 검토 완료(건)',40,40,'높음'),
             '휴일 권한 회수 지연 사례 6건에서 대체 승인자 지정 누락을 확인했습니다.',
             '가상 계정으로 권한 이관 점검표를 만들고 예외 처리 항목 3개를 추가했습니다.'),
    '문채원': (('뉴스레터 클릭률(%)',5,5.3,'높음'),('뉴스레터 발행(회)',6,6,'높음'),
             '모바일 기기 4종에서 뉴스레터 버튼이 잘리는 조건을 재현했습니다.',
             '뉴스레터 제목 시안 10개 중 과장 표현을 제외한 2개로 비교 실험을 했습니다.'),
    '배현우': (('재고 오차율(%)',1,0.6,'낮음'),('검수 적용 거점(개)',2,2,'높음'),
             '바코드 검수 중 라벨 훼손 11건을 발견하고 재발행 동선을 점검했습니다.',
             '가상 입고 사례로 교육 문제를 만들고 반품 처리 순서를 수정했습니다.'),
    '신다은': (('자동 테스트 비율(%)',85,89,'높음'),('반복 실행 실패율(%)',3,2,'낮음'),
             '초기화 도구 적용 전후에 동일한 테스트 묶음을 50회 반복 실행했습니다.',
             '경계값 테스트 후보를 생성하고 중복 8건을 제외해 회귀 검사에 추가했습니다.'),
    '장시윤': (('납기 준수율(%)',95,92,'높음'),('지연 납품(건)',5,8,'낮음'),
             '선적 알림이 누락된 주문 3건에서 공급사별 시간대 차이를 확인했습니다.',
             '가상의 배송 일정으로 지연 안내문을 만들고 약속 날짜는 직접 확인했습니다.'),
    '임나래': (('검색 실패율(%)',10,7,'낮음'),('동의어 등록(개)',100,120,'높음'),
             '기술 문서 검색에 실패한 약어 30개를 제품 정식 명칭과 연결했습니다.',
             '동의어 후보를 생성한 뒤 제품명이 비슷한 오답 9개를 제외했습니다.'),
    '류건우': (('누수 감지 시간(분)',30,14,'낮음'),('누수 모의 훈련(회)',8,8,'높음'),
             '습도가 높은 위치에서 발생한 센서 오탐 5건을 도면에 표시했습니다.',
             '모의 훈련 기록을 표로 정리하고 경보 시각을 수기로 재확인했습니다.'),
    '서지율': (('신규 제휴사 개통(곳)',30,34,'높음'),('첫 주문 제휴사(곳)',30,28,'높음'),
             '첫 주문이 없는 제휴사 6곳에서 상품 등록 단계의 이탈 원인을 조사했습니다.',
             '제휴사 교육용 예시 질문을 만들고 정산일 관련 답변을 직접 고쳤습니다.'),
}


def logs(name, details):
    primary, secondary, check, ai = CASES[name]
    goal, result, team, fix, plan = details
    return [entry('2026-'+day,title,body) for day,title,body in [
        ('07-08','목표 설정 · '+primary[0],goal),
        ('08-19','중간 점검 · '+primary[0],check),
        ('09-15','협업 · '+primary[0],team),
        ('10-21','문제 해결 · '+primary[0],fix),
        ('11-11','AI 활용과 검토 · '+primary[0],ai),
        ('12-04','보조 지표 · '+secondary[0],f'목표 {secondary[1]} 대비 실적 {secondary[2]}을 집계했습니다.'),
        ('12-15','성과 · '+primary[0],result),
        ('12-18','다음 반기 계획',plan)]]


def activity(n):
    for offset in range(79):
        day = date(2026,10,1)+timedelta(days=offset)
        if day.weekday()>=5 or day.day in (5,9) and day.month==10:
            continue
        k = offset+n*7
        if k%23==0:
            yield day.isoformat(),None,None,None,'휴가' if k%2 else '출장'
            continue
        arrival = '09:18' if k%(11+n%6)==0 else f'08:{40+k%20}'
        leave = '17:43' if k%37==0 else f'18:{k%25:02d}'
        uses = 1+k%5 if k%10<3+n%7 else 0
        yield day.isoformat(),arrival,leave,uses,'재택' if day.weekday()==2 else '근무'


def populate(db, actor, rows):
    counts = dict(saved=0,logs=0,days=0,goals=0)
    for n,(name,role,month,details,*_) in enumerate(rows):
        if month!=12 or name not in CASES:
            continue
        match = db.execute("""SELECT e.id FROM employees e WHERE e.number=? AND e.active=1
            AND e.name=? AND EXISTS(SELECT 1 FROM reviews r WHERE r.employee_id=e.id AND r.owner=?)""",
            ('DEMO-'+name,'[가상] '+name,'demo:'+name)).fetchone()
        if not match:
            continue
        person,_ = employee(db,match[0])
        counts['saved'] += 1
        counts['logs'] += store(db,person,logs(name,details),'가상 업무 · 2026년 하반기')['added']
        counts['days'] += db.executemany('INSERT OR IGNORE INTO activity VALUES(?,?,?,?,?,?)',
            [(person.id,*day) for day in activity(n)]).rowcount
        counts['goals'] += db.executemany('INSERT OR IGNORE INTO ai_goals VALUES(?,?,?,?,?,?)',
            [(person.id,'2026-12-15',*metric) for metric in CASES[name][:2]]).rowcount
    if counts['logs'] or counts['days'] or counts['goals']:
        audit(db,actor,'가상 업무 및 AI 평가 자료 추가',str(counts))
    return counts
