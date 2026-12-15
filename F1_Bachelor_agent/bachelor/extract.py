"""추출 — 원천의 글·표 행을 일정 후보(Candidate)로 바꾼다. 규칙 기반이 기본이고 LLM 은 선택이다 (F1-R10~R15).

학사일정 표 (from_table)
    행 하나 = 일정 하나. 신뢰도 0.95. 두 가지를 더 만든다.
      - '9. 24.(목) 추석연휴 보강' → 9/24 를 휴업일(holiday)로 (F3 이 수업 회차를 뺄 때 쓴다, F1-R01a)
      - '제2학기 수강신청(학년별): 8.7.(4학년), 8.10.(3학년) …' → 학년별 하루짜리 일정으로 쪼갠다 (F1-R11)
공지 (from_post)
    본문·첨부·(이미지뿐이면) OCR 글자를 줄 단위로 보고 날짜·기간이 있는 줄에서 '이름: 날짜' 를 읽는다.
    한 글에서 여러 일정이 나온다 (F1-R11). 근거는 그 줄 원문이다 (F1-R12).

    줄 다듬기 (2026-11-25 — 학사안내 첨부 PDF·전 학과 게시판 실측)
      - 글자마다 띄어 쓴 줄('특 별 학 기  신 청')을 붙인다
      - 줄 가운데서 끊긴 기간을 잇는다 ('… 10:00' / '~ 11.6.(금) 18:00' · '‘26.11.19.(목)' / '10:00~18:00')
      - 날짜로 시작하는 줄 위의 짧은 이름표 줄('2차 폐강과목' / '수강정정')을 그 줄 앞에 붙인다
    이름 정하기
      - 줄의 이름표가 구체적이면 그것 ('분할납부 4회차 등록기간' → '분할납부 4회차 등록')
      - '기간'·'일시'·'신청기간' 처럼 이름이 아닌 이름표면 바로 위 소제목('❍ 수강료 납부'), 없으면 공지 제목
      - '제출'·'합격자 발표' 처럼 혼자서는 뜻이 안 통하는 이름표면 '공지 제목 · 이름표'
      - 계절학기·특별학기 공지의 일정은 앞에 '동계 계절학기' 를 붙인다 (정규 학기 수강신청과 헷갈리지 않게)
      - 표 행은 머리글 행을 기억해 날짜 칸마다 일정을 만든다 ('대학명 | 추천기한 | 선발결과 | 수업기간')
    신뢰도(F1-R13) — 틀릴 수 있는 곳마다 점수: 연도(적혔나·요일이 달력과 맞나) · 이름(이름표 줄인가 문장인가) · 형식(기간·시각·마감)
      → 0.8 이상이면 자동 등록. '~11.28.까지' 처럼 끝만 있는 날짜는 deadline 표시(시작 없이 마감만 보인다).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterator, Optional

from . import config as C
from .classify import action_for, classify_audience, classify_type, semester_of
from .models import Audience, Candidate
from .textutil import WS, Span, _YEAR_MARK, clean_post_title, find_spans, nfkc, normalize_title, parse_iso_date, tidy

# ── 학사일정 표 ─────────────────────────────────────────────

_MAKEUP = re.compile(r"^\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?\s*\(\s*[월화수목금토일]\s*\)\s*(.+?)\s*보강\s*$")
_GRADE_LABEL = re.compile(r"\(\s*([^()]*학년[^()]*)\)")


def _grade_children(head: str, text: str, ctx: date, base: Candidate) -> list[Candidate]:
    """'8.7.(4학년), 8.10.(3학년), 8.13~14(전학년 공통)' → 학년별 일정. 날짜마다 괄호 속 학년을 이름에 붙인다."""
    out = []
    for sp in find_spans(text, ctx):
        g = _GRADE_LABEL.search(text[sp.pos:sp.pos_end + 14])
        if not g:
            continue
        label = tidy(g.group(1))
        title = f"{head} ({label})"
        aud = classify_audience(title)
        out.append(Candidate(
            title=title, start=sp.start, end=sp.end, start_time=sp.start_time, end_time=sp.end_time,
            type=base.type, audience=aud, evidence=base.evidence, confidence=round(base.confidence - 0.02, 2),
            semester=base.semester, url=base.url, action_url=base.action_url, action_label=base.action_label,
            flags=["split"],
        ))
    return out


def from_table(rows: list[dict], cfg: dict, today: Optional[date] = None) -> list[Candidate]:
    today = today or date.today()
    since = today - timedelta(days=int(C.TABLE_KEEP_MONTHS * 30.5))
    out: list[Candidate] = []
    seen: set[tuple] = set()
    for r in rows:
        s, e = parse_iso_date(r["start"]), parse_iso_date(r["end"])
        if not s:
            continue
        e = e if e and e >= s else s
        if e < since:
            continue
        title = tidy(r["title"])
        key = (title, s, e)
        if key in seen:                  # 같은 행이 두 번 실린 경우('2026학년도 입학식' ×2)
            continue
        seen.add(key)
        type_ = classify_type(title)
        aud = classify_audience(title)
        act_url, act_label = action_for(type_, aud)
        quote = f"{r['start']}{' ~ ' + r['end'] if r['end'] != r['start'] else ''}  {r['title']}"
        base = Candidate(
            title=title, start=s, end=e if e > s else None, type=type_, audience=aud,
            evidence=[{"field": "start", "quote": quote}], confidence=0.95, semester=semester_of(title, s),
            url=cfg.get("url", ""), action_url=act_url, action_label=act_label,
        )
        out.append(base)

        mk = _MAKEUP.match(title)
        if mk:                           # 보강일 행 → 원래 쉬었던 날을 휴업일로
            y = s.year
            try:
                hd = date(y, int(mk.group(1)), int(mk.group(2)))
                if hd > s:
                    hd = date(y - 1, hd.month, hd.day)
            except ValueError:
                hd = None
            if hd:
                name = tidy(mk.group(3))
                out.append(Candidate(
                    title=f"{name} (휴업)", start=hd, type="holiday", audience=Audience(),
                    evidence=[{"field": "start", "quote": quote}], confidence=0.9,
                    semester=semester_of(title, hd), url=base.url, flags=["derived"],
                ))

        if "학년별" in title and ":" in title:
            head, tail = title.split(":", 1)
            head = tidy(re.sub(r"\(\s*학년별\s*\)", "", head))
            base.title = f"{head} (학년별)"          # 긴 원문 제목은 근거(evidence)에 남아 있다
            out.extend(_grade_children(head, tail, s, base))
    return _join_holidays(out)


def _join_holidays(cands: list[Candidate]) -> list[Candidate]:
    """보강 행에서 만든 휴업일이 이어지는 날짜면 하나의 기간으로 ('추석연휴' 9/24 + 9/25 → 9/24~9/25)."""
    derived = sorted((c for c in cands if "derived" in c.flags), key=lambda c: (c.title, c.start))
    keep = [c for c in cands if "derived" not in c.flags]
    for c in derived:
        prev = keep[-1] if keep and "derived" in keep[-1].flags else None
        if prev and prev.title == c.title and (prev.end or prev.start) + timedelta(days=1) == c.start:
            prev.end = c.start
            prev.evidence = prev.evidence + c.evidence
            continue
        keep.append(c)
    return keep


# ── 공지: 이름표 ────────────────────────────────────────────

_BULLETS = r"◾◇◆■□▶▷➣►•※○●◦▪✔✓☞❍❏❑◎◈⦁"
_HEAD_BULLETS = "◇◆■□▶▷►○●❍❏❑◎◈◯▣☐"                    # 소제목에 쓰는 글머리 (항목 글머리 - ⦁ · ※ ➣ ☞ 는 소제목이 아니다)
_NOTE_BULLETS = "⦁※➣☞►•◦▪✔✓"                             # 설명·참고 줄에 쓰는 글머리
_MID_BULLET = re.compile(rf"\s+(?=[{_BULLETS}])")
# 번호 — '1.' '가.' '(1)' 'I.' 그리고 점 없는 '1 학생증 사진 등록'(①이 NFKC 로 1 이 된 것). '2 학기' 같은 단위는 번호가 아니다
_NUMBERING = (r"\d{1,2}\s*[.)]|[가-하]\s*[.)]|\(\s*[0-9가-하]{1,2}\s*\)|[IVX]{1,4}\s*[.)]"
              r"|\d{1,2}\s+(?!(?:학기|학년|차|회|부|명|개|일|월|주|시|분|단계|과목|학점|년))(?=[가-힣])")
_LEAD = re.compile(rf"^(?:{_NUMBERING}|[{_BULLETS}\-–*·.]+|\[[^\]]*\]|【[^】]*】|[^\w\s()\[\]【】<>'\"‘’“”「」『』]+)\s*")   # 끝은 ♥ ★ 같은 장식 기호
_TRAIL_WORDS = re.compile(r"\s*(?:기간|일시|일정|기한|날짜|시간|일자|시기)\s*$")
# 이름이 아닌 이름표 — 이런 줄의 일정 이름은 위 소제목이나 공지 제목에서 가져온다
_GENERIC = {"", "기간", "일시", "일정", "기한", "날짜", "시간", "일자", "시기", "때", "신청", "접수", "신청접수", "접수신청",
            "신청및접수", "접수및신청", "시행", "운영", "진행", "실시", "마감", "신청마감", "접수마감", "기타"}
# 혼자서는 뜻이 안 통하는 이름표 — 이 말들로만 이루어졌으면 '공지 제목 · 이름표' 로 쓴다 ('제출' '합격자 발표' '최종 등록')
_DEPENDENT = re.compile(
    r"(?:[1-9]차|최종|추가|예비|서류|원서|지원서|신청서|면접|심사|합격자|선발자|대상자|결과|발표|공고|공지|선발|제출|접수|신청|납부|등록|"
    r"수업|확인|정정|변경|취소|추천|모집|통보|입력|마감|시작|종료|온라인|방문|개별|평가|전형|일정|기간|일시|기한|및|"
    r"학과|학부|전공|석사|박사|공통|구분|기타|관리대학|대학원|대학|학생|[·/,\s()]+)+")
_PARTICLE_END = re.compile(r"[은는이가을를에의와과로]$")
# 조사처럼 보이지만 낱말의 끝인 것 — '수업평가' '전과' '강의' '진로' 가 문장 조각으로 몰려 이름을 잃었다
_NOUN_END = re.compile(r"(?:평가|추가|허가|인가|휴가|국가|단가|학과|교과|전과|결과|성과|효과|통과|강의|회의|심의|협의|문의|동의|"
                       r"건의|논의|결의|합의|진로|경로|차이|나이|놀이|가을|마을|수료|치료|진료|자료|종료|완료|만료|의뢰|"
                       r"동아리|세미나|오리엔테이션|워크숍)$")
_CLAUSE = re.compile(r"경우|하여|하고|하되|하며|되며|이며|않은|않았을|않았|위하여|에서는|으로써|하오니|바랍니다|합니다|됩니다|입니다")
_MID_PARTICLE = re.compile(r"[가-힣](?:은|는|을|를|으로)\s")                 # 이름표 가운데의 조사 — 문장이다
_ACTION_WORDS = re.compile(
    r"기간|신청|접수|납부|등록|마감|정정|취소|철회|제출|발급|까지|일시|일정|시험|개강|종강|휴업|보강|면접|배정|휴학|복학|수요조사|"
    r"고지서|평가|기한|선발|공고|폐강|추천|모집|발표|심사|수업|졸업|학위|수료|전과|유보|이의|인정|개설|교류|논문|시행|실시|"
    r"설명회|오리엔테이션|입학식|수여식|방학|열람|조회|확인|전공|교직|학점|성적|수강|고사|대출|조사")
# 그 자체로 일정을 뜻하는 말 — 첨부·OCR 에서 읽은 이름표는 이것이 있어야 일정으로 본다
_SCHEDULE_WORDS = re.compile(
    r"기간|신청|접수|납부|등록|마감|정정|취소|철회|제출|발급|까지|일시|일정|시험|개강|종강|휴업|보강|면접|배정|휴학|복학|수요조사|"
    r"고지서|평가|기한|선발|공고|폐강|발표|심사|수업|고사|설명회|오리엔테이션|입학식|수여식|방학")
# 날짜가 일정이 아니라 자격 조건인 경우 — '2026. 8. 31. 까지인 자' · '2027. 2. 28. 까지 휴학 만료인 자'
_CONDITION_AFTER = re.compile(r"^\s*(?:까지|이전|이후|부터)?\s*(?:인|의|에|이)?\s*(?:자|학생|분)(?:\b|[\s,.)])")
_CONDITION_SENT = re.compile(
    r"^\s*(?:까지|이전|이후|부터|기준|현재)?\s*[^.|]{0,14}?(?:만료|해당|재학|재적|이수|취득|입학|졸업|경과|출생)[^.|]{0,6}?"
    r"(?:인|한|된|하는|중인)?\s*(?:자|학생|사람|분|경우)(?![가-힣])")
# 일정이 아닌 날짜의 이름표 — 기준일·작성일·만료일, 그리고 '관련: 한국장학재단 국가장학실-4991(2026.11.17.)' 같은 근거 문서
_NOT_SCHEDULE_LABEL = re.compile(r"(?:기준일?|현재|작성일|게시일|공고일|수정일|개정일?|제정일?|생년월일|입학일|전역일|만료일?)\s*$"
                                 r"|^(?:관련|근거|관련\s*근거|참조|출처)\s*[:：]|-\s*\d{3,}$")
_DEADLINE_LABEL = re.compile(r"(?:기한|마감일?|종료일?|까지)[\s:：]*$")              # 이름표가 '○○ 기한' 이면 그 날짜는 마감이다
# '…를 2026. 4. 6.(월)까지 학과사무실로 제출하여 주시기 바랍니다' · '… 9. 7.(월)~9. 18.(금)에 서류를 제출' · '…까지 입니다'
# — 문장이지만 날짜의 뜻(이 공지가 말하는 일의 마감·기간)은 분명하다. 이름은 공지 제목에서 가져온다
_ACTION_SENT = re.compile(
    r"^\s*(?:\[[^\]]{0,20}\])?\s*일?\s*(?:까지|에|동안|중)\s*(?:입니다|임(?![가-힣])"
    r"|(?:(?!되어|하여|이며|이고|므로|으니|오니|지만)[^.\n|]){0,28}?"            # 사이에 다른 절이 끼면('…자리를 비우게 되어 …') 마감 문장이 아니다
    r"(?:제출|신청|접수|납부|등록|회신|통보|완료|입력|방문|송부|발송|지원|응시|보내|연락|참석|실시)"
    r"(?!\s*(?:이|은|는|도)?\s*(?:불가|안\s*됨|안\s*됩|없|금지|제한)))")
# 날짜가 일정이 아니라 고친 날·기준일인 경우 — '(24.1.25.자 변경)' '2026. 4. 기준'
_REVISION_AFTER = re.compile(r"^\s*\.?\s*(?:자(?![가-힣])|현재|기준|개정|수정|변경|업데이트)")
_SCOPE = re.compile(r"(?:동계|하계|여름|겨울)\s*(?:계절\s*학기|계절\s*수업|특별\s*학기)")
# OCR 로 읽은 이름표는 글자가 틀릴 수 있다('창업휴학' → '참업享학'). 아는 학사 낱말로만 이루어졌을 때만 이름으로 쓰고,
# 아니면 공지 제목을 이름으로 쓰되 이름표에서 '미등록'·'2차'·'3학년' 같은 구분만 가져온다 ('2학기 창업휴학 (미등록)')
_OCR_VOCAB = re.compile(
    r"(?:수강|신청|정정|취소|철회|등록금|미등록|등록|납부|고지서|출력|조회|휴학|복학|창업|일반|조기|연장|계절학기|계절|학기|동계|하계|"
    r"성적|이의|졸업|수료|유보|예비|사정|전과|복수전공|부전공|융합전공|연계전공|전공|배정|변경|교과구분|폐강|교과목|과목|수업|평가|"
    r"시험|중간|기말|고사|개강|종강|보강|휴업|학점|인정|교류|수학|추천|학위|논문|심사|발표|접수|제출|서류|면접|선발|합격자|공고|"
    r"기간|일시|일정|기한|마감|최종|추가|및|학년|신입생|재학생|편입생|학부|대학원|차|제|\d+|[·/,()~\-])+")
_QUALIFIER = re.compile(r"미등록|등록|[1-9]\s*차|최종|추가|[1-6]\s*학년|신입생|재학생|편입생|대학원|학부")
# 신청한 사람에게만 뜻이 있는 일정 — 타 대학 교류수학 공지의 '○○대 수업기간·선발결과 발표', 자유학기제의 '중간보고서 제출'.
# 신청 단계(추천기한·신청기간)는 누구나 봐야 하지만 그 뒤 일정은 신청자만의 것이라 '내 해당'을 판단하지 않는다(캘린더에 자동으로 넣지 않는다)
_OPT_IN = re.compile(r"타\s*대학|교류\s*수학|학점\s*교류|자유\s*학기제")
_EXCHANGE_UNIV = re.compile(r"타\s*대학교?\s*\(\s*([^)]+?)\s*\)")


def _is_apply_step(label: str) -> bool:
    return bool(re.search(r"추천|접수|모집|지원서", label)) or ("신청" in label and "수강" not in label)


def _with_univ(name: str, univ: str, scope: str, cell: str) -> str:
    """타 대학 교류수학 공지의 일정 이름에 그 대학을 넣는다 — '동계 계절학기 수강료 납부' 가 우리 학교 것으로 읽히지 않게
    ('동계 계절학기 한양대 수강료 납부'). 표의 대학명 칸은 '광주' · '조선 대학교' · '서울 과기대' 처럼 줄임·줄바꿈이 섞여 있어,
    같은 대학을 가리키면(앞 두 글자가 같으면) 공지 제목에 적힌 이름('광주대' · '조선대')으로 바꿔 쓴다."""
    cell = tidy(cell)
    if cell and squash_label(cell)[:2] == squash_label(univ)[:2]:
        pat = re.compile(r"\s*".join(re.escape(tok) for tok in cell.split()))
        if pat.search(name):
            return pat.sub(lambda _m: univ, name, count=1)
    if univ[:2] in name:
        return name
    return name.replace(scope, f"{scope} {univ}", 1) if scope and name.startswith(scope) else f"{univ} {name}"


_SIGNER =re.compile(r"총장|학장|학과장|학부장|처장|원장|센터장|단장|위원장|드림|올림|배상|귀하")
_ENDS_SENTENCE = re.compile(r"(?:다|요|음|함|임|됨|것|바람|니다|세요|시오)\s*[.!]?\s*$|[.!?]\s*$")
ACADEMIC_WRITERS = ("학사과", "재무과", "교육혁신정책실", "학생과")


def squash_label(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _deadline_by_label(raw: str) -> bool:
    """'성적표 제출 기한[학생→소속학과(부)]:' · '추천기한(연장)' — 덧붙인 괄호를 떼고 본다."""
    return bool(_DEADLINE_LABEL.search(re.sub(r"\[[^\]]*\]|\([^)]*\)", "", tidy(raw))))


def clean_label(s: str) -> str:
    s = tidy(s)
    for _ in range(4):
        s2 = _LEAD.sub("", s)
        if s2 == s:
            break
        s = s2
    s = re.sub(r"^20\d{2}\s*학년도\s*", "", s)
    for _ in range(2):
        s = re.sub(r"[\s:：\-–=(\[~∼]+$", "", s)              # 끝에 남은 '(' ':' 같은 찌꺼기
        s = re.sub(r"\s*\[[^\]]*\]$", "", s)                   # '제출 기한[학생→소속학과(부)]' 의 덧붙인 설명
    s = re.sub(r"\s*및\s*(?:장소|방법|대상|절차|인원|시간|내용)$", "", s)       # '일시 및 장소' → '일시'
    s = re.sub(r"(.{4,}?)\1+$", r"\1", s)                      # PDF 표 칸이 겹쳐 읽힌 '수업계획서 입력수업계획서 입력'
    core = _TRAIL_WORDS.sub("", s)
    # '수업 기간'·'납부기간' 처럼 떼면 두 글자만 남는 이름은 그대로 둔다 ('수업' 만으로는 뜻이 안 통한다)
    if len(re.sub(r"[^가-힣A-Za-z0-9]", "", core)) >= 3 or squash_label(core) in _GENERIC:
        s = core
    return s.strip(" :·,")


def _is_fragment(label: str) -> bool:
    """이름이 아니라 문장 조각인가 — '우리 대학교에서는', '등록금 고지서 확인은', '…않았을 경우 …', '소속 대학으로 성적 발송은 본교 …'."""
    if _CLAUSE.search(label) or _MID_PARTICLE.search(label) or label.startswith("및 "):     # '및 협약서 작성' — 줄바꿈된 칸의 뒷부분
        return True
    return bool(_PARTICLE_END.search(label)) and not _NOUN_END.search(label)


def _fragment_tail(label: str) -> str:
    """'수강신청하지 않았을 경우 수강 신청 정정기간 (' → '수강 신청 정정'. 마지막 절 뒤가 이름이면 그것을 쓴다."""
    ms = list(_CLAUSE.finditer(label))
    tail = clean_label(label[ms[-1].end():]) if ms else ""
    if (tail and not _is_fragment(tail) and squash_label(tail) not in _GENERIC and len(tail) <= 30
            and len(re.sub(r"[^가-힣]", "", tail)) >= 3 and not re.match(r"(?:에|만|은|는|이|가|을|를|도|로)(?![가-힣]{2})", tail)):
        return tail                                # '…협의된 경우에만' 의 '에만' 같은 조사 꼬리는 이름이 아니다
    return ""


def _label_kind(label: str) -> str:
    """generic(이름 아님) · dependent(혼자서는 뜻이 안 통함) · fragment(문장) · specific."""
    if squash_label(label) in _GENERIC:
        return "generic"
    if len(label) > 30 or _is_fragment(label):
        return "fragment"
    if _DEPENDENT.fullmatch(label):
        return "dependent"
    return "specific"


def _scope_of(head: str) -> str:
    m = _SCOPE.search(head)
    return tidy(m.group(0)) if m else ""


def _compose(topic: str, label: str, sep: str = " · ") -> str:
    """'전공배정 및 변경 신청' + '제출일시' → '전공배정 및 변경 신청 · 제출일시'. 이름표가 이미 제목 안에 있으면 제목만."""
    if not label or not topic:
        return topic or label
    core = squash_label(_TRAIL_WORDS.sub("", label)) or squash_label(label)
    if core in squash_label(topic):
        return topic
    return f"{topic}{sep}{label}"


# ── 공지: 줄 다듬기 ─────────────────────────────────────────

_HG = "가-힣"
_TILDES = "~∼〜"
_STARTS_DATE = re.compile(
    rf"^(?:20\d{{2}}\s*[.\-/년]|{_YEAR_MARK}\s?\d{{2}}\s*[.\-/년]|[23]\d\s*[.년]\s*\d|\d{{1,2}}\s*[./월]\s*\d)")
_STARTS_TIME = re.compile(r"^(?:오전|오후)?\s*\d{1,2}\s*(?::\s*\d{2}|시(?!\s*간))")
_HEADER_WORDS = re.compile(r"구분|기간|일정|일시|기한|내용|비고|대상|날짜|일자|시간|장소|항목|업무|절차|단계|방법|학년|대학명?|학과|과정|종류|유형")
# 날짜가 있어도 일정이 아닌 표 칸 — 대상·자격·비고 (그 칸 안에 '이름: 날짜' 가 따로 적혀 있을 때만 읽는다)
_NOT_DATE_COL = re.compile(r"대상|자격|비고|내용|방법|장소|조건|서류|문의|금액|수강료|등록금|참고|유의|요건|기준|혜택|인원")
_NOT_LABEL_COL = re.compile(r"대상|자격|비고|장소|금액|인원|번호|순번|연번|No", re.I)      # 행 이름이 될 수 없는 칸
_TIME_CELL = re.compile(r"^\s*(?:오전|오후)?\s*\d{1,2}\s*(?::\s*\d{2}|시)(?:\s*\d{1,2}\s*분)?"
                        r"(?:\s*[~∼〜\-–]\s*(?:오전|오후)?\s*\d{1,2}\s*(?::\s*\d{2}|시)(?:\s*\d{1,2}\s*분)?)?\s*(?:\([^)]{0,12}\))?\s*$")
_HEAD_STOP = {"방법", "대상", "장소", "유의사항", "내용", "절차", "문의", "비고", "기타", "참고", "서류", "제출서류", "공고", "안내",
              "목적", "근거", "관련근거", "주요내용", "주요일정", "붙임", "기타사항", "참고사항", "신청방법", "신청대상", "지원자격",
              "신청자격", "문의처", "유의", "주의사항", "개요"}
HEADING_REACH = 8                    # 소제목이 이름으로 쓰이는 범위(조각 수) — 멀리 떨어진 '기간:' 줄에는 붙이지 않는다


def _despace(line: str) -> str:
    """글자마다 띄어 쓴 줄('특 별 학 기  신 청 ‘26.10.19.(월)')을 붙인다 — PDF 표의 균등 배치. 두 칸 이상은 낱말 경계로 남긴다."""
    toks = [t for t in line.split(" ") if t]
    hangul = [t for t in toks if re.search(f"[{_HG}]", t)]
    single = [t for t in hangul if len(re.sub(f"[^{_HG}]", "", t)) == 1]
    if len(single) < 4 or len(single) < 0.6 * len(hangul):
        return line
    s = re.sub(r" {2,}", "\x00", line)
    s = re.sub(rf"(?<=[{_HG}(/·]) (?=[{_HG})/·])", "", s)
    return s.replace("\x00", " ")


def _tail_span(line: str, ctx: date) -> Optional[Span]:
    """줄이 날짜·기간으로 끝나면 그것."""
    sps = find_spans(line, ctx)
    if not sps or line[sps[-1].pos_end:].strip(" ."):
        return None
    return sps[-1]


def _join_wrapped(lines: list[str], ctx: date) -> list[str]:
    """줄 가운데서 끊긴 기간을 잇는다 — PDF 표 칸·OCR·<br> 로 줄을 나눈 본문."""
    out: list[str] = []
    for ln in lines:
        prev = out[-1] if out else ""
        join = False
        if prev:
            starts = bool(_STARTS_DATE.match(ln) or _STARTS_TIME.match(ln))
            if re.search(rf"[{_TILDES}]\s*$", prev) and starts and find_spans(prev, ctx):
                join = True                                   # '… 10:00 ~' / '’27.1.8.(금) 18:00'
            elif re.match(rf"^[{_TILDES}]\s*(?:['’‘\d(]|오전|오후)", ln) and _tail_span(prev, ctx):
                join = True                                   # '… 10:00' / '~ 11.6.(금) 18:00'
            elif _STARTS_TIME.match(ln):
                t = _tail_span(prev, ctx)
                join = bool(t and not t.has_time and t.end is None)    # '‘26.11.19.(목)' / '10:00~18:00'
        if join:
            out[-1] = f"{prev} {ln}"
        else:
            out.append(ln)
    return out


def _label_only(line: str, ctx: date) -> bool:
    """날짜 없이 이름표만 있는 짧은 줄인가 — 다음 줄의 날짜에 붙일 수 있는 것."""
    if len(line) > 30 or " | " in line or line[:1] in _NOTE_BULLETS:
        return False
    stem = line.rstrip(":： ")
    if re.search(r"[:：]", stem) or _ENDS_SENTENCE.search(stem) or _SIGNER.search(squash_label(line)):
        return False
    if len(_HEADER_WORDS.findall(line)) >= 2:                 # 표 머리글 '업무명 기간 내용'
        return False
    core = re.sub(r"[^가-힣A-Za-z0-9]", "", clean_label(stem))
    if not (2 <= len(core) <= 20) or not re.search(f"[{_HG}]", core):
        return False
    return not find_spans(line, ctx)


def _attach_labels(lines: list[str], ctx: date) -> list[str]:
    """날짜로 시작하는 줄 위의 이름표 줄(두 줄까지)을 그 줄 앞에 붙인다 — 표 칸이 줄바꿈된 PDF, 이름표와 값이 따로 읽힌 OCR.
    글 끝의 서명 날짜(게시일 무렵의 날짜 하나뿐인 줄)에는 붙이지 않는다."""
    out: list[str] = []
    for ln in lines:
        if out and _STARTS_DATE.match(ln):
            sps = find_spans(ln, ctx)
            sp = sps[0] if sps and sps[0].pos <= 1 else None
            strong = sp is not None and (sp.year_explicit or sp.weekday_ok is not None or sp.has_time or sp.is_period)
            signature = (sp is not None and not ln[sp.pos_end:].strip(" .") and not sp.has_time and sp.end is None
                         and -7 <= (sp.start - ctx).days <= 1)
            if strong and not signature:
                labels: list[str] = []
                while out and len(labels) < 2 and _label_only(out[-1], ctx):
                    labels.insert(0, out.pop().rstrip(":： "))
                if labels:
                    ln = f"{' '.join(labels)} {ln}"
        out.append(ln)
    return out


def _prep_lines(text: str, ctx: date, ocr: bool = False) -> list[str]:
    """ocr=True — 이미지에서 읽은 글자. 표 이미지는 OCR 이 칸 단위로 읽어 줄 순서가 뒤섞인다
    ('환불금액' 칸의 '수강료의 2/3 환불' 다음 줄에 '취소기간' 칸의 '~ 27.1.5(화)' 가 온다) → 윗줄을 이름표로 붙이지 않는다."""
    lines = []
    for ln in nfkc(text).splitlines():
        ln = WS.sub(" ", _despace(ln)).strip()
        if ln:
            lines.append(ln)
    lines = _join_wrapped(lines, ctx)
    return lines if ocr else _attach_labels(lines, ctx)


def _as_heading(part: str, ctx: date) -> Optional[str]:
    """소제목 줄이면 그 이름('' = 소제목이지만 이름으로는 못 쓴다 — 앞 소제목을 끊는다), 아니면 None."""
    if part[:1] in _NOTE_BULLETS or part[:1] in "-–*·" or len(part) > 40:
        return None
    marked = bool(re.match(rf"^(?:[{_HEAD_BULLETS}]|{_NUMBERING}|<[^>]{{1,20}}>|\[[^\]]{{1,20}}\]|【[^】]{{1,20}}】)", part))
    stem = part.rstrip(":： ")
    if re.search(r"[:：]\s*\S", stem) or _ENDS_SENTENCE.search(stem) or _SIGNER.search(squash_label(part)):
        return None
    stem = re.sub(r"(?:\s*[\[(][^\[\]()]{0,30}[\])])+\s*$", "", stem) or stem     # '유보비 납부 기간[고지서 발행](추가 납부 기간 없음)'
    body = clean_label(stem)
    if not body or not re.search(f"[{_HG}]", body) or len(body) > 30:
        return None
    if not marked and not (_ACTION_WORDS.search(body) and len(body) <= 20):
        return None
    if not marked and len(_HEADER_WORDS.findall(part)) >= 2:
        return None                                # 글머리 없는 '운영 내용 일정(기간) 세부 내용' 은 소제목이 아니라 표 머리글이다
    if find_spans(part, ctx):
        return None
    body = re.sub(r"\s*(?:안내|사항|방법|절차)$", "", body).strip() or body
    if squash_label(body) in _GENERIC or squash_label(body) in _HEAD_STOP:
        return ""
    return body


@dataclass
class _Seg:
    """추출 단위 — 줄 하나(글머리 기호에서 한 번 더 자른 조각) 또는 표 행 하나."""
    text: str
    origin: str                              # body · attachment · ocr · title
    heading: str = ""                        # 위쪽의 가장 가까운 소제목
    cells: Optional[list[str]] = None        # 표 행이면 칸들
    header: Optional[list[str]] = None       # 그 표의 머리글 (칸 수가 맞을 때만)
    above: str = ""                          # 바로 윗줄이 소제목이면 그 줄 원문 — '2. 등록금 납부기간' 아래의 '- 2026년 8월 26일(수)~9월 11일(금)'


_HEADER_FIRST = re.compile(r"^(?:구\s*분|항\s*목|분\s*류|일\s*정|내\s*용|업\s*무\s*명?|단\s*계|절\s*차|과\s*정|대학명|학\s*년|연\s*번|번\s*호|순\s*번)$")


def _is_header(cells: list[str], ctx: date) -> bool:
    """표의 첫 행이 머리글인가. 첫 칸이 '구분'·'항목' 이면 다른 칸에 '( ~12.18(금) 11시까지 )' 같은 날짜가 섞여 있어도 머리글이다."""
    if len(cells) < 3 or not all(len(c) <= 40 for c in cells):
        return False
    if _HEADER_FIRST.match(cells[0]):
        return True
    return (all(len(c) <= 20 for c in cells) and bool(_HEADER_WORDS.search(" ".join(cells)))
            and not any(find_spans(c, ctx) for c in cells))


def _marker(part: str) -> str:
    """줄 머리의 종류. 소제목과 같은 종류로 시작하는 줄은 그 소제목의 아래가 아니라 옆이다 —
    '2. 대체교과목 지정원칙' 다음의 '4. 신청 기한: …' 은 지정원칙의 기간이 아니다."""
    if part[:1] in _HEAD_BULLETS or part[:1] in _NOTE_BULLETS or part[:1] in "-–*·":
        return part[:1]
    for pat, name in ((r"\d{1,2}\s*[.)]", "1."), (r"[가-하]\s*[.)]", "가."), (r"\(\s*\d{1,2}\s*\)", "(1)"),
                      (r"\(\s*[가-하]\s*\)", "(가)"), (r"[IVX]{1,4}\s*[.)]", "I.")):
        if re.match(pat, part):
            return name
    return ""


def _split_segments(text: str, origin: str, ctx: date) -> list[_Seg]:
    segs: list[_Seg] = []
    heading, age, heading_mk = "", HEADING_REACH + 1, ""
    above = ""                               # 방금 지난 소제목 줄 (바로 다음 조각에만 넘긴다)
    header: Optional[list[str]] = None
    in_table = False
    ocr = origin == "ocr"                    # OCR 글자는 줄 순서를 믿을 수 없다 → 소제목·윗줄을 이름으로 쓰지 않는다
    for line in _prep_lines(text, ctx, ocr):
        if " | " in line:
            cells = [c.strip(" |") for c in line.split(" | ")]
            cells = [c for c in cells if c]
            if not in_table:
                in_table = True
                header = cells if _is_header(cells, ctx) else None
                if header:
                    continue
            hdr = None
            if header and len(cells) == len(header):
                hdr = header
            elif header and len(cells) == len(header) - 1:        # 첫 칸이 위 행과 합쳐진(rowspan) 행
                hdr = header[1:]
            segs.append(_Seg(line, origin, heading if age <= HEADING_REACH else "", cells, hdr))
            age, above = age + 1, ""
            continue
        in_table, header = False, None
        for part in _MID_BULLET.split(line):
            part = part.strip()
            if not part:
                continue
            mk = _marker(part)
            h = None if ocr else _as_heading(part, ctx)
            if h is not None:
                heading, age, heading_mk, above = h, 0, mk, part
                continue
            if mk and mk == heading_mk:          # 소제목과 같은 수준의 줄 — 그 소제목의 범위를 벗어났다
                heading, heading_mk, above = "", "", ""
            segs.append(_Seg(part, origin, heading if age <= HEADING_REACH else "", above=above))
            age, above = age + 1, ""
    return segs


@dataclass
class _Piece:
    """조각 하나에서 읽은 날짜 하나와 그 이름표."""
    raw_label: str                           # 날짜 앞의 글 (다듬기 전)
    label: str                               # 다듬은 이름표
    text: str                                # 날짜가 든 글 (조건·괄호 판단용)
    span: Span
    quote: str                               # 근거로 남길 원문
    aud_raw: str = ""
    grade: str = ""                          # '(4학년)' 처럼 날짜마다 붙은 학년


def _after_date_label(rest: str) -> str:
    """날짜 뒤에 오는 이름 — '12. 15.(화) 졸업논문 발표회'. 조건·문장('까지 …', '이후 …', '…합니다')이나 장소뿐이면 ''."""
    raw = rest.lstrip(" :-–·,")
    if not raw or re.match(r"(?:까지|부터|이후|이전)|(?:에|은|는|이|가|을|를|로)(?=\s|$|[.,)])", raw):
        return ""
    if _ENDS_SENTENCE.search(raw) or _SIGNER.search(squash_label(raw)):
        return ""
    label = clean_label(raw)
    if not (2 <= len(re.sub(r"[^가-힣]", "", label)) and len(label) <= 24) or not _SCHEDULE_WORDS.search(label):
        return ""
    if re.search(r"[/%]|환불|이상|이하|미만|초과|경과|불가|가능", label):
        return ""                                  # '수강료의 1/2 환불 총 수업일수 1/2경과 전' — 날짜 뒤의 설명이지 이름이 아니다
    return label if _label_kind(label) in ("specific", "dependent") else ""


def _row_pieces(seg: _Seg, ctx: date) -> Iterator[_Piece]:
    """표 행 → 날짜 칸마다 한 건. 머리글을 모르면 첫 날짜 칸만(예전과 같다), 알면 칸마다 '행 이름 + 머리글' 로.
    날짜가 맨 앞 칸인 행('2026. 12. 15.(화) ~ 12. 21.(월) | 제2학기 기말고사 | 수업')은 다음 칸이 이름이다."""
    cells, hdr = seg.cells or [], seg.header
    dated = []
    for j, cell in enumerate(cells):
        parts = _MID_BULLET.split(cell)
        for k, part in enumerate(parts):
            sps = find_spans(part, ctx)
            if not sps:
                continue
            timed = False
            if (k == len(parts) - 1 and j + 1 < len(cells) and _TIME_CELL.match(cells[j + 1])
                    and len(sps) == 1 and not sps[0].has_time):
                again = find_spans(f"{part} {cells[j + 1]}", ctx)      # 시각이 옆 칸에 따로 있는 표 — '‘26.7.30.(목) | 10:00 ~ 12:00'
                if again and again[0].has_time:
                    sps, timed = again, True
            dated.append((j, part.strip(), sps, timed))
    if not dated:
        return
    first = dated[0][0]

    if first == 0:                              # 날짜가 맨 앞 칸
        j, part, sps, timed = dated[0]
        sp = sps[0]
        own = clean_label(part[:sp.pos])
        rest = part[sp.pos_end:].replace("까지", "")
        if not own and not re.search(r"[가-힣]{2,}", rest) and len(cells) > 1:
            src = "" if timed else cells[1]     # 시각 칸이 따로 있는 행은 행사 시간표의 한 줄 — 이름은 공지 제목
            if find_spans(src, ctx) and re.search(r"[:：]", src):
                src = re.split(r"[:：]", src, 1)[0]            # '제2학기 수강신청(학년별): 8.7.(4학년), …'
            # 보강일 행 '2027. 5. 13.(목) 부처님오신날 보강' — 앞의 날짜는 쉬었던 날이다. 이름에서는 뗀다
            src = re.sub(r"^\s*(?:20\d{2}\s*\.\s*)?\d{1,2}\s*\.\s*\d{1,2}\s*\.?\s*\(\s*[월화수목금토일]\s*\)\s*(?=[가-힣])", "", src)
            label = clean_label(src)
            if not (label and len(label) <= 40 and re.search(r"[가-힣]", label)
                    and _label_kind(label) in ("specific", "dependent")):
                label, src = "", ""
            yield _Piece(raw_label=src, label=label, text=part[:sp.pos_end], span=sp, quote=seg.text[:200])
            return

    row_label = ""
    for j in range(first):                      # 행 이름 = 날짜 칸 앞의 칸 (번호·대상 칸은 건너뛴다)
        if (hdr and _NOT_LABEL_COL.search(hdr[j])) or not re.search(r"[가-힣A-Za-z]", cells[j]):
            continue
        row_label = clean_label(cells[j])
        break
    aud_raw = ""
    if hdr:
        aud_raw = next((tidy(c).strip("·. ")[:60] for h, c in zip(hdr, cells) if re.search(r"대상|자격", h)
                        and not find_spans(c, ctx)), "")
    elif first + 1 < len(cells) and not find_spans(cells[first + 1], ctx) and not _TIME_CELL.match(cells[first + 1]):
        aud_raw = tidy(cells[first + 1]).strip("·. ")[:60]
    for j, part, sps, _timed in dated:
        sp = sps[0]
        raw_inner = part[:sp.pos]
        inner = clean_label(raw_inner)
        inner_kind = _label_kind(inner) if inner else ""
        inner_ok = inner_kind in ("specific", "dependent")
        if hdr and _NOT_DATE_COL.search(hdr[j]) and not inner_ok:
            continue                           # 자격·비고 칸의 날짜는 조건이다
        if j != first and not hdr and not inner_ok:
            continue                           # 머리글을 모르는 표 — 첫 날짜 칸만
        col = clean_label(hdr[j]) if hdr else ""
        col_ok = bool(col) and _label_kind(col) != "generic" and not _NOT_DATE_COL.search(hdr[j])
        # 이름표: 칸 안의 '이름: 날짜' > 머리글(+ 칸 안의 '발표' 같은 말) > 행 이름
        if inner_kind == "specific":
            label, raw = inner, raw_inner
        elif col_ok:
            label = f"{col} {inner}".strip() if inner_kind == "dependent" else col
            raw = f"{hdr[j]} {raw_inner}"
        elif inner_kind == "dependent":
            label, raw = inner, raw_inner
        else:
            label, raw = "", (cells[first - 1] if first and j == first else raw_inner)
        # 머리글이 있는 표의 행 이름(대학·구분)은 앞에 붙인다 — '부산 대학교 추천기한', '전과 서류제출'
        if hdr and row_label and _label_kind(row_label) == "specific" and row_label not in label:
            label = f"{row_label} {label}".strip()
        elif not label:
            label = row_label
        yield _Piece(raw_label=raw, label=label, text=part, span=sp, quote=seg.text[:200], aud_raw=aud_raw)


def _line_pieces(seg: _Seg, ctx: date) -> Iterator[_Piece]:
    spans = find_spans(seg.text, ctx)
    if not spans:
        return
    raw_label = seg.text[:spans[0].pos] if seg.origin != "title" else ""
    if seg.origin != "title" and not re.search(r"[가-힣A-Za-z]", raw_label):
        # 날짜로 시작하는 줄 — 대개 서명('2026. 9. 14.')이나 조건 문장이다. 날짜 뒤가 짧은 이름이면('12. 15.(화) 졸업논문 발표회') 그것을 읽는다
        if seg.origin == "ocr":
            return                                 # 이미지에서 읽은 글자는 줄 순서가 섞인다(포스터의 시간표 등) — 이름표가 앞에 있는 줄만 읽는다
        sp = spans[0]
        label = _after_date_label(seg.text[sp.pos_end:]) if len(spans) == 1 else ""
        if label:
            yield _Piece(raw_label=label, label=label, text=seg.text[:sp.pos_end], span=sp, quote=seg.text[:200])
        elif seg.above and re.fullmatch(r"(?:\s|까지|부터|마감|\[[^\]]*\]|\([^)]*\)|[.,])*", seg.text[sp.pos_end:]):
            # 소제목 바로 아래의 날짜뿐인 줄 — '2. 등록금 납부기간' / '- 2026년 8월 26일(수)~9월 11일(금) 까지'. 소제목이 이름표다.
            # 날짜 뒤에 말이 더 있으면('‘26. 10. 29.(목) 이후 열람 가능') 값이 아니라 설명 문장이다
            up = clean_label(seg.above.rstrip(":： "))
            if squash_label(up) not in _HEAD_STOP and (squash_label(up) in _GENERIC or _ACTION_WORDS.search(seg.above)):
                yield _Piece(raw_label=seg.above, label=up, text=seg.text, span=sp, quote=f"{seg.above} {seg.text}"[:200])
        return
    multi = [s for s in spans if _GRADE_LABEL.search(seg.text[s.pos:s.pos_end + 14])]
    use = spans[:1] if len(multi) < 2 else multi
    for sp in use:
        g = _GRADE_LABEL.search(seg.text[sp.pos:sp.pos_end + 14]) if len(use) > 1 else None
        yield _Piece(raw_label=raw_label, label=clean_label(raw_label), text=seg.text, span=sp, quote=seg.text[:200],
                     grade=tidy(g.group(1)) if g else "")


# ── 공지: 신뢰도 ────────────────────────────────────────────

_KIND_SCORE = {"specific": 0.15, "dependent": 0.15, "topic": 0.10, "heading": 0.10, "generic": 0.10,
               "deadline_sentence": 0.05, "none": 0.0, "fragment": -0.10}
OCR_CAP = 0.70                       # OCR 로 읽은 날짜는 요일이 달력과 맞을 때만 자동 등록한다 (숫자 하나만 틀려도 요일이 어긋난다)
NEAR_DAYS = (-45, 200)               # 연도 없는 날짜가 게시일에서 이 안쪽이면 추정을 믿을 만하다
PAST_DAYS = 60                       # 게시일보다 이만큼 넘게 앞서 끝난 날짜는 일정으로 만들지 않는다
_LABELLED = ("specific", "dependent", "heading", "generic")     # 이름표 줄에서 읽은 일정 (문장에서 읽은 것과 구분)


def _confidence(sp: Span, kind: str, official: bool, origin: str, ctx: date) -> tuple[float, list[str]]:
    """틀릴 수 있는 곳마다 점수를 준다 (요구사항정의서 F1 12절 '신뢰도').

    날짜  +0.20 연도가 적혀 있거나, 추정했어도 적힌 요일이 달력과 맞음 · +0.10 추정이지만 게시일 가까이 · −0.05 요일이 달력과 다름
    이름  +0.15 이름표가 구체적 · +0.10 '기간:' 같은 이름표 줄(이름은 소제목·공지 제목) · +0.05 '…까지 제출' 문장 · −0.10 그 밖의 문장
    형식  +0.05 학사 부서·소속 게시판 · +0.05 기간·마감·시각 중 하나 · +0.05 시각과 끝이 함께
    출처  −0.05 첨부 · −0.05 OCR(요일이 안 맞으면 0.70 까지) · −0.05 제목에서만 찾음
    """
    c, flags = 0.50, []
    if sp.weekday_ok is False:
        c -= 0.05
        flags.append("weekday_mismatch")
    elif sp.year_explicit or sp.weekday_ok:
        c += 0.20
    else:
        flags.append("year_guessed")
        if NEAR_DAYS[0] <= (sp.start - ctx).days <= NEAR_DAYS[1]:
            c += 0.10
    c += _KIND_SCORE[kind]
    if kind == "fragment":
        flags.append("fragment")
    if official:
        c += 0.05
    if sp.is_period or sp.deadline or sp.has_time:
        c += 0.05
    if sp.has_time and (sp.is_period or sp.deadline or sp.end_time):
        c += 0.05
    if origin == "attachment":
        c -= 0.05
        flags.append("attachment")
    elif origin == "ocr":
        c -= 0.05
        flags.append("ocr")
    elif origin == "title":
        c -= 0.05
    c = max(0.05, min(0.95, c))
    if sp.year_fixed:                      # 적힌 연도를 고쳐 읽었다 — 사람이 한 번 본다
        c = min(c, 0.70)
        flags.append("year_fixed")
    # OCR 은 숫자를 틀리게 읽을 수 있다. 날짜마다 요일이 달력과 맞고(숫자 하나만 틀려도 어긋난다) 이름표가 같은 줄에 있을 때만 자동 등록한다
    if origin == "ocr" and not (sp.verified and kind in _LABELLED):
        c = min(c, OCR_CAP)
    return round(c, 2), flags


# ── 공지: 본체 ──────────────────────────────────────────────

@dataclass
class _Found:
    cand: Candidate
    kind: str
    origin: str
    order: int
    verified: bool = False                   # 날짜마다 요일로 확인됐나 (OCR 결과를 가릴 때 쓴다)


_ORIGIN_RANK = {"body": 0, "attachment": 1, "ocr": 2, "title": 3}


def _same_name(a: str, b: str) -> bool:
    """글자 구성이 같거나 한쪽이 다른 쪽에 들어 있나 — '수강신청(1차)' = '1차 수강신청', '개강 전 취소' ⊂ '개강 전 수강취소'."""
    ca, cb = Counter(normalize_title(a)), Counter(normalize_title(b))
    small, big = (ca, cb) if sum(ca.values()) <= sum(cb.values()) else (cb, ca)
    return sum(small.values()) >= 4 and not (small - big)


def _name_of(piece: _Piece, seg: _Seg, head: str, scope: str) -> Optional[tuple[str, str]]:
    """(일정 이름, 이름의 종류). None 이면 일정이 아니다."""
    sp, label = piece.span, piece.label
    after = piece.text[sp.pos_end:sp.pos_end + 40]
    if _REVISION_AFTER.match(after):
        return None                                        # '(24.1.25.자 변경)' — 고친 날이지 일정이 아니다
    if seg.origin == "title":
        return head, "none"
    if _CONDITION_AFTER.match(after[:12]) or _CONDITION_SENT.match(after):
        return None                                        # 자격 조건 속 날짜
    if _NOT_SCHEDULE_LABEL.search(label):
        return None
    # 이름표를 다듬고 나니 빈 것('- 기간:' → '')은 이름이 아닌 이름표다. 날짜 앞에 글이 아예 없으면(날짜가 맨 앞 칸인 표 행) 이름표 없음
    kind = _label_kind(label) if (label or re.search(r"[가-힣]", piece.raw_label)) else "none"
    in_paren = piece.raw_label.rstrip().endswith("(") and bool(re.match(r"\s*[월화수목금토일]?\s*\)", after))
    name = label
    if kind == "fragment":
        topic = label[:-1].strip() if re.search(r"[은는]$", label) else ""
        if _ACTION_SENT.match(after):
            name, kind = head, "deadline_sentence"
        elif (topic and len(label) <= 20 and not _CLAUSE.search(label) and not _MID_PARTICLE.search(label)
              and _label_kind(topic) in ("specific", "dependent")):
            name, kind = topic, "topic"                    # '학자금대출은 11.18.(수) 17:00까지 가능'
        else:
            name = _fragment_tail(label) or head
    elif kind == "none":
        name = head
    if in_paren and (kind in ("fragment", "none") or piece.text[:1] in _NOTE_BULLETS or re.match(
            r"\s*[월화수목금토일]?\s*\)\s*(?:→|(?:은|는|이|가|을|를|에|내에|로|으로)(?![가-힣]))", after)):
        return None                                        # 문장·참고 줄 속 괄호 — '정정기간 (9. 1. ~ 9. 7.) 내에 …' 는 다른 일정을 가리키는 말
    if seg.origin == "ocr" and kind in ("specific", "dependent", "topic") and not _OCR_VOCAB.fullmatch(squash_label(label)):
        q = _QUALIFIER.search(label)
        name, kind = (f"{head} ({squash_label(q.group(0))})" if q else head), "generic"
        return name[:80], kind
    if kind == "generic":
        h = seg.heading
        hk = _label_kind(h) if h else ""
        if hk == "specific":
            name, kind = h, "heading"
        elif hk == "dependent":
            name, kind = _compose(scope or head, h, " " if scope else " · "), "heading"
        else:
            name = head
    elif kind == "dependent":
        name = _compose(scope or head, label, " " if scope else " · ")
    if scope and kind in ("specific", "heading", "topic") and not _SCOPE.search(name) and "계절" not in name \
            and "특별학기" not in squash_label(name):
        name = f"{scope} {name}"
    return name[:80], kind


def from_post(post, cfg: dict, extra: Optional[list[tuple[str, str]]] = None, today: Optional[date] = None) -> list[Candidate]:
    """공지 글 하나 → 일정 후보들. extra = [(origin, text)] — origin 은 'attachment'(첨부 글자) · 'ocr'(이미지에서 읽은 글자)."""
    today = today or date.today()
    ctx = parse_iso_date(post.posted_at) or today
    head = clean_post_title(post.title)
    scope = _scope_of(head)
    opt_in = bool(_OPT_IN.search(head))
    um = _EXCHANGE_UNIV.search(head)
    univ = tidy(um.group(1)) if um else ""           # 타 대학 교류수학 공지 — 일정 이름에 그 대학을 넣는다
    official = (post.writer or "").strip() in ACADEMIC_WRITERS or cfg.get("kind") in ("k2web", "gnuboard", "coursemos", "xmboard")
    src_aud = Audience.from_dict(cfg.get("audience"))
    extra = list(extra or [])

    blocks: list[tuple[str, str]] = [("body", post.body or "")] + extra
    found: list[_Found] = []

    def emit(piece: _Piece, seg: _Seg) -> None:
        got = _name_of(piece, seg, head, scope)
        if got is None:
            return
        name, kind = got
        sp = piece.span
        if not _ACTION_WORDS.search(f"{piece.label} {name} {head}"):
            return
        if seg.origin == "ocr" and sp.weekdays == 0:
            return                                  # OCR 로 읽었는데 요일이 없어 확인할 길이 없는 날짜 — 숫자가 틀렸을 수 있어 일정으로 만들지 않는다
        # 첨부·OCR 의 표는 칸이 뒤섞여 읽힌다('1지망' '계절제' '광주' 가 이름표가 된다) — 이름표 자체에 일정 말이 있을 때만 읽는다
        if seg.origin in ("attachment", "ocr") and kind == "specific" \
                and not _SCHEDULE_WORDS.search(f"{piece.raw_label} {piece.label}"):
            return
        if univ:
            name = _with_univ(name, univ, scope, seg.cells[0] if seg.cells else "")
        title =f"{name} ({piece.grade})" if piece.grade else name
        deadline = sp.deadline or (sp.end is None and not sp.from_only and _deadline_by_label(piece.raw_label))
        if deadline and not sp.deadline:
            sp = Span(**{**sp.__dict__, "deadline": True})
        if (ctx - (sp.end or sp.start)).days > PAST_DAYS:
            return                                  # 게시일보다 한참 앞선 날짜 — 지난 일을 가리키는 말이지 앞으로의 일정이 아니다
        conf, flags = _confidence(sp, kind, official, seg.origin, ctx)
        if sp.end and sp.end < sp.start:
            conf, flags = 0.3, flags + ["reversed"]
        # 1년 넘게 먼 날짜 — 연도를 추정했거나 요일이 안 맞으면 잘못 읽었을 가능성이 크다. 연도가 적힌 다음 해 학사일정표는 그대로 믿는다
        if (sp.start - ctx).days > 400 and (not sp.year_explicit or sp.weekday_ok is False):
            conf = round(max(0.05, conf - 0.3), 2)
        if deadline:
            flags.append("deadline")
        type_ = "etc"
        for probe in (piece.label, title, head):       # 이름표 → 붙인 이름 → 공지 제목 순으로 유형을 읽는다
            if probe and type_ == "etc":
                type_ = classify_type(probe)
        aud = classify_audience(title, context=post.title).merged(src_aud)
        if not aud.raw and piece.aud_raw:
            aud.raw = piece.aud_raw
        if opt_in and not aud.roles and kind not in ("generic", "none", "deadline_sentence") \
                and not _is_apply_step(f"{piece.label} {piece.raw_label}"):
            aud.roles, aud.raw = ["applicant"], aud.raw or "신청한 사람만"
        act_url, act_label = action_for(type_, aud)
        cand = Candidate(
            title=title, start=sp.start, start_time=sp.start_time, end=sp.end, end_time=sp.end_time,
            type=type_, audience=aud, evidence=[{"field": "start", "quote": piece.quote}], confidence=conf,
            semester=semester_of(f"{title} {head}", sp.start), url=post.url, post_id=post.post_id,
            posted_at=post.posted_at, action_url=act_url, action_label=act_label, flags=flags,
        )
        found.append(_Found(cand, kind, seg.origin, len(found), sp.verified))

    for origin, text in blocks:
        for seg in _split_segments(text, origin, ctx):
            for piece in (_row_pieces(seg, ctx) if seg.cells else _line_pieces(seg, ctx)):
                emit(piece, seg)
    if not found:                               # 제목의 '(~10.14.)' 는 본문·첨부에서 아무것도 못 찾았을 때만 쓴다
        seg = _Seg(nfkc(post.title), "title")
        for piece in _line_pieces(seg, ctx):
            emit(piece, seg)

    out = _dedupe(found)
    if not out and post.image_only:
        ocr_texts = [t for o, t in extra if o == "ocr"]
        read = any(len(re.sub(r"\s", "", t)) >= 40 for t in ocr_texts)
        dated = any(find_spans(ln, ctx) for t in ocr_texts for ln in nfkc(t).splitlines())
        if not (read and not dated):            # 이미지를 읽었는데 날짜가 하나도 없으면 일정이 없는 글이다 — 확인 필요에 올리지 않는다
            out.append(Candidate(
                title=head, start=None, type=classify_type(head),
                audience=classify_audience(head).merged(src_aud), confidence=0.2,
                semester=semester_of(head, ctx), url=post.url, post_id=post.post_id, posted_at=post.posted_at,
                flags=["needs_ocr"],
            ))
    return out


def _dedupe(found: list[_Found]) -> list[Candidate]:
    def better(a: _Found, b: _Found) -> _Found:
        ka = (_ORIGIN_RANK.get(a.origin, 9), -a.cand.confidence, a.order)
        kb = (_ORIGIN_RANK.get(b.origin, 9), -b.cand.confidence, b.order)
        return a if ka <= kb else b

    # 1) 같은 이름·같은 날짜
    by_key: dict[tuple, _Found] = {}
    for f in found:
        key = (normalize_title(f.cand.title), f.cand.start, f.cand.end)
        by_key[key] = better(by_key[key], f) if key in by_key else f
    items = sorted(by_key.values(), key=lambda f: f.order)
    # 2) 같은 날짜·시각에 이름이 겹치는 것 — 표의 '수강신청(1차)' 와 본문 소제목의 '1차 수강신청'
    kept: list[_Found] = []
    for f in items:
        c = f.cand
        twin = next((k for k in kept if (k.cand.start, k.cand.end, k.cand.start_time, k.cand.end_time)
                     == (c.start, c.end, c.start_time, c.end_time) and _same_name(k.cand.title, c.title)), None)
        if twin is None:
            kept.append(f)
        elif better(twin, f) is f:
            kept[kept.index(twin)] = f
    # 3) 첨부·OCR 이 본문과 같은 날짜를 다른 말로 다시 적은 것 — 본문이 '선발자 공고 8.21' 이면 공고문의 '합격자 발표 8.21' 은 같은 일정이다.
    #    첨부의 이름표가 구체적이고 본문 것과 다르면(같은 날의 다른 일정) 남긴다
    when = lambda c: (c.start, c.end, c.start_time, c.end_time)          # noqa: E731
    body_when = {when(f.cand) for f in kept if f.origin == "body"}
    kept = [f for f in kept if f.origin == "body" or when(f.cand) not in body_when or f.kind == "specific"]
    #    첨부의 '신청기간: …' 처럼 이름 없는 줄(이름 = 공지 제목)은 그 글의 일정을 이름표로 따로 읽었으면 버린다 —
    #    공고문 안의 다른 사람용 일정(기업 신청기간 등)일 때가 많다. 그것 하나뿐이면 그 글의 일정이다
    named = any(f.kind in ("specific", "dependent", "heading") for f in kept)
    kept = [f for f in kept if not (f.origin == "attachment" and f.kind == "generic" and named)]
    #    OCR 로 읽었는데 요일로 다 확인되지 않은 날짜(숫자·점이 빠졌을 수 있다)는 다른 일정이 있으면 버린다. 그것뿐이면 확인 필요로 남긴다
    if any(f.origin != "ocr" or f.verified for f in kept):
        kept = [f for f in kept if f.origin != "ocr" or f.verified]
    # 4) 문장에서 읽은 날짜는 이름표 줄에서 읽은 일정의 부연 설명일 때가 많다
    #    문장 조각     — 이름표로 읽은 일정이 하나라도 있는 글이면 버린다 ('조교가 9.18~9.23 자리를 비워 …')
    #    마감 문장·주제 — 이름표로 읽은 일정과 같은 날(같은 기간)이면 버린다 ('조기 복학은 7.1~8.7 까지 신청' = 표의 '조기복학')
    labelled = [f for f in kept if f.kind in _LABELLED]
    lab_when = {(f.cand.start, f.cand.end) for f in labelled}
    lab_start = {f.cand.start for f in labelled}
    out = []
    for f in kept:
        if f.kind == "fragment" and labelled:
            continue
        if f.kind == "deadline_sentence" and (f.cand.start, f.cand.end) in lab_when:
            continue
        if f.kind == "topic" and f.cand.start in lab_start:
            continue
        out.append(f.cand)
    return _collapse_floods(out)


FLOOD_OVER = 5


def _collapse_floods(cands: list[Candidate]) -> list[Candidate]:
    """한 글에서 **같은 이름**의 일정이 여러 날짜로 줄줄이 나오면(행사 시간표·회차별 일정표) 일정 하나로 묶는다 —
    첫날부터 마지막 날까지, 확인 필요로. 같은 이름 열여섯 개가 자동 등록돼 목록을 덮는 것보다 한 건을 사람이 보는 편이 낫다."""
    by_title: dict[str, list[Candidate]] = {}
    for c in cands:
        by_title.setdefault(normalize_title(c.title), []).append(c)
    out: list[Candidate] = []
    done: set[str] = set()
    for c in cands:
        key = normalize_title(c.title)
        group = by_title[key]
        if len(group) <= FLOOD_OVER:
            out.append(c)
            continue
        if key in done:
            continue
        done.add(key)
        first = min(group, key=lambda x: x.start)
        last = max((x.end or x.start) for x in group)
        first.end = last if last > first.start else None
        first.start_time = first.end_time = None
        first.confidence = round(min(first.confidence, 0.70), 2)
        first.flags = sorted({*(f for f in first.flags if f != "deadline"), "collapsed"})
        first.evidence = (first.evidence + [e for x in group[1:3] for e in x.evidence])[:3]
        out.append(first)
    return out
