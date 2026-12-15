"""2026-11-25 보강 — 실제 공지(학사안내 첨부 PDF · 전 학과 게시판 128곳 표본)에서 본 모양으로 추출 규칙·OCR·마감 표시를 시험한다.
형식은 실측 그대로, 내용은 줄였다."""
from datetime import date, datetime

from bachelor import config as C
from bachelor import notify, pipeline, service
from bachelor.classify import classify_audience
from bachelor.extract import clean_label, from_post
from bachelor.register import register, settle_placeholders
from bachelor.sources.base import Post
from bachelor.sources.jnu_board import is_academic

from test_register_notify import P3, cand, one

NOTICE = C.BUILTIN_SOURCES[1]
K2WEB = {"kind": "k2web"}


def post(title, body="", posted="2026-10-20", **kw):
    return Post(post_id=kw.pop("pid", "1"), title=title, url="https://x/1", posted_at=posted,
                writer=kw.pop("writer", "학사과"), body=body, **kw)


def by_title(cands):
    return {c.title: c for c in cands}


def when(c):
    return (c.start, c.start_time, c.end, c.end_time)


# ── 사용자가 본 그 줄: ‘26.11.23.(월) 10:00 ~ 11.27.(금) 17:00 ──────────────

PLAN_PDF = """- 1 -
❑ 주요일정
업무명 기간 내용
개설교과목
수요조사 ‘26.9.2.(수) ~ 9.9.(수) ⦁포털사이트에서 학생 대상 온라인 수요조사
강좌 개설 ‘26.10.21.(수) ~ 10.22.(목) ⦁교과목 개설이 결정된 학과에서 강좌 개설
수강신청(1차) ‘26.11.2.(월) 10:00
 ~ 11.6.(금) 18:00 ⦁인터넷을 이용하여 학생 본인이 수강신청
1차 폐강 ‘26.11.11.(수) ⦁전남대학교 홈페이지 공지사항에 공고
2차 폐강과목
수강정정
‘26.11.19.(목)
10:00~18:00 ⦁2차 폐강과목 수강자에 한해 수강정정
수강료 납부 ‘26.11.23.(월) 10:00
 ~ 11.27.(금) 17:00 ⦁광주은행에 납부(납입고지서/가상계좌)
수업 기간 ‘26.12.28.(월) ~ ’27.1.22.(금) ⦁강좌별로 종강일이 다를 수 있음
개강 후 수강취소 ‘26.12.28.(월) 10:00 ~
’27.1.8.(금) 18:00
⦁수업기간 1/3전(‘27.1.5.)→수강료의 2/3 환불
성적제출 마감 ’27.1.28.(목)까지 ⦁담당교수가 아르샘에 입력
- 3 -
  ❍ 1차 수강신청
    - 기간: ‘26. 11. 2.(월) 10:00 ~ 11. 6.(금) 18:00
    - 방법
      ⦁인터넷을 이용하여 학생 본인이 수강신청
  ❍ 수강료 납부
    - 기간: ‘26.11.23.(월) 10:00 ~ 11.27.(금) 17:00
    - 장소: 광주은행(전 지점)
  ❍ 강의시간표 및 수업계획서 열람방법
    - ‘26. 10. 29.(목) 이후 열람 가능
"""
PLAN_BODY = """2026학년도 동계 계절학기 운영 계획을 다음과 같이 안내합니다.
1. 수업기간: 2026.12.28.(월) ~ 2027.01.22.(금)
2. 주요일정"""


def test_winter_session_plan_pdf():
    p = post("[학사안내]2026학년도 동계 계절학기 운영 계획 안내", PLAN_BODY, images=["https://x/img"])
    t = by_title(from_post(p, NOTICE, extra=[("attachment", PLAN_PDF)]))
    pay = t["동계 계절학기 수강료 납부"]                     # 예전엔 '기간: ‘26.11.23.(월) 10:00 ~' 라는 이름으로 11/27 17:00 하루만 나왔다
    assert when(pay) == (date(2026, 11, 23), "10:00", date(2026, 11, 27), "17:00")
    assert pay.confidence >= C.AUTO_THRESHOLD and pay.type == "tuition" and "year_guessed" not in pay.flags
    # 줄 가운데서 끊긴 기간 · 위 두 줄에 걸친 이름표
    assert when(t["동계 계절학기 수강신청(1차)"]) == (date(2026, 11, 2), "10:00", date(2026, 11, 6), "18:00")
    assert when(t["동계 계절학기 2차 폐강과목 수강정정"]) == (date(2026, 11, 19), "10:00", date(2026, 11, 19), "18:00")
    assert when(t["동계 계절학기 개강 후 수강취소"])[2:] == (date(2027, 1, 8), "18:00")
    # 표의 '수강신청(1차)' 와 소제목 '1차 수강신청' 아래의 '- 기간:' 은 같은 일정 → 하나
    assert sum(1 for k in t if "수강신청" in k and "1차" in k) == 1
    assert sum(1 for k in t if "수강료 납부" in k) == 1
    # 본문의 '수업기간' 과 PDF 의 '수업 기간' 도 하나 (본문 것이 남는다)
    cls = [c for k, c in t.items() if "수업" in k and "기간" in k]
    assert len(cls) == 1 and "attachment" not in cls[0].flags and cls[0].end == date(2027, 1, 22)
    # 교원 일정은 학생에게 해당 없음 · 마감 표시
    assert t["동계 계절학기 성적제출 마감"].audience.roles == ["faculty"] and "deadline" in t["동계 계절학기 성적제출 마감"].flags
    assert all(c.start != date(2027, 1, 5) for c in t.values())          # 참고 줄의 괄호 속 날짜('1/3전(‘27.1.5.)→')
    assert all(c.start != date(2026, 10, 29) for c in t.values())         # '‘26. 10. 29.(목) 이후 열람 가능' — 이름표 없는 줄


def test_letter_spaced_pdf_line():
    pdf = "업 무 명 기 간 내 용\n등 록 금  납 부 ‘26.12.7.(월)10:00~12.8.(화)17:00 ⦁광 주 은 행 에  납 부(납 입 고 지 서/가 상 계 좌)\n" \
          "성 적  인 정 ‘27.1.29.(금)까 지 ⦁수 업 일 수 의  3/4이 상  출 석 자 에  한 해  성 적  인 정"
    p = post("[학사안내]2026학년도 동계 특별학기 운영 계획 안내", "운영 계획을 붙임과 같이 안내합니다.")
    t = by_title(from_post(p, NOTICE, extra=[("attachment", pdf)]))
    assert when(t["동계 특별학기 등록금 납부"]) == (date(2026, 12, 7), "10:00", date(2026, 12, 8), "17:00")


# ── 표: 머리글 · 날짜가 맨 앞 칸 ──────────────────────────────

EXCHANGE = """라. 타 대학 계절학기 운영 내용 (※ 자세한 사항은 붙임 파일 참조)
대학명 | 추천기한(연장) | 선발결과 | 수업기간 | 학점당 수강료 | 비고
부산 대학교 | 2026.11.02.(월 )18:00 | - 발표 : 2026.11.6.(금 ) 이후 예정 - 방법 : 단과대학으로 공문 통보 | 2026.12.24.( 목 ) ~ 2027.1.21.(목 ) | - 이론 과목 : 29,000 원 | ※수강신청 및 수강료 납부기간 :2026.11.9. 10:00 - 11.18. 18:00
4) 교류 학점 인정: 타 대학 교필 이수과목은 전남대 교선으로만 인정함. (붙임2.7.성적인정 방법 참조)"""


def test_table_with_header_row():
    p = post("[학사안내]2026학년도 동계 계절학기 타 대학교(부산대) 교류수학 추천 안내(추천기한 연장)", EXCHANGE, posted="2026-10-22")
    t = by_title(from_post(p, NOTICE))
    # 예전엔 '부산 대학교' 한 건뿐이었다. 대학명 칸의 줄바꿈('부산 대학교')은 공지 제목의 이름('부산대')으로 바꿔 쓴다
    rec = t["동계 계절학기 부산대 추천기한(연장)"]
    assert when(rec)[:2] == (date(2026, 11, 2), "18:00") and "deadline" in rec.flags
    assert t["동계 계절학기 부산대 수업기간"].end == date(2027, 1, 21)
    assert when(t["동계 계절학기 부산대 수강신청 및 수강료 납부"]) == (date(2026, 11, 9), "10:00", date(2026, 11, 18), "18:00")
    assert t["동계 계절학기 부산대 선발결과 발표"].start == date(2026, 11, 6)
    assert all(c.start.month != 2 for c in t.values())                    # '붙임2.7.' 은 날짜가 아니다


def test_exchange_university_name_comes_from_the_post_title():
    # 대학명 칸이 줄임('광주')이거나 띄어 쓴 이름('서울 시립 대학교')이어도 일정 이름에는 공지 제목의 대학 이름이 들어간다
    row = "대학명 | 추천기한 | 선발결과 | 수업기간\n{} | 2026.11.23.(월) 18:00 | - 발표 : 2026.11.27.(금) 이전 | 2026.12.15.(화) ~ 2027.1.6.(수)"
    for univ, cell in (("광주대", "광주"), ("서울시립대", "서울 시립 대학교"), ("동국대 WISE", "동국대 WISE")):
        p = post(f"[학사안내]2026학년도 동계 계절학기 타 대학교({univ}) 교류수학 신청 안내", row.format(cell), posted="2026-11-17")
        assert set(by_title(from_post(p, NOTICE))) == {f"동계 계절학기 {univ} 추천기한", f"동계 계절학기 {univ} 선발결과 발표",
                                                       f"동계 계절학기 {univ} 수업기간"}


CALENDAR = """구분 | 일정 | 비고
2027. 4. 19.(월) ~ 4. 23.(금) | 제1학기 중간고사 | 수업
2027. 6. 10.(목) | 2027. 5. 13.(목) 부처님오신날 보강 | 수업(휴보강)
2027. 8. 6.(금) ~ 8. 13.(금) | 제2학기 수강신청(학년별): 8.6.(4학년), 8.9.(3학년) | 수업(수강신청)"""


def test_department_posted_next_year_calendar():
    # 학과가 올린 다음 해 학사일정표 — 날짜가 맨 앞 칸, 1년 넘게 먼 날짜지만 연도·요일이 맞으면 그대로 믿는다
    p = post("2027학년도 학사일정", CALENDAR, posted="2026-10-30", writer=None)
    t = by_title(from_post(p, K2WEB))
    assert t["제1학기 중간고사"].type == "exam" and t["제1학기 중간고사"].confidence >= C.AUTO_THRESHOLD
    assert t["부처님오신날 보강"].start == date(2027, 6, 10)
    assert when(t["제2학기 수강신청(학년별)"])[::2] == (date(2027, 8, 6), date(2027, 8, 13))


def test_time_in_next_cell_and_row_label():
    body = "구분 | 일자 | 시간 | 대상\n수강신청 테스트 | ‘26.7.30.( 목 ) | 10:00 ~ 12:00 | 학부 전 학년 공통"
    t = by_title(from_post(post("2026학년도 2학기 수강신청 시행 안내", body, posted="2026-07-20", writer=None), K2WEB))
    c = t["수강신청 테스트"]
    assert when(c) == (date(2026, 7, 30), "10:00", date(2026, 7, 30), "12:00") and c.audience.raw == "학부 전 학년 공통"


# ── 소제목 · 문장 ──────────────────────────────────────────

def test_heading_gives_the_name():
    body = """2026학년도 2학기 반도체융합전공 추가 선발을 아래와 같이 실시하오니 해당 일정에 따라 신청하시기 바랍니다.
1. 반도체융합전공 이수 신청
- 신청기간: 2026. 8. 18.(화)
- 선발자 공고: 2026. 8. 21.(금) 학교 홈페이지 공고
2026. 8. 14.
전 남 대 학 교 총 장"""
    hwp = "가. 신청기간: 2026. 8. 18.(화)\n※ 서류심사 : 2026년 8월 19일(수)\n나. 합격자 발표: 2026. 8. 21.(금) 홈페이지 공고"
    p = post("[학사안내]2026학년도 2학기 반도체융합전공 추가 선발 공고", body, posted="2026-08-14")
    t = by_title(from_post(p, NOTICE, extra=[("attachment", hwp)]))
    assert set(t) == {"반도체융합전공 이수 신청", "2학기 반도체융합전공 추가 선발 · 선발자 공고",
                      "2학기 반도체융합전공 추가 선발 · 서류심사"}       # 공고문이 같은 날을 다른 말로 적은 것은 버린다
    assert t["반도체융합전공 이수 신청"].confidence >= C.AUTO_THRESHOLD   # 예전 0.75 (확인 필요)


def test_sibling_numbered_line_does_not_take_the_heading():
    body = "2. 대체교과목 지정원칙\n가. 대체 신청은 학기에 1회 실시함.\n3. 대체교과목 신청 방법: 주관학과 사무실 신청\n" \
           "​ 4. 신청 기한: 2026. 11. 20.(금)까지"
    [c] = from_post(post("[학사안내]2026학년도 동계 계절학기 대체교과목 신청 안내", body, posted="2026-11-13"), NOTICE)
    assert c.title == "동계 계절학기 대체교과목 신청" and "deadline" in c.flags      # 예전 제목 '​ 4. 신청'


def test_heading_directly_above_a_date_line():
    body = "1. 등록금 고지서[붙임1] 다운\n2. 등록금 납부기간\n- 2026년 8월 26일(수)~9월 11일(금) 까지\n3. 납부계좌\n- 광주은행"
    [c] = from_post(post("[[공지]] 2026학년도 2학기 2~3학년 등록금 납부 안내", body, posted="2026-08-25", writer=None), K2WEB)
    assert (c.title, c.start, c.end, c.type) == ("등록금 납부", date(2026, 8, 26), date(2026, 9, 11), "tuition")
    assert c.audience.grades == [2, 3]


def test_deadline_sentence_and_plain_fragment():
    p = post("[학사] 졸업자 및 제적자 중 신입학 학생 학점 인정 신청 공지",
             "학점인정을 희망하는 학생이 있는 경우 신청서 및 관련서류를 2026. 4. 06.(월)까지 학과사무실(323호)로 제출하여 주시기 바랍니다.",
             posted="2026-03-23", writer=None)
    [c] = from_post(p, K2WEB)
    assert c.confidence >= C.AUTO_THRESHOLD and "deadline" in c.flags and c.start == date(2026, 4, 6)      # 예전 0.65
    # 이름표로 읽은 일정이 있는 글의 다른 문장은 부연 설명 — '…제출이 불가합니다' 는 마감 문장이 아니다
    body = "1. 교과구분 정정 신청 기간: 2026. 9. 14.(월) ~ 9. 25.(금)\n" \
           "*** 조교가 9월 18일부터 9월 23일까지 개인사정으로 자리를 비우게 되어 해당 기간에는 제출이 불가합니다. ***"
    [c] = from_post(post("[학사] 2026학년도 2학기 교과구분 정정 안내", body, posted="2026-09-14", writer=None), K2WEB)
    assert c.title == "교과구분 정정 신청"


def test_topic_particle_and_noun_endings():
    body = "분할납부 4회차 등록기간 | 2026. 11. 17.(화) 9:00 ~ 11. 19.(목) 16:00\n" \
           "※ 학자금대출은 11.18.(수) 17:00까지 가능하오니, 대출을 실행하고자 하는 학생은 반드시 기간 안에 실행하시길 바랍니다."
    t = by_title(from_post(post("[학사안내]2026학년도 2학기 재학생 분할납부 4회차 고지서 출력", body, posted="2026-11-09",
                                writer="재무과"), NOTICE))
    loan = t["학자금대출"]                                                 # 예전엔 공지 제목으로 0.50
    assert when(loan)[:2] == (date(2026, 11, 18), "17:00") and "deadline" in loan.flags and loan.confidence >= C.AUTO_THRESHOLD
    # '평가'·'전과'·'강의' 로 끝나는 이름은 조사로 끝난 문장 조각이 아니다
    [c] = from_post(post("2026학년도 2학기 수업 운영 안내", "중간 수업평가: 2026. 10. 19.(월) ~ 10. 30.(금)", writer=None), K2WEB)
    assert c.title == "중간 수업평가" and "fragment" not in c.flags
    assert clean_label("나. 일자 및 장소") == "" and clean_label("수업 기간") == "수업 기간" and clean_label("♥ 제출 일시") == "제출 일시"


def test_weekday_mismatch_and_year_typo_go_to_review():
    body = "○ 1차 수강신청: 2026. 11. 2.(수) 10:00 ~ 11. 6.(금) 18:00까지"       # 11/2 는 월요일 — 공지의 오타
    [c] = from_post(post("[학사안내]2026학년도 동계 계절학기 전남대학교 교류수학 안내", body, posted="2026-10-13"), NOTICE)
    assert c.confidence < C.AUTO_THRESHOLD and "weekday_mismatch" in c.flags
    row = "지원서 접수 | 2025. 1. 6.(화) ~ 2025. 1. 9.(금) | 지원자 → 단과대학 행정실"
    [c] = from_post(post("[학사] (1/5~1/9) 2026학년도 1학기 학·석사학위연계과정 진학예정자 모집", row, posted="2025-12-23",
                         writer=None), K2WEB)
    assert (c.start, c.end) == (date(2026, 1, 6), date(2026, 1, 9))           # 예전엔 2025-01-06 로 자동 등록(이미 지난 날)
    assert c.confidence < C.AUTO_THRESHOLD and "year_fixed" in c.flags


def test_not_schedules():
    body = """1. 관련: 한국장학재단 국가장학실-4991(2026.11.17.)
가. 대상: 2026. 8. 31. 까지 휴학 만료인 자
※ 단 , ‘21.2.9. 시행일 당시 교원양성과정을 이수중인 사람은 제외
나. 신청기간: '26. 11. 24.(화) 09:00 ~ '27. 1. 7.(목) 18:00
2026. 11. 20.
전남대학교 학생과"""
    cands = from_post(post("2027학년도 1학기 휴학 연장 신청 안내", body, posted="2026-11-20", writer=None), K2WEB)
    assert [c.start for c in cands] == [date(2026, 11, 24)]                   # 근거 문서 · 자격 조건 · 5년 전 날짜 · 서명은 아니다
    # 고친 날짜는 일정이 아니다
    assert from_post(post("★ [필독] (24.1.25.자 변경) 건축학부 전공별 교과목 이수 주의사항 ★", "내용 없음", posted="2023-08-07",
                          writer=None), K2WEB) == []


def test_flood_of_same_named_dates_collapses():
    rows = "\n".join(f"- 일시: 2026. 12. {d}.({w}) 11:30 ~ 13:30" for d, w in
                     ((1, "화"), (2, "수"), (3, "목"), (4, "금"), (7, "월"), (8, "화"), (9, "수")))
    [c] = from_post(post("2026학년도 2학기 전공 진입 설명회 안내", rows, posted="2026-11-20", writer=None), K2WEB)
    assert (c.start, c.end) == (date(2026, 12, 1), date(2026, 12, 9)) and "collapsed" in c.flags
    assert c.confidence < C.AUTO_THRESHOLD


# ── OCR ────────────────────────────────────────────────────

def test_ocr_text_is_read_only_when_verifiable():
    p = post("[학사안내]2026학년도 2학기 창업휴학 신청 안내", "", posted="2026-08-04", image_only=True)
    ocr = "창업휴학 신청 안내\n》 미등록 참업享학신청 기간 2026.8.4.(화) ~ 8.12 (수)\n》 등록 참업휴학신청 기간 2026.8.18.(화) ~ 10.14.(수)\n" \
          "환불금액\n수강료의 2/3 환물\n~ 27.1.5(화) 1800\n문의 2끄6. 9. 21"
    t = by_title(from_post(p, NOTICE, extra=[("ocr", ocr)]))
    # 이름표가 깨져 읽혔으면 공지 제목 + 구분만 쓴다 · 다른 줄의 이름표는 붙이지 않는다('수강료의 2/3 환물' ≠ '~ 27.1.5')
    assert set(t) == {"2학기 창업휴학 신청 (미등록)", "2학기 창업휴학 신청 (등록)"}
    c = t["2학기 창업휴학 신청 (등록)"]
    assert (c.start, c.end) == (date(2026, 8, 18), date(2026, 10, 14)) and "ocr" in c.flags
    assert c.confidence >= C.AUTO_THRESHOLD                                    # 날짜마다 요일이 맞는다
    # 요일이 한쪽만 확인된 기간은 확인 필요
    [c] = from_post(p, NOTICE, extra=[("ocr", "제2학기 최종 등록 안내 입니다\n• 일반휴학 : 2026. 10. 1(목) ~ 10. 2. 까지 신청")])
    assert c.confidence == 0.70 and "needs_ocr" not in c.flags


def test_image_only_placeholder():
    p = post("[학사안내]2026학년도 동계 계절학기 수강료 납부 안내", "", posted="2026-11-23", image_only=True)
    [c] = from_post(p, NOTICE)                                                 # OCR 이 없는 컴퓨터 — 예전처럼 '날짜 미확인'
    assert c.start is None and "needs_ocr" in c.flags
    garbled = "수강료 납부 안내 입니다 납부 대상자는 확인하시기 바랍니다\n11. 2爻(剴 1圃 - 11 27.(금) 17m\n~ 12-11 (금) 1800"
    [c] = from_post(p, NOTICE, extra=[("ocr", garbled)])                       # 읽었지만 날짜를 믿을 수 없다 → 그대로 '날짜 미확인'
    assert c.start is None
    listing = "2026학년도 졸업논문 실험실 배정 현황 입니다 환경 실험실 홍길동 수질 실험실 김철수 대기 실험실 이영희"
    assert from_post(p, NOTICE, extra=[("ocr", listing)]) == []                # 읽어 보니 일정이 없는 글 → 확인 필요에 올리지 않는다


class FakeHttp:
    def __init__(self, files):
        self.files, self.got = files, []

    def download(self, url, max_mb=10):
        self.got.append(url)
        return self.files.get(url)


class FakeOcr:
    def __init__(self, texts):
        self.texts, self.calls = texts, 0

    def image_texts(self, datas):
        self.calls += 1
        return self.texts[:len(datas)]


def test_read_post_reads_attachment_then_ocr(monkeypatch):
    monkeypatch.setattr(pipeline, "_pdf_text", lambda data: data.decode("utf-8"))
    http = FakeHttp({"https://x/a.pdf": "❍ 신청기간: 2026. 9. 22.(화) 09:00 ~ 9. 23.(수) 17:00".encode(), "https://x/img1": b"png"})
    ocr = FakeOcr(["- 수강신청 기간: 2026. 11. 12.(목) 10:00 ~ 11. 13.(금) 18:00 (2일간]"])
    # 붙임 공고문에 날짜가 있으면 OCR 까지 가지 않는다. 서식·설명서는 받지 않는다
    p = post("[학사안내]2026학년도 2학기 수강취소 안내", "", posted="2026-09-11", image_only=True, images=["https://x/img1"],
             attachments=[{"name": "2. 수강취소 프로그램 사용설명서.pdf", "url": "https://x/b.pdf"},
                          {"name": "1. 2026학년도 2학기 수강취소 안내.pdf", "url": "https://x/a.pdf"}])
    cands, extra = pipeline.read_post(p, NOTICE, http, ocr)
    assert [o for o, _ in extra] == ["attachment"] and http.got == ["https://x/a.pdf"] and ocr.calls == 0
    assert cands[0].confidence >= C.AUTO_THRESHOLD and "attachment" in cands[0].flags      # 예전 0.75
    # 첨부가 없고 본문이 이미지뿐이면 OCR
    p = post("[학사안내]2026학년도 동계 계절학기 1차 폐강 교과목 공고", "", posted="2026-11-10", image_only=True,
             images=["https://x/img1"])
    cands, extra = pipeline.read_post(p, NOTICE, http, ocr)
    assert [o for o, _ in extra] == ["ocr"] and cands[0].title == "동계 계절학기 수강신청" and "ocr" in cands[0].flags
    assert cands[0].confidence >= C.AUTO_THRESHOLD
    # OCR 엔진이 없으면 예전처럼 날짜 미확인
    cands, _ = pipeline.read_post(p, NOTICE, http, None)
    assert cands[0].start is None and "needs_ocr" in cands[0].flags


# ── 학사 글 고르기 · 대상 ───────────────────────────────────

def test_title_filter_2026_11():
    for t in ("2026학년도 2학기 대체교과목 신청 안내(*18학번까지는 필수 확인)", "★중요★ 2026학년도 2학기 교과목 분반 운영 계획",
              "2026학년도 2학기 학부 재입학 실시 안내", "[공지]남호정교수님 9월 21일~9월 23일 휴강 안내",
              "[학사] 19~22학번 '주제탐구세미나3' 미이수자 안내", "2026학년도 전기(2027년 2월) 졸업예정자 전공영역 졸업기준(공모전) 제출"):
        assert is_academic(t, None), t
    for t in ("국제학생증 ISIC 무료발급 행사 안내 (~11.15까지)", "2027학년도 1학기 국가장학금 1차 신청 안내 (지방 국립대학 신입생 등록금 전액 지원)",
              "여수캠퍼스 학생·교직원식당 식단가 인상 안내", "대학원생 정기주차권 등록 안내", "[홍보] 재학생 TOEIC 정기시험 응시료 할인 안내",
              "[공지] 중간고사 시험기간 302호, 402호 강의실 열람 공지", "2026학년도 졸업생 진로잡담 브런치 홍보 포스터",
              "[학사안내] 2026학년도 해외 파견 프로그램 설명회"):
        assert not is_academic(t, None), t


def test_grades_and_year_is_not_a_grade():
    assert classify_audience("2026학년도 입학식").grades == [1]                  # '2026학년도' 의 '6학년' 이 아니다
    assert classify_audience("2026학년도 전기 학위수여식").grades == [4]
    assert classify_audience("제2학기 6년제 1·2학년 기말시험").grades == [1, 2]
    assert classify_audience("2~4학년 수강신청").grades == [2, 3, 4]


# ── 등록: 이름이 바뀌어도 사용자 값은 남는다 ─────────────────────

def test_rename_keeps_user_status(db):
    # 예전 규칙이 만든 이름(시작일만 맞음)을 사용자가 숨겼다 → 새 규칙으로 다시 읽어 이름·끝이 바뀌어도 숨김이 유지된다
    register(db, "jnu_notice", [cand("개강 전 취소 ‘26.", date(2026, 12, 10), conf=0.7, post="70751", st="10:00")], post_id="70751")
    old = one(db, "개강 전 취소 ‘26.")
    service.update_event(db, old["id"], {"status": "hidden", "memo": "필요 없음"})
    st = register(db, "jnu_notice", [cand("동계 계절학기 개강 전 수강취소", date(2026, 12, 10), date(2026, 12, 11), post="70751",
                                          st="10:00", et="18:00")], post_id="70751")
    assert st == {"new": 0, "changed": 0, "same": 1, "removed": 0}
    e = one(db, "동계 계절학기 개강 전 수강취소")
    assert e["id"] == old["id"] and e["status"] == "hidden" and e["memo"] == "필요 없음"
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM notifications WHERE kind = 'change'").fetchone()[0] == 0   # 규칙이 바뀐 것이지 원문이 바뀐 것이 아니다


def test_exchange_notice_names_and_applicant_only_rows():
    hwp = "◎ 학점교류생 온라인 등록기간 : 2026.10.30.(금) 10:00 ~ 11.06.(금) 23:59\n" \
          "◎ 수강료 납부 : 2026.12.01.(화) ~ 12.02.(수) 09:00 ~ 16:00 (평일 중 은행 근무시간 내)"
    body = "대학명 | 추천기한 | 선발결과 | 수업기간 | 비고\n" \
           "한양대 | 2026.10.28.(수) 18:00 | - 발표 : 2026.11.6.(금) 예정 | 2026.12.21.(월) ~ 2027.1.15.(금) | ※붙임 문서 참조"
    p = post("[학사안내]2026학년도 동계 계절학기 타 대학교(한양대) 교류수학 추천 안내", body, posted="2026-10-21")
    t = by_title(from_post(p, NOTICE, extra=[("attachment", hwp)]))
    # 신청 단계(추천기한)는 누구에게나 보이고, 그 대학의 수업기간·수강료 납부는 신청한 사람만의 일정이다
    assert t["동계 계절학기 한양대 추천기한"].audience.roles is None and "deadline" in t["동계 계절학기 한양대 추천기한"].flags
    assert t["동계 계절학기 한양대 수업기간"].audience.roles == ["applicant"]
    pay = t["동계 계절학기 한양대 수강료 납부"]                # 예전 이름 '수강료 납부' — 우리 학교 납부로 읽혔다
    assert when(pay) == (date(2026, 12, 1), "09:00", date(2026, 12, 2), "16:00") and pay.audience.roles == ["applicant"]
    from bachelor.audience import applies_to_me
    assert applies_to_me(pay.audience, P3) is None                 # 판단하지 않는다 → 캘린더에 자동으로 넣지 않는다


def test_loose_merge_needs_a_short_remainder(db):
    register(db, "jnu_calendar", [cand("동계 계절학기", date(2026, 12, 28), date(2027, 1, 22), type_="vacation")],
             snapshot_since=date(2026, 1, 1))
    register(db, "jnu_notice", [
        cand("동계 계절학기 수업기간", date(2026, 12, 28), date(2027, 1, 22), type_="vacation", post="70751"),
        cand("동계 계절학기 개강 후 수강취소", date(2026, 12, 28), date(2027, 1, 8), type_="vacation", post="70751",
             st="10:00", et="18:00")], post_id="70751")
    got = {e["title"]: e for e in service.list_events(db, P3)}
    assert set(got) == {"동계 계절학기", "동계 계절학기 개강 후 수강취소"}        # 수업기간은 합치고 수강취소는 따로
    assert got["동계 계절학기"]["start"] == "2026-12-28" and len(got["동계 계절학기"]["sources"]) == 2


def test_old_placeholder_moves_to_known_event(db):
    # 예전 판이 따로 만들어 둔 '날짜 미확인' 카드 — 다시 읽을 때 날짜를 아는 같은 일정으로 옮긴다
    ph = cand("동계 계절학기 수강료 납부", None, conf=0.2, post="71067")
    ph.posted_at, ph.flags = "2026-11-23", ["needs_ocr"]
    register(db, "jnu_notice", [ph], post_id="71067")
    assert service.review_count(service.list_events(db, P3), date(2026, 11, 25)) == 1
    register(db, "jnu_notice", [cand("동계 계절학기 수강료 납부", date(2026, 11, 23), date(2026, 11, 27), post="70751")], post_id="70751")
    register(db, "jnu_notice", [ph], post_id="71067")
    events = service.list_events(db, P3)
    assert len(events) == 1 and len(events[0]["sources"]) == 2 and service.review_count(events, date(2026, 11, 25)) == 0
    assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1


def test_placeholder_settles_after_the_whole_run(db):
    # 글은 새것부터 읽는다 — 이미지 공지(새 글)가 먼저, 날짜가 적힌 공고문(옛 글)이 나중이다. 바뀌지 않은 글은 다시 읽지 않으므로
    # 수집 끝에 한 번 더 맞춰 보지 않으면 '날짜 미확인' 카드가 계속 남는다
    ph = cand("동계 계절학기 수강료 납부", None, conf=0.2, post="71067")
    ph.posted_at, ph.flags = "2026-11-23", ["needs_ocr"]
    register(db, "jnu_notice", [ph], post_id="71067")
    register(db, "jnu_notice", [cand("동계 계절학기 수강료 납부", date(2026, 11, 23), date(2026, 11, 27), post="70751")], post_id="70751")
    assert len(service.list_events(db, P3)) == 2
    assert settle_placeholders(db) == 1
    events = service.list_events(db, P3)
    assert len(events) == 1 and len(events[0]["sources"]) == 2 and not events[0]["needsOcr"]
    assert settle_placeholders(db) == 0
    # 사용자가 손댄 카드(메모)는 옮기지 않는다
    ph2 = cand("2학기 일반휴학 신청", None, conf=0.2, post="80001")
    ph2.posted_at, ph2.flags = "2026-11-23", ["needs_ocr"]
    register(db, "jnu_notice", [ph2], post_id="80001")
    service.update_event(db, one(db, "2학기 일반휴학 신청")["id"], {"memo": "학과 사무실에 물어봄"})
    register(db, "jnu_notice", [cand("2학기 일반휴학 신청", date(2026, 12, 1), post="80002")], post_id="80002")
    assert settle_placeholders(db) == 0 and len(service.list_events(db, P3)) == 3


def test_placeholder_joins_known_event(db):
    register(db, "jnu_notice", [cand("동계 계절학기 수강료 납부", date(2026, 11, 23), date(2026, 11, 27), post="70751")], post_id="70751")
    ph = cand("동계 계절학기 수강료 납부", None, conf=0.2, post="71067")
    ph.posted_at, ph.flags = "2026-11-23", ["needs_ocr"]
    register(db, "jnu_notice", [ph], post_id="71067")
    events = service.list_events(db, P3)
    assert len(events) == 1 and events[0]["status"] == "auto" and not events[0]["needsOcr"]
    assert len(events[0]["sources"]) == 2                                      # 같은 일정의 출처 둘 — '날짜 미확인' 카드가 따로 생기지 않는다


# ── 마감만 있는 일정 ────────────────────────────────────────

def test_deadline_only_event(db):
    c = cand("동계 계절학기 대체교과목 신청", date(2026, 11, 20), post="70991", type_="course_reg", st="18:00")
    c.flags = ["deadline"]
    register(db, "jnu_notice", [c], post_id="70991")
    db.execute("INSERT INTO posts(source_key, post_id, title) VALUES ('jnu_notice', '70991', '[학사안내]2026학년도 동계 계절학기 대체교과목 신청 안내')")
    e = one(db, "동계 계절학기 대체교과목 신청")
    assert e["deadlineOnly"] is True and e["start"] == "2026-11-20T18:00" and e["end"] is None
    assert e["sources"][0]["title"].startswith("[학사안내]")                   # 어느 공지에서 왔는지
    [ev] = service.calendar_events(db, P3)
    assert ev["title"] == "동계 계절학기 대체교과목 신청 마감" and ev["extendedProps"]["marker"] == "end"
    db.execute("UPDATE events SET first_seen = '2026-11-10T00:00:00'")
    assert notify.deliver_due(db, P3, datetime(2026, 11, 20, 17, 40)) == 4
    titles = sorted(r["title"] for r in db.execute("SELECT title FROM notifications"))
    assert titles == ["30분 후 마감 · 동계 계절학기 대체교과목 신청", "마감 D-1 · 동계 계절학기 대체교과목 신청",
                      "마감 D-3 · 동계 계절학기 대체교과목 신청", "마감 D-7 · 동계 계절학기 대체교과목 신청"]
    assert "~ 11/20 18:00" in db.execute("SELECT body FROM notifications LIMIT 1").fetchone()[0]


def test_user_can_switch_between_deadline_and_period(db):
    register(db, "jnu_notice", [cand("복수전공 신청", date(2026, 11, 28), conf=0.62, post="1")], post_id="1")
    e = one(db, "복수전공 신청")
    assert e["deadlineOnly"] is False
    # 확인 필요 카드에서 시작을 비우고 끝만 넣어 승인 → 마감만 있는 일정 (api.py 가 이렇게 넘긴다)
    service.update_event(db, e["id"], {"status": "approved", "dates": {
        "start_date": "2026-11-28", "start_time": None, "end_date": None, "end_time": None, "deadline": True}})
    e = one(db, "복수전공 신청")
    assert e["deadlineOnly"] is True and e["status"] == "approved" and e["start"] == "2026-11-28"
    # 시작을 넣어 다시 승인하면 기간
    service.update_event(db, e["id"], {"status": "approved", "dates": {
        "start_date": "2026-11-23", "start_time": None, "end_date": "2026-11-28", "end_time": None}})
    e = one(db, "복수전공 신청")
    assert e["deadlineOnly"] is False and e["end"] == "2026-11-29"
