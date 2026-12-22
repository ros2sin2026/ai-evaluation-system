"""Local, extractive retrieval over employee-visible rubric sections only."""
from collections import Counter
from functools import lru_cache
import math
import re
import unicodedata

from evidence import result

SAMPLE = """# 목표 달성 · 성과
목표와 실제 결과를 같은 단위로 비교합니다. 수치가 없다면 개선 전후의 업무 사례나 산출물을 제시하세요. 팀 성과와 본인의 기여를 구분해 작성합니다.

# 협업 · 소통
다른 팀이나 동료와 의견을 조율한 상황, 본인이 한 행동, 팀에 미친 영향을 설명합니다. 동료의 이름 대신 역할을 적어 주세요.

# 문제 해결 · 개선점
문제의 원인과 선택한 해결책, 실행 결과를 설명합니다. 같은 문제가 반복되지 않도록 바꾼 절차나 검증 방법도 적어 주세요.

# 다음 목표 · 성장
다음 기간에 달성할 목표와 완료 기한, 성공 여부를 확인할 기준을 작성합니다. 필요한 교육이나 지원도 구체적으로 요청하세요.

# 점수 · 등급
각 항목을 1점(개선 필요), 2점(일부 충족), 3점(기대 충족), 4점(기대 초과), 5점(탁월)으로 평가합니다. 평가자는 직무 기대 수준과 업무 사례를 근거로 점수를 정합니다."""
TOPICS = ['목표 달성','성과','협업','문제 해결 개선점','다음 목표 성장']


def terms(text):
    words = re.findall('[가-힣a-z0-9]+',unicodedata.normalize('NFC',text).lower())
    for word in words:
        if word in {'평가','기준','알려줘','어떻게','무엇인가요','평가기준','있나요','주세요'}:
            continue
        for i in range(len(word)-1):
            yield word[i:i+2]


@lru_cache(maxsize=8)
def index(body):
    sections = []
    counts = Counter()
    for part in re.split(r'(?m)^#{1,3}[ \t]+',body.strip()):
        if not part.strip():
            continue
        title,_,text = part.strip().partition('\n')
        if not text.strip() or len(title)>100 or len(text)>1800:
            raise ValueError
        headings = set(terms(title))
        tokens = Counter(terms(text))
        tokens.update(headings)
        counts.update(tokens.keys())
        sections.append((title,text.strip(),headings,tokens))
    if not sections or len(sections)>60:
        raise ValueError
    return sections,counts


# 일상어를 규정에 쓰인 말로 잇는다. 원래 질문에 덧붙이기만 한다.
ALIASES = [(re.compile(a),b) for a,b in (
    (r'집에서\s*(일|근무|업무)|원격\s*근무|wfh','재택근무'),(r'(점심|저녁|밥|식사)\s*(값|비|지원)|밥값','식대 식비'),
    (r'법카','법인카드'),(r'봉급|월급|페이|임금','급여 월급'),(r'아프|아플|아파|몸이\s*(안|좋)|병원','병가'),(r'결혼|장례|부고|상을\s*당','경조사 특별휴가'),
    (r'보너스|인센','성과급 인센티브'),(r'챗\s*지피티|chatgpt|gpt|제미나이|클로드|ai\s*(도구|써|사용)','생성형 외부 서비스'),(r'비번|패스워드','비밀번호'),
    (r'출산|임신|육아','육아휴직 출산'),(r'괴롭|따돌|폭언|갑질|성추행|성희롱','괴롭힘 성희롱 신고'),(r'지각|늦잠','출퇴근 지각'),
    (r'월차|휴가|쉬고\s*싶','연차 휴가'),(r'그만두|사직|퇴직금','퇴사 퇴직'),(r'초과\s*근무|주말\s*근무','연장근무 휴일'),
    (r'컴퓨터|모니터|맥북','장비 노트북'),(r'강의|수강|책\s*(구매|사)|도서','교육비'),(r'숙박|기차|항공','출장비'))]
COMMON = ('지원','방법','사용','신청','절차','규정','회사','사내','문의','연락처','담당','언제','얼마','며칠','어디','어떻게','무엇','가능','있나','되나','하나','해도',
          '오늘','내일','우리','너무','자꾸','알려','찾아','보여','확인','해줘')


def lookup(policy,query):
    """내부 규정 검색. 흔한 말 하나만 겹치는 조항을 답으로 내놓지 않는다."""
    query = unicodedata.normalize('NFC',query).lower()
    words = [w for w in re.findall('[가-힣a-z0-9]+',query+' '+' '.join(b for a,b in ALIASES if a.search(query)))]
    grams = [g for w in words if not w.startswith(COMMON) and (g:=set(terms(w)))] or [g for w in words if (g:=set(terms(w)))]
    def accept(headings,tokens):
        near = lambda g,where: 2*len(g & where)>=len(g)
        return any(near(g,headings) for g in grams) or 2*sum(near(g,tokens.keys()) for g in grams)>len(grams)
    return search(policy,' '.join(words),accept)


def search(policy,query,accept=None):
    revision,name,body = policy
    sections,counts = index(body)
    words = set(terms(query))
    ranked = []
    for n,(title,text,headings,tokens) in enumerate(sections,1):
        hits = words.intersection(tokens)
        if not hits or (not hits.intersection(headings) and len(hits)<2 and len(words)>1):
            continue
        if accept and not accept(headings,tokens):
            continue
        score = sum(math.log(1+len(sections)/counts[w]) *
                    (tokens[w]/(tokens[w]+1) + 3*(w in headings)) for w in hits)
        ranked.append((score,dict(section=n,title=title,quote=text)))
    ranked.sort(key=lambda x:-x[0])
    # Avoid suggesting another policy solely because it shares a generic term.
    sources = [item for score,item in ranked[:2] if score >= ranked[0][0]*0.65]
    meta = dict(revision=revision,document=name)
    if not sources:
        return result('등록된 문서에서 관련 근거를 찾지 못했습니다. 핵심 단어로 다시 검색하거나 평가자에게 문의하세요.',
                      'no_evidence',**meta)
    top = sources[0]
    return result(f"‘{top['title']}’ 항목을 참고하세요. {top['quote']}",citations=sources,**meta)


def current(db):
    return db.execute('SELECT id,name,body FROM rubrics ORDER BY id DESC LIMIT 1').fetchone()


def evidence(policy,answers):
    return [search(policy,topic+' '+answer[:350])['citations'][:1]
            for topic,answer in zip(TOPICS,answers[3:])]
