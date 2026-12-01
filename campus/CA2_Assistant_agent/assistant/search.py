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
from itertools import zip_longest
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
    "교통": "셔틀 정류장 정류소 나들목 우편번호 용봉ic 서광주ic", "체육시설": "풋살 테니스 운동장 헬스장 스포츠센터",
    "학생생활상담": "개인상담 심리상담 학생상담 학생생활상담 심리검사",
    "장애학생 지원": "장애학생 장애지원 휠체어 높낮이 높이조절책상 확대기 피코 센스뷰",
}
_SUBJECTS = {category: tuple(words.split()) for category, words in _SUBJECT_WORDS.items()}
_SHOP = re.compile(r"간식|과자|매점|편의점|쿱스켓")
_SHOP_SITES = {
    "백도": re.compile(r"백도|도서관별관|별관"), "공대": re.compile(r"공대|공과대학"),
    "제1학생마루": re.compile(r"(?:제?1|첫번째)학생(?:마루|회관)"),
    "제2학생마루": re.compile(r"(?:제?2|두번째)학생(?:마루|회관)"),
}
_STAFF = re.compile(r"직원|점원|유인|무인|알바생")
_HOURS_EVIDENCE = re.compile(r"\d{1,2}:\d{2}|\d+\s*시|평일|주말|휴일|휴무|휴점|유인|무인")
_REAUTH = re.compile(r"(?:비번|비밀번호|암호|패스워드).{0,10}(?:바꾸|바꾼|바꿨|바꿔|바뀌|바뀐|변경|재설정)|재인증|다시(?:로그인|인증)|매번(?:입력|인증|로그인)")
_GROUP_RATE = re.compile(r"타대생|외부인|교외인|(?:다른|옆)(?:대학|학교)|우리학교.{0,8}(?:끼리|만)|교내(?:가격|요금)|일반요금")
_VENUE = r"(?:풋살장|테니스장|테니스코트|운동장|경기장|구장)"
_BORROW = r"(?:빌릴|빌려|빌리(?!러)|빌린|대여)"
_BOOK_VENUE = re.compile(_VENUE + r"(?:을|를|도|은|는)?\s*(?:(?:같이|함께|통째로)\s*)?" + _BORROW)
_CHOICE = re.compile(r"아니면|혹은|또는|둘\s*중|중(?:에서)?\s*(?:어디|어느)|어느\s*쪽")
_DESTINATION = re.compile(r"(?:으로|로|에|에서)\s*(?:가(?:야|면|는|요|죠|지|\b)|갈까|찾아가|받[아으]|빌[리려])")
# 검색된 문단에도 질문의 구체적인 대상이 있어야 한다. 새 자료를 등록하면 같은 규칙으로 검색된다.
_FACETS = [re.compile(words, re.I) for words in (
    r"분실물|유실물|습득물", r"우산", r"여권", r"국제선", r"날씨|기온|강수|체감온도",
    r"등록금", r"주차", r"배달|야식", r"atm|현금인출", r"기숙사비|생활관비|관리비|한달요금",
    r"퍼스널트레이닝|트레이너|(?<![a-z])pt(?![a-z])", _SHOP.pattern, r"세탁|빨래", r"택배|우편물",
    r"복사|프린트|프린터|인쇄|출력",
)]
_HOUSING_ADMISSION = re.compile(r"(기숙사|생활관).*(신청|모집|입주)|(신청|모집|입주).*(기숙사|생활관)")
_ACADEMIC = re.compile(r"과제|시험일정|시험시간표|졸업.{0,6}학점|내성적|수강신청|성적표|내시간표|시험언제|수업일정|수업시간표|내수업|강의자료|강의노트|강의록|pdf")
_PERSONAL_STATUS = re.compile(r"(접수|처리|승인|입금|취소)(됐|되었|상태|여부)|내(신청|민원|접수)내역")
# 조사가 붙은 목적어나 구체적인 물건·규정이 자료 어디에도 등장하지 않으면 시설 이름만으로 답하지 않는다.
_OBJECT = re.compile(r"(?:^|\s)([가-힣]{2,})(?:을|를)(?=\s|[?.!,]|$)")
_QUALIFIED_NOUN = re.compile(r"([가-힣]{2,})\s+(?:주기|규정|[가-힣]+권도|비밀번호|성분표|동반|기록)")
_REQUEST_TARGET = re.compile(r"(?:^|\s)([가-힣a-z0-9]{2,})\s+(?=빌릴|빌려|대여|보관|충전|동반|반입|환불|대관료|수강료|가격|판매)", re.I)
_ROOM_TARGET = re.compile(r"(?:^|\s)([가-힣]{1,}실)(?:은|는|이|도|의)?\s+(?=어디|몇\s*층|있|위치|이용|개방)")
_GENERIC_OBJECTS = frozenset("이용 신청 발급 학교 전남대 전남대학교 캠퍼스 서비스 방법 절차 정보 안내 문의 위치 시간 시간대 곳 이름 번호 사용 수 있는 일 것 도움 설명 내용 알고 학생 방문 얼마 자격 결제 카드 돈 준비 필요 어떻게 가격 요금".split())
_NON_ITEMS = _GENERIC_OBJECTS | _QUESTION_WORDS | {"직접", "미리", "따로", "다시", "일반", "같이", "함께", "통째로"}
# 장소와 물건이 맞아도, 비치·사용 안내만으로 대여·충전·환불이나 가격을 안내할 수 없다.
_SERVICE_EVIDENCE = [(re.compile(asked), re.compile(answer)) for asked, answer in (
    (r"충전", r"충전"),
    (r"환불", r"환불|취소"),
    (r"가격|대관료|수강료|수수료|비용|얼마(?:야|예요|인가|일까|내|$)", r"가격|요금|비용|수수료|발급비|무료|유료|[0-9]원"),
    (r"(?:[0-9]|백|천|만)원|단가", r"(?:[0-9]|백|천|만)원|무료|면제|무상"),
)]
_CAMPUS_NAMES = {"gwangju": ("광주", "용봉"), "yeosu": ("여수",), "hwasun": ("화순",)}
_CONJUNCTION = re.compile(r"(?<=[가-힣0-9])(?:이랑|랑|하고|와|과)(?=\s)|[,，]|[?？](?=\s*\S)|\s+(?:그리고|및)\s+")
_SERVICES = ("택배", "세탁", "복사", "출력", "분실물", "주차", "식권", "매점", "회의실")
# 대화에서 다시 쓸 수 있는 것은 공개 장소·용도·요일뿐이다.
_ASPECTS = {
    "운영시간": r"운영시간|이용시간|개관|몇시|문[을이]?(?:열|닫)|열어|닫아",
    "전화번호": r"전화|연락처|대표번호", "위치": r"위치|어디|몇층|어느층",
    "비용": r"비용|요금|수수료|얼마|가격", "계정 형식": r"아이디|사용자이름|계정형식",
    "좌석": r"빈자리|잔여좌석", "예약": r"예약|예매",
}
_PERIODS = ("평일", "토요일", "일요일", "주말", "방학", "학기중", "공휴일", "점심시간")


def compact(text: str) -> str:
    return "".join(_WORD.findall(text.lower()))


def subjects(question: str) -> set[str]:
    text = compact(question)
    return {category for category, words in _SUBJECTS.items() if any(word in text for word in words)}


def subject_terms(question: str) -> list[str]:
    text = compact(question)
    return [word for words in _SUBJECTS.values() for word in words if word in text]


def referents(question: str) -> list[str]:
    """이어 묻는 질문에는 사용자가 지목했던 매장 지점까지 보존한다."""
    terms = subject_terms(question)
    plain = compact(question)
    if _SHOP.search(plain):
        terms.extend(site for site, pattern in _SHOP_SITES.items() if pattern.search(plain) and site not in terms)
    return terms


def inherited_referents(names: list[str], question: str) -> list[str]:
    plain = compact(question)
    sites = [site for site, pattern in _SHOP_SITES.items() if pattern.search(plain)]
    shop = [word for word in names if _SHOP.fullmatch(word)]
    if shop and sites and not _SHOP.search(plain):
        # '그럼 공대는?' changes the branch of the same store. An explicit new service starts its own question.
        other = {word for word in subject_terms(question) if not any(p.search(word) for p in _SHOP_SITES.values())}
        if not other:
            return shop
    if shop and _SHOP.search(plain) and not sites:
        return [site for site in names if site in _SHOP_SITES]
    return [] if subject_terms(question) else names


def continuation_subjects(question: str) -> set[str]:
    text = compact(question)
    return {name for name, cue in (("생협 매장", _STAFF), ("정보화", _REAUTH), ("체육시설", _GROUP_RATE))
            if cue.search(text)}


def campus_terms(question: str) -> list[str]:
    text = compact(question)
    return [names[0] for names in _CAMPUS_NAMES.values() if any(n in text for n in names)]


def aspects(question: str) -> list[str]:
    text = compact(question)
    found = [label for label, pattern in _ASPECTS.items() if re.search(pattern, text)]
    if _REAUTH.search(text):
        found.append("재인증")
    if _GROUP_RATE.search(text):
        found.append("이용자 요금")
    if _STAFF.search(text):
        found.append("무인" if "무인" in text else "유인")
    return found


def periods(question: str) -> list[str]:
    text = compact(question).replace("토욜", "토요일").replace("일욜", "일요일").replace("주중", "평일")
    return [period for period in _PERIODS if period in text]


def _requested_items(query: str) -> list[tuple[str, ...]]:
    items = []
    for word in [*_REQUEST_TARGET.findall(query.lower()), *_ROOM_TARGET.findall(query)]:
        stem = word[:-1] if len(word) > 2 and word[-1] in "을를은는이가도" else word
        if stem not in _NON_ITEMS:
            items.append((word, stem))
    return items


def question_parts(query: str) -> list[str]:
    """각 쪽에 공개 시설이나 서비스가 있는 병렬 질문만 나눈다."""
    parts = [s.strip() for s in _CONJUNCTION.split(query) if s.strip()]
    if len(parts) == 2 and (_CHOICE.search(query) or all(_DESTINATION.search(s) for s in parts)):
        return [query]
    if not 2 <= len(parts) <= 3 or not all(subjects(s) or _requested_items(s) or any(v in s for v in _SERVICES) for s in parts):
        return [query]
    named = [subject_terms(s) for s in parts]
    # 두 지명 사이의 셔틀처럼 하나의 대상을 설명하는 문장을 보존한다.
    if not all(named) and not any(_requested_items(p) for p in parts) and len(set(v for s in parts for v in _SERVICES if v in s)) < 2:
        return [query]
    shared_names = next((v for v in named if v), []) if sum(bool(v) for v in named) == 1 else []
    shared_campus = campus_terms(query)
    result = []
    for part, names in zip(parts, named):
        extra = []
        if len(shared_campus) == 1 and not campus_terms(part):
            extra.extend(shared_campus)
        if not names:
            extra.extend(shared_names)
        if not aspects(part) and not periods(part):
            extra.extend([*periods(parts[-1]), *aspects(parts[-1])])
        result.append(" ".join([part, *extra]))
    return result


def coverage_question(question: str) -> bool:
    text = compact(question)
    return any(pattern.search(text) for pattern in _FACETS)


def academic_question(question: str) -> bool:
    text = compact(question)
    if re.search(r"(강의자료|강의노트|강의록|pdf).*(요약|설명|정리|읽어|찾아)", text):
        return True
    if "pdf" in text and "신청서" in text and subjects(question) and not _ACADEMIC.search(text.replace("pdf", "")):
        return False
    return bool(_ACADEMIC.search(text)) and not any(w in text for w in ("출력", "복사", "프린트", "인쇄", "열람실"))


def _specific_topic(text: str, subject: set[str]) -> str:
    if "학생증" in subject and "재발급" in text and not re.search(r"국제|체크카드", text):
        if re.search(r"망가|훼손|파손|손상", text):
            return "card-reissue-office"
        if re.search(r"돈내|수수료|얼마|비용|무료|유료", text) and not re.search(r"어디|창구", text):
            return "card-reissue-fee"
    if re.search(r"백도|별관", text) and re.search(r"노트북|계산기", text) and not re.search(r"몇층|어느층", text):
        return "annex-laptop-use"
    if "정보화" in subject and re.search(r"계정형식|아이디|사용자이름", text):
        if not re.search(r"재인증|매번|때마다|변경|다른|해외|타대", text):
            return "wifi-account"
    if "학생식당" in subject and re.search(r"식권|결제", text):
        if re.search(r"현장|오프라인|앱없이|안사고|안깔고|가서계산", text):
            return "meal-counter"
        if re.search(r"qr|스캔|스캐너|식권함", text):
            return "meal-redemption"
        if re.search(r"모바일|휴대폰|앱", text) and re.search(r"결제|구매|구입|주문|미리사", text):
            return "meal-mobile"
    if "보건" in subject and "전화번호" in aspects(text) and not re.search(r"전문의|진료과|가정의학|정신건강|예약", text):
        return "clinic-phone"
    if re.search(r"백도|별관", text) and re.search(r"자리|좌석", text) and re.search(r"남|빈자리|잔여|지금|현재", text):
        return "seat-availability"
    if "도서관" in subject and not _SHOP.search(text) and not re.search(r"복사|반납|대출|연장|예약|밤샘|밤새|새벽|노트북|24시간|백야", text):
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


def _rank(query: str, campus: str, category: Optional[str], k: int, chunks: list[dict]) -> list[dict]:
    subject = subjects(query)
    if "정보화" in subject:
        query = re.sub(r"비번(?!호)|암호|패스워드", "비밀번호", query)
    plain = compact(query)
    topic = _specific_topic(plain, subject)
    facets = [pattern for pattern in _FACETS if pattern.search(plain)]
    services = [evidence for asked, evidence in _SERVICE_EVIDENCE if asked.search(plain)]
    if re.search(_BORROW, plain):
        services.append(re.compile(r"대관|예약" if _BOOK_VENUE.search(query.replace("테니스 코트", "테니스코트"))
                                   else r"빌릴|빌려|빌리|대여|대출(?!반납실)"))
    shop_sites = []
    shop_hours = False
    if _SHOP.search(plain):
        shop_sites = [pattern for pattern in _SHOP_SITES.values() if pattern.search(plain)]
        shop_hours = bool(periods(query) or "운영시간" in aspects(query) or re.search(r"밤|새벽|24시|영업시간", plain))
        if _STAFF.search(plain):
            services.append(_STAFF)
        if re.search(r"재고|몇개남", plain) or (not _STAFF.search(plain) and re.search(r"남아있|남았", plain)):
            services.append(re.compile(r"재고|잔여수량"))
    if re.search(r"프린터|프린트|복사|인쇄|출력", plain) and re.search(r"스캔|스캐너", plain):
        services.append(re.compile(r"스캔|스캐너"))
    requested_items = _requested_items(query)
    corpus = [c for c in chunks if c["campus"] in (campus, "common")]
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
        if shop_hours and not _HOURS_EVIDENCE.search(c["text"]):
            continue
        if any(not site.search(compact(c["text"])) for site in shop_sites):
            continue
        if any(not f.search(evidence) for f in facets):
            continue
        if any(not service.search(compact(c["text"])) for service in services):
            continue
        if any(not any(form in evidence for form in forms) for forms in requested_items):
            continue
        if _HOUSING_ADMISSION.search(plain) and not re.search(r"장애|우선|세탁|택배|수리|고장|출력", plain):
            if c["category"] == "장애학생 지원" or not re.search(r"입주자?모집|입주신청|입사신청|모집기간|입주접수|입주일정", evidence):
                continue
        pool.append((c, exact))
    # The booking guide calls this distinction '이용자 요금' even when a student asks about friends or a price.
    ranking_query = f"{query} 이용자 요금" if "체육시설" in subject and _GROUP_RATE.search(plain) else query
    topic_words = set(tokens(ranking_query, skip_question_words=True))
    if not pool or not topic_words or academic_question(query):
        return []
    # 후보를 고른 뒤에는 '어디서' 같은 단서도 위치·비용 등의 질문을 구별하는 데 쓴다.
    q = set(tokens(ranking_query))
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
            for _, score, c in scored[:k]]


def search_groups(query: str, campus: Optional[str] = None, category: Optional[str] = None, k: Optional[int] = None,
                  chunks: Optional[list[dict]] = None) -> list[tuple[str, list[dict]]]:
    corpus = kb.chunks() if chunks is None else chunks
    limit = C.SEARCH_TOP_K if k is None else max(0, k)
    return [(part, _rank(part, campus or C.DEFAULT_CAMPUS, category, limit, corpus)) for part in question_parts(query)]


def search(query: str, campus: Optional[str] = None, category: Optional[str] = None, k: Optional[int] = None,
           chunks: Optional[list[dict]] = None) -> list[dict]:
    groups = search_groups(query, campus, category, k, chunks)
    if len(groups) == 1:
        return groups[0][1]
    unique = {}
    for rank in zip_longest(*(hits for _, hits in groups)):
        for hit in rank:
            if hit:
                unique.setdefault(hit["id"], hit)
    return list(unique.values())[:C.SEARCH_TOP_K if k is None else max(0, k)]
