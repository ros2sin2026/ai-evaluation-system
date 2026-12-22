"""담당 직원의 제출 답변에서 MVP 후보와 근거 문장을 찾는 로컬 검색(RAG의 검색 단계).

답변을 외부로 보내지 않고 문장도 지어내지 않는다. 결과는 원문 인용이며 선정은 평가자가 한다.
자기평가는 길이와 자기 홍보 성향에 따라 유리해질 수 있어 다음과 같이 보정한다.
- 직원이 스스로 고른 선택 항목('목표 초과 달성' 등)은 검색하지 않는다.
- BM25 길이 보정을 쓰고, 직원마다 가장 관련 있는 문장 2개만 합산한다.
"""
import math
import re
from collections import Counter

from review_rag import terms

FIELDS = {4:'성과',5:'협업',6:'개선점'}  # 목표와 계획은 이룬 일이 아니므로 근거로 쓰지 않는다.
GOAL_WEIGHT = .5  # 다만 성과 문장이 무엇에 관한 것인지 알 수 있게 목표를 문맥으로 반영한다.
K1, B = 1.2, .75
IGNORED = {'mvp','엠브이피','직원','사람','누구','누가','추천','추천해줘','찾아줘','찾아','뽑아줘','후보','잘한','가장','제일',
           '우수한','우수','올해','이번','있는','대한','보여줘','알려줘'}


def words(query, extra=frozenset()):
    found = []
    for word in re.findall('[가-힣a-z0-9]+',query.lower()):
        grams = set() if word in IGNORED or word in extra else set(terms(word))
        if grams:
            found.append(grams)
    return found


def written(answer):
    return re.sub(r'\A선택: [^\n]*\n?','',answer).strip()


def passages(answers):
    goal = written(answers[3])
    context = Counter({g:GOAL_WEIGHT*n for g,n in Counter(terms(goal)).items()})
    for i,label in FIELDS.items():
        for part in re.split(r'(?<=[.!?。])\s+|\n+',written(answers[i])):
            if part.strip():
                quote = part.strip()[:400]
                item,tokens = dict(field=label,quote=quote),Counter(terms(quote))
                if i==4 and goal:
                    item['goal'] = goal[:200]
                    tokens += context
                yield item,tokens


def rank(corpus, wanted):
    """corpus: (키, 근거, 두 글자 조각 수) 목록. BM25로 (점수, 키, 근거)를 돌려준다."""
    if not wanted or not corpus:
        return []
    average = sum(sum(t.values()) for *_,t in corpus)/len(corpus) or 1
    spread = Counter(g for *_,t in corpus for g in t)
    found = []
    for key,item,tokens in corpus:
        # 단어를 이루는 두 글자 조각의 절반 이상이 있어야 그 단어가 나온 것으로 본다(조사 차이 허용).
        hits = {g for grams in wanted if 2*len(grams & tokens.keys())>=len(grams) for g in grams & tokens.keys()}
        if hits:
            norm = K1*(1-B+B*sum(tokens.values())/average)
            found.append((sum(math.log(1+(len(corpus)-spread[g]+.5)/(spread[g]+.5))*tokens[g]*(K1+1)/(tokens[g]+norm) for g in hits),key,item))
    return found


def search(people, query, fallback, limit=5):
    """people: (키, 답변 8개) 목록. (키, 근거 목록)을 관련도 순으로 돌려준다."""
    corpus = [(key,item,tokens) for key,answers in people for item,tokens in passages(answers)]
    ranked = {}
    for score,key,item in rank(corpus,words(query) or words(fallback)):
        ranked.setdefault(key,[]).append((score,item))
    best = [(key,sorted(items,key=lambda x:-x[0])[:2]) for key,items in ranked.items()]
    best.sort(key=lambda x:-sum(s for s,_ in x[1]))
    return [(key,[item for _,item in items]) for key,items in best[:limit]]
