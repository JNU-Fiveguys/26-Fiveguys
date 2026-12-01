"""키워드 검색(BM25) — 표준 라이브러리만. 임베딩 검색은 아직 붙이지 않았다(정의서 D3 의 하이브리드 중 키워드 쪽, 1차).

형태소 분석기 없이 한글을 다루려고 낱말 + 글자 2개 묶음(bigram)을 함께 센다 — '재발급해?' 와 '재발급은' 이 '재발', '발급'으로 만난다.
설정 캠퍼스와 공통 자료에서 질문이 가리키는 시설·용도에 맞는 문단을 추린다(CA2-R12·R15).
등록된 질문과의 일치 여부를 우선하고 남은 후보는 BM25, 시설 분류, 비용·이용 채널 표현으로 정렬한다.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Optional

from . import config as C
from . import kb

# eduroam에, eduroam을 모두 eduroam으로 찾는다. 9C와 3열람실 같은 호수는 보존한다.
_WORD = re.compile(r"[0-9]*[a-z][a-z0-9]*|[가-힣0-9]+")
# 질문 형식만 나타내는 말이 겹쳐 서로 다른 시설의 카드가 뜨는 것을 막는다.
_QUESTION_WORDS = frozenset(
    "어디 어디야 어디서 어디에 어디에서 어디로 뭐 뭐야 무슨 어떻게 좀 봐 줘 알려줘 알려주세요 "
    "있어 있나요 있나 돼 하나 해 학교 학교에서 교내 캠퍼스에서 거기 거기는 거기서 그럼 찾고 "
    "언제 언제야 어때 오늘 내일 좀 알려줄래 알려줄래요 알려주라 궁금해 이용하려는데 어떤 어떻게하면".split()
)
K1, B = 1.5, 0.75

# 명시한 시설을 먼저 좁힌다. 같은 건물에 매점·열람실이 있으면 둘 다 후보에 남겨 용도로 구별한다.
_SUBJECT_WORDS = {
    "도서관": "도서관 중앙도서관 백도 홍도 정보마루 열람실 대출 반납",
    "보건": "보건소 보건실 보건진료소 가정의학과 정신건강의학과",
    "학생증": "학생증 체크카드 국제학생증", "생활관": "기숙사 생활관 예향관 반디라운지",
    "정보화": "eduroam 에듀롬 와이파이 wifi 무선망 무선인터넷",
    "학생식당": "학식 학생식당 식단표 식권 햇들마루", "생협 매장": "간식 과자 매점 서점 교재 문구 기념품 쿱스켓 편의점",
    "교통": "셔틀 정류장 정류소 나들목 우편번호", "체육시설": "풋살 테니스 헬스장 스포츠센터",
    "학생생활상담": "개인상담 심리상담 학생상담 학생생활상담 심리검사",
    "장애학생 지원": "장애학생 장애지원 휠체어 높낮이 확대기",
}
_SUBJECTS = {category: tuple(words.split()) for category, words in _SUBJECT_WORDS.items()}
# 검색된 문단에도 질문의 구체적인 대상이 있어야 한다. 새 자료를 등록하면 같은 규칙으로 검색된다.
_FACETS = [re.compile(words, re.I) for words in (
    r"분실물|유실물|습득물", r"우산", r"여권", r"국제선", r"날씨|기온|강수|체감온도",
    r"등록금", r"주차", r"배달|야식", r"atm|현금인출", r"기숙사비|생활관비|관리비|한달요금",
    r"퍼스널트레이닝|트레이너|(?<![a-z])pt(?![a-z])", r"간식|과자|매점|편의점|쿱스켓", r"세탁|빨래", r"택배|우편물",
)]
_HOUSING_ADMISSION = re.compile(r"(기숙사|생활관).*(신청|모집|입주)|(신청|모집|입주).*(기숙사|생활관)")
_ACADEMIC = re.compile(r"과제|시험일정|시험시간표|졸업.{0,6}학점|내성적|수강신청|성적표|내시간표|시험언제|강의자료|강의노트|강의록|pdf")
_PERSONAL_STATUS = re.compile(r"(접수|처리|승인|입금|취소)(됐|되었|상태|여부)|내(신청|민원|접수)내역")
# 조사가 붙은 목적어나 구체적인 물건·규정이 자료 어디에도 등장하지 않으면 시설 이름만으로 답하지 않는다.
_OBJECT = re.compile(r"(?:^|\s)([가-힣]{2,})(?:을|를)(?=\s|[?.!,]|$)")
_QUALIFIED_NOUN = re.compile(r"([가-힣]{2,})\s+(?:주기|규정|[가-힣]+권도|비밀번호|성분표|동반|기록)")
_GENERIC_OBJECTS = frozenset("이용 신청 발급 학교 전남대 전남대학교 캠퍼스 서비스 방법 절차 정보 안내 문의 위치 시간 시간대 곳 이름 번호 사용 수 있는 일 것 도움 설명 내용 알고 학생 방문 얼마 자격 결제 카드 돈 준비 필요 어떻게".split())
_CAMPUS_NAMES = {"gwangju": ("광주", "용봉"), "yeosu": ("여수",), "hwasun": ("화순",)}


def compact(text: str) -> str:
    return "".join(_WORD.findall(text.lower()))


def subjects(question: str) -> set[str]:
    text = compact(question)
    return {category for category, words in _SUBJECTS.items() if any(word in text for word in words)}


def subject_terms(question: str) -> list[str]:
    text = compact(question)
    return [word for words in _SUBJECTS.values() for word in words if word in text]


def coverage_question(question: str) -> bool:
    text = compact(question)
    return any(pattern.search(text) for pattern in _FACETS)


def academic_question(question: str) -> bool:
    text = compact(question)
    if re.search(r"(강의자료|강의노트|강의록|pdf).*(요약|설명|정리|읽어|찾아)", text):
        return True
    return bool(_ACADEMIC.search(text)) and not any(w in text for w in ("출력", "복사", "프린트", "인쇄", "열람실"))


def _specific_topic(text: str, subject: set[str]) -> str:
    if re.search(r"백도|별관", text) and re.search(r"자리|좌석", text) and re.search(r"남|빈자리|잔여|지금|현재", text):
        return "seat-availability"
    if "도서관" in subject and not re.search(r"매점|간식|과자|복사|반납|대출|연장|예약|밤샘|밤새|새벽|노트북|24시간|백야", text):
        if re.search(r"시간|몇시|언제|개방|개관|닫|열어|여는|주말|토요일", text):
            for name, pattern in (("main-hours", "홍도|본관"), ("annex-hours", "백도|별관"), ("infomaru-hours", "정보마루")):
                if re.search(pattern, text):
                    return name
            return "library-hours"
    if "정보화" in subject and re.search(r"접속|연결|설정", text):
        if not re.search(r"매번|때마다|다시|다음날|재인증|문의|전화|아이디|계정|이름|목록|다른|타대|해외|안되|안돼|고장|비번|비밀번호|네트워크", text):
            return "wifi-setup"
    return ""


def tokens(text: str, *, skip_question_words: bool = False) -> list[str]:
    out: list[str] = []
    for w in _WORD.findall(text.lower()):
        if skip_question_words and (w in _QUESTION_WORDS or re.fullmatch(r"[가-힣]", w)):
            continue
        out.append(w)
        if re.search(r"[가-힣]", w) and len(w) > 2:
            out.extend(w[i:i + 2] for i in range(len(w) - 1))
    return out


@lru_cache(maxsize=1024)
def _document(text: str) -> Counter:
    return Counter(tokens(text))


def _unsupported_object(query: str, corpus: list[dict]) -> bool:
    def known(term: str) -> bool:
        return any(term in c["match"] for c in corpus)

    objects = set(_OBJECT.findall(query)) - _GENERIC_OBJECTS - _QUESTION_WORDS
    qualifiers = set(_QUALIFIED_NOUN.findall(query)) - _GENERIC_OBJECTS - _QUESTION_WORDS
    return any(not known(term) for term in qualifiers) or bool(objects and not any(map(known, objects)))


def search(query: str, campus: Optional[str] = None, category: Optional[str] = None, k: Optional[int] = None,
           chunks: Optional[list[dict]] = None) -> list[dict]:
    """→ 점수 높은 순 [{…조각, score, stale}]. 문턱을 못 넘으면 빈 목록."""
    campus = campus or C.DEFAULT_CAMPUS
    subject = subjects(query)
    plain = compact(query)
    topic = _specific_topic(plain, subject)
    facets = [pattern for pattern in _FACETS if pattern.search(plain)]
    corpus = [c for c in (kb.chunks() if chunks is None else chunks) if c["campus"] in (campus, "common")]
    if "셔틀" not in plain and any(name in plain for code, names in _CAMPUS_NAMES.items() if code != campus for name in names):
        corpus = [c for c in corpus if c["campus"] == "common"]
    if _PERSONAL_STATUS.search(plain) or _unsupported_object(query, corpus):
        return []
    use_topic = topic and any(c.get("topic") == topic for c in corpus)
    pool = []
    for c in corpus:
        if category and c["category"] != category:
            continue
        exact = any(plain == compact(alias) for alias in c.get("questions", ()))
        if use_topic and c.get("topic") != topic and not exact:
            continue
        if subject and c["category"] not in subject and not subject.intersection(subjects(c["match"])):
            continue
        evidence = compact(c["match"])
        if any(not f.search(evidence) for f in facets):
            continue
        if _HOUSING_ADMISSION.search(plain) and not re.search(r"장애|우선|세탁|택배|수리|고장|출력", plain):
            if c["category"] == "장애학생 지원" or not re.search(r"입주자?모집|입주신청|입사신청|모집기간|입주접수|입주일정", evidence):
                continue
        pool.append((c, exact))
    topic_words = set(tokens(query, skip_question_words=True))
    if not pool or not topic_words or academic_question(query):
        return []
    # 후보를 고른 뒤에는 '어디서' 같은 단서도 위치·비용 등의 질문을 구별하는 데 쓴다.
    q = set(tokens(query))
    mobile = re.search(r"모바일|휴대폰|스마트폰|앱", plain) and not re.search(r"없이|오프라인|안사|현장", plain)
    asks_cost = re.search(r"돈내|수수료|비용|가격|요금", plain)
    min_overlap = C.SEARCH_MIN_MATCH * (0.65 if subject else 1)
    docs = [_document(c["match"]) for c in corpus]
    avg = sum(sum(d.values()) for d in docs) / len(docs)
    df = Counter(t for d in docs for t in d if t in q)
    scored = []
    for c, exact in pool:
        d = _document(c["match"])
        if not exact and not use_topic and len(topic_words.intersection(d)) / len(topic_words) < min_overlap:
            continue
        n = sum(d.values())
        score = sum(math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5)) * d[t] * (K1 + 1)
                    / (d[t] + K1 * (1 - B + B * n / avg)) for t in q if t in d)
        if subject and c["category"] in subject:
            score *= 1.25
        if c["kind"] == "faq":
            score *= 1.08
        if asks_cost and re.search(r"수수료|비용|가격|요금|무료|유료", c["text"]):
            score *= 1.35
        if mobile and re.search(r"앱|전남대스토어", c["text"]):
            score *= 1.5
        scored.append((exact, score, c))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [{**{key: value for key, value in c.items() if key not in ("match", "questions", "topic")},
             "score": round(score, 3), "stale": kb.is_stale(c["verifiedAt"])}
            for _, score, c in scored[:k or C.SEARCH_TOP_K]]
