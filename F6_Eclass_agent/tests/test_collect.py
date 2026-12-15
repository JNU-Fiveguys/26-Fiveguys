"""수집기 해석 규칙 — 날짜 · 캘린더 · 퀴즈 마감 · 병합 · 네트워크 오류 판정 (e클래스에 접속하지 않는다)."""
from datetime import date

from bs4 import BeautifulSoup

from eclass import collect

TODAY = date(2026, 9, 28)


def test_parse_kdate_variants():
    assert collect.parse_kdate("2026년 9월 15일(화요일), 23:59", TODAY) == "2026-09-15 23:59"
    assert collect.parse_kdate("2026년 9월 15일 오후 11:59", TODAY) == "2026-09-15 23:59"
    assert collect.parse_kdate("2026년 9월 15일 오전 12:30", TODAY) == "2026-09-15 00:30"
    assert collect.parse_kdate("내일, 09:00", TODAY) == "2026-09-29 09:00"
    assert collect.parse_kdate("2026-09-16 16:00", TODAY) == "2026-09-16 16:00"
    assert collect.parse_kdate("2026-10-5 00:00", TODAY) == "2026-10-05 00:00"      # 과제 화면 실측 (0 을 안 붙인다)
    assert collect.parse_kdate("알 수 없음", TODAY) == "알 수 없음"


def test_parse_kdate_other_languages():
    """과목이 언어를 정해 두면 그 언어로 온다 — 2026-12-03 일·중·영 화면 실측 모양."""
    assert collect.parse_kdate("2026年 12月 2日(水曜日) 16:00", TODAY) == "2026-12-02 16:00"
    assert collect.parse_kdate("2026年12月2日 星期三 16:00", TODAY) == "2026-12-02 16:00"
    assert collect.parse_kdate("2026年 12月 7日 , 00:00", TODAY) == "2026-12-07 00:00"
    assert collect.parse_kdate("Monday, 7 December 2026, 11:59 PM", TODAY) == "2026-12-07 23:59"
    assert collect.parse_kdate("December 7, 2026, 12:30 AM", TODAY) == "2026-12-07 00:30"
    assert collect.parse_kdate("Tomorrow, 09:00", TODAY) == "2026-09-29 09:00"
    # 캘린더는 해를 빼고 적기도 한다 → 오늘에서 가까운 해
    assert collect.parse_kdate("Monday, 30 November, 00:00", TODAY) == "2026-11-30 00:00"
    assert collect.parse_kdate("11月30日 星期一, 00:00", TODAY) == "2026-11-30 00:00"
    assert collect.parse_kdate("Friday, 8 January , 11:59", date(2026, 12, 20)) == "2027-01-08 11:59"


CAL = """
<div class="event"><h3 class="referer"><a href="https://sel.jnu.ac.kr/mod/vod/view.php?id=1500001">4주차 강의</a></h3>
  <img class="icon" title="동영상" src="x.png"><div class="course"><a href="#">컴퓨터그래픽스[2] (CIS3020)</a></div>
  <div class="date">2026년 9월 21일(월요일), 00:00 » 2026년 10월 4일(일요일), 23:59</div></div>
<div class="event"><h3 class="referer"><a href="https://sel.jnu.ac.kr/mod/quiz/view.php?id=1500002">퀴즈 2회</a></h3>
  <img class="icon" title="퀴즈" src="x.png"><div class="course"><a href="#">컴퓨터네트워크[1] (ECE3026)</a></div>
  <div class="date">내일, 23:59</div></div>
"""


def test_parse_calendar():
    ev = collect.parse_calendar(BeautifulSoup(CAL, "html.parser"), TODAY)
    assert [(e["cmid"], e["mod"], e["type"]) for e in ev] == [("1500001", "vod", "동영상"), ("1500002", "quiz", "퀴즈")]
    assert (ev[0]["start"], ev[0]["end"]) == ("2026-09-21 00:00", "2026-10-04 23:59")
    assert (ev[1]["start"], ev[1]["end"]) == ("", "2026-09-29 23:59")


def test_quiz_close_reads_only_close_time():
    html = """<div class="quizinfo"><p>응시 가능 횟수: 1</p><p>시작 일시: 2026년 9월 25일(금요일), 09:00</p>
              <p>이 퀴즈는 2026년 10월 2일(금요일), 23:59에 종료됩니다.</p><p>제한 시간: 30 분</p></div>"""
    assert collect.quiz_close(BeautifulSoup(html, "html.parser"), TODAY) == "2026-10-02 23:59"
    html2 = '<div class="quizinfo"><p>종료 일시: 2026-10-05 18:00</p></div>'
    assert collect.quiz_close(BeautifulSoup(html2, "html.parser"), TODAY) == "2026-10-05 18:00"
    assert collect.quiz_close(BeautifulSoup('<div class="quizinfo"><p>시간 제한 없음</p></div>', "html.parser"), TODAY) == ""
    # 과목이 언어를 정해 둔 퀴즈
    en = '<div class="quizinfo"><p>This quiz will close on Friday, 2 October 2026, 11:59 PM</p></div>'
    assert collect.quiz_close(BeautifulSoup(en, "html.parser"), TODAY) == "2026-10-02 23:59"
    ja = '<div class="quizinfo"><p>この小テストは 2026年 10月 2日(金曜日) 23:59 に終了します。</p></div>'
    assert collect.quiz_close(BeautifulSoup(ja, "html.parser"), TODAY) == "2026-10-02 23:59"


def test_assignment_status_table():
    html = """<table class="generaltable"><tr><th>제출 여부</th><td>제출 완료</td></tr>
              <tr><th>종료 일시</th><td>2026년 9월 16일(수요일), 16:00</td></tr><tr><th>x</th><td>___y___</td></tr></table>"""
    st = collect.parse_assignment_status(BeautifulSoup(html, "html.parser"))
    assert st == {"제출 여부": "제출 완료", "종료 일시": "2026년 9월 16일(수요일), 16:00"}


def test_merge_deadlines_prefers_assignment_page():
    a = {"url": "https://sel.jnu.ac.kr/mod/assign/view.php?id=7", "due": "2026-10-03 23:59", "course": "과목", "course_id": "1",
         "name": "과제", "cmid": "7", "submitted": "제출 완료"}
    ev = {"url": a["url"], "end": "2026-10-01 23:59", "start": "", "course": "과목", "type": "과제", "name": "과제", "cmid": "7"}
    q = {"url": "https://sel.jnu.ac.kr/mod/quiz/view.php?id=8", "due": "2026-10-02 23:59", "course": "과목", "course_id": "1",
         "name": "퀴즈", "cmid": "8"}
    items = collect.merge_deadlines([ev], [a], [q, {**q, "cmid": "9", "url": "u9", "due": ""}], [{"name": "과목", "id": "1"}])
    assert [(i["cmid"], i["due"], i["source"], i["status"]) for i in items] == [
        ("8", "2026-10-02 23:59", "quiz", ""), ("7", "2026-10-03 23:59", "calendar", "제출 완료")]


def test_calendar_short_course_name_resolves():
    """캘린더는 과목을 '소프트웨어공학론' 처럼 줄여 적는다 (2026-09-30 실측) → 정식 이름·id 로."""
    courses = [{"id": "74261", "name": "소프트웨어공학론[1] (CIS3030)"}, {"id": "74245", "name": "운영체제[2] (CIS2001)"}]
    assert collect.resolve_course("소프트웨어공학론", courses)["id"] == "74261"
    assert collect.resolve_course("운영체제[2] (CIS2001)", courses)["id"] == "74245"
    assert collect.resolve_course("없는 과목", courses) is None
    ev = {"url": "https://sel.jnu.ac.kr/mod/vod/view.php?id=9", "end": "2026-10-01 23:59", "start": "", "course": "운영체제",
          "type": "동영상", "name": "강의", "cmid": "9"}
    (item,) = collect.merge_deadlines([ev], [], [], courses)
    assert (item["course"], item["course_id"]) == ("운영체제[2] (CIS2001)", "74245")


def test_network_error_detection():
    assert collect.is_network_error(Exception("Error: getaddrinfo ENOTFOUND sel.jnu.ac.kr"))
    assert collect.is_network_error(Exception("net::ERR_INTERNET_DISCONNECTED"))
    assert collect.is_network_error(collect.NetworkError("x"))
    assert not collect.is_network_error(ValueError("형식 오류"))
    assert collect.cmid_of("https://sel.jnu.ac.kr/mod/assign/view.php?id=1461455") == "1461455"


# ---------------------------------------------------------------- 동영상 (2026-10-02 실측 모양을 줄인 것 — 개인정보 없음)

COURSE_VOD = """
<li class="activity vod modtype_vod" id="module-1445823"><div class="activityinstance">
  <a href="https://sel.jnu.ac.kr/mod/vod/view.php?id=1445823" onclick="window.open('...viewer.php?id=1445823')">
  <img alt="동영상" class="activityicon" src="x"/><span class="instancename">수업 동영상 (Orientation - 9월 15일까지)</span></a>
  <span class="displayoptions"><span class="text-ubstrap"> 2026-09-01 00:00:00 ~ 2026-09-15 23:59:00</span><span class="text-info">, 13:40</span></span>
</div></li>
<li class="activity vod modtype_vod" id="module-1445825"><div class="activityinstance">
  <a href="https://sel.jnu.ac.kr/mod/vod/view.php?id=1445825"><span class="instancename">동영상 강의 (9월 8일 수업_9월 14일까지) </span></a>
  <span class="displayoptions"><span class="text-ubstrap"> 2026-09-01 00:00:00 ~ 2026-09-14 23:59:00 (지각 : 2026-09-21 23:59:00)</span><span class="text-info">, 56:13</span></span>
</div></li>
"""

PROGRESS = """
<table class="table table-bordered"><tr><th>학번</th><td>(읽지 않는다)</td></tr></table>
<table class="table table-bordered user_progress">
<tr><th>주</th><th>강의 자료</th><th>콘텐츠 길이</th><th>출석인정 요구시간</th><th>최대 학습위치</th><th>진도율</th></tr>
<tr><td class="vmiddle text-center"><div class="sectiontitle">1</div></td><td class="text-left"><img src="x"/> 수업 동영상 (Orientation - 9월 15일까지)</td>
<td class="text-center">13:40</td><td class="text-center">12:17</td><td class="text-center">13:40<br/><button>상세보기 (3)</button></td><td class="text-center">100%</td></tr>
<tr><td class="vmiddle text-center" rowspan="2"><div class="sectiontitle">2</div></td><td class="text-left"><img src="x"/> 동영상 강의 (9월 8일 수업_9월 14일까지) </td>
<td class="text-center">56:13</td><td class="text-center">50:35</td><td class="text-center">20:00<br/><button>상세보기 (1)</button></td><td class="text-center">36%</td>
<tr><td class="text-left"><img src="x"/> 9월 10일 동영상 수업 (9월 14일까지)</td><td class="text-center">47:29</td><td class="text-center">42:44</td>
<td class="text-center">47:29</td><td class="text-center">90%</td></tr></tr>
</table>
"""


def test_vod_period_takes_attendance_deadline_only():
    soup = BeautifulSoup(COURSE_VOD, "html.parser")
    acts = {}
    for li in soup.select("li.modtype_vod"):
        acts[li["id"]] = collect.vod_period(collect.text_of(li.select_one(".displayoptions")))
    assert acts["module-1445823"] == {"vodStart": "2026-09-01 00:00", "vodEnd": "2026-09-15 23:59", "length": "13:40"}
    assert acts["module-1445825"]["vodEnd"] == "2026-09-14 23:59"          # 지각 기간은 마감으로 쓰지 않는다
    assert acts["module-1445825"]["length"] == "56:13"


def test_vod_progress_watched_rule():
    rows = collect.parse_vod_progress(BeautifulSoup(PROGRESS, "html.parser"))
    p = {r["name"]: r for r in rows}
    assert list(p) == ["수업 동영상 (Orientation - 9월 15일까지)", "동영상 강의 (9월 8일 수업_9월 14일까지)", "9월 10일 동영상 수업 (9월 14일까지)"]
    assert p["수업 동영상 (Orientation - 9월 15일까지)"]["watched"] is True
    row = p["동영상 강의 (9월 8일 수업_9월 14일까지)"]
    assert {k: row[k] for k in ("name", "length", "required", "progress", "watched")} == {
        "name": "동영상 강의 (9월 8일 수업_9월 14일까지)", "length": "56:13", "required": "50:35", "progress": 36.0, "watched": False}
    assert p["9월 10일 동영상 수업 (9월 14일까지)"]["watched"] is True     # 요구시간 42:44/47:29 = 89.99% → 90% 면 인정
    # 주 칸은 rowspan 으로 묶인 다음 줄에 없다 → 앞 줄의 주
    assert [r["section"] for r in rows] == [1, 2, 2]


def _progress_table(rows: list[tuple[str, str, str, str]], heads=("주", "강의 자료", "콘텐츠 길이", "출석인정 요구시간",
                                                                  "최대 학습위치", "진도율")) -> BeautifulSoup:
    trs = "".join(f'<tr><td class="vmiddle text-center">{i + 1}</td><td class="text-left">{n}</td><td>{ln}</td><td>{rq}</td>'
                  f'<td>{ln}</td><td>{pg}</td></tr>' for i, (n, ln, rq, pg) in enumerate(rows))
    th = "".join(f"<th>{h}</th>" for h in heads)
    return BeautifulSoup(f'<table class="user_progress"><tr>{th}</tr>{trs}</table>', "html.parser")


def test_vod_progress_same_name_each_week_matches_in_order():
    """주차마다 '강의 동영상' 처럼 같은 이름 — 예전엔 첫 주 진도율을 모든 주에 썼다 (본 동영상이 미시청으로 보임)."""
    rows = collect.parse_vod_progress(_progress_table([("강의 동영상", "10:00", "09:00", "20%"),
                                                       ("강의 동영상", "10:00", "09:00", "100%")]))
    vods = [{"cmid": "11", "name": "강의 동영상"}, {"cmid": "12", "name": "강의 동영상"}]
    m = collect.match_vod_progress(vods, rows)
    assert (m["11"]["watched"], m["12"]["watched"]) == (False, True)


def test_vod_progress_shortened_or_respaced_name():
    rows = collect.parse_vod_progress(_progress_table([("3주차 운영체제 프로세스 스케줄링 (1)...", "30:00", "27:00", "100%"),
                                                       ("4주차  동기화", "30:00", "27:00", "95%")]))
    vods = [{"cmid": "1", "name": "3주차 운영체제 프로세스 스케줄링 (1) 다중 큐와 우선순위"}, {"cmid": "2", "name": "4주차 동기화"}]
    m = collect.match_vod_progress(vods, rows)
    assert m["1"]["watched"] and m["2"]["watched"]


def test_vod_progress_columns_by_header_and_attendance_mark():
    """칸 순서가 달라도 머리글로 찾고, 출석(O/X) 칸이 있으면 그것을 믿는다."""
    soup = BeautifulSoup('<table class="user_progress"><tr><th>강의 자료</th><th>출석인정 요구시간</th><th>콘텐츠 길이</th>'
                         '<th>진도율</th><th>출석</th></tr>'
                         '<tr><td class="text-left">1강</td><td>45:00</td><td>50:00</td><td>89%</td><td>O</td></tr>'
                         '<tr><td class="text-left">2강</td><td>45:00</td><td>50:00</td><td>40%</td><td>X</td></tr></table>',
                         "html.parser")
    rows = collect.parse_vod_progress(soup)
    assert [(r["length"], r["required"], r["progress"], r["watched"]) for r in rows] == [
        ("50:00", "45:00", 89.0, True), ("50:00", "45:00", 40.0, False)]


def test_videos_replace_calendar_period():
    v = {"course_id": "74259", "course": "컴퓨터그래픽스[2] (CIS3020)", "cmid": "1500001", "name": "4주차 강의",
         "url": "https://sel.jnu.ac.kr/mod/vod/view.php?id=1500001", "due": "2026-10-04 23:59", "status": "미시청",
         "description": "콘텐츠 길이 50:00"}
    ev = {"url": v["url"], "start": "2026-09-21 00:00", "end": "2026-10-11 23:59", "course": "컴퓨터그래픽스", "type": "동영상",
          "name": v["name"], "cmid": "1500001"}
    (item,) = collect.merge_deadlines([ev], [], [], [{"id": "74259", "name": v["course"]}], [v])
    assert (item["start"], item["due"], item["source"], item["status"]) == ("", "2026-10-04 23:59", "vod", "미시청")


# ---------------------------------------------------------------- 2026-12-03 점검 (G7 전체 학생 · 완료 판정) — 실측 모양을 줄인 것, 개인정보 없음

def _assign_page(rows, teacher=False) -> BeautifulSoup:
    """과제 화면 — 제출 상태 표(값 칸의 Moodle 상태 클래스 그대로). rows = [(칸 이름, 값, 값 칸 클래스)]."""
    trs = "".join(f'<tr><td class="cell c0">{k}</td><td class="{cls} cell c1 lastcol">{v}</td></tr>' for k, v, cls in rows)
    if teacher:
        return BeautifulSoup(f'<div class="gradingsummary"><h3>채점 요약</h3><div class="box gradingsummarytable">'
                             f'<table class="generaltable">{trs}</table></div></div>', "html.parser")
    return BeautifulSoup(f'<div id="intro">설명</div><div class="submissionstatustable"><h3>제출 상태</h3>'
                         f'<div class="box submissionsummarytable"><table class="generaltable">{trs}</table></div></div>'
                         '<div class="feedback"><table class="generaltable"><tr><td class="cell c0">성적</td>'
                         '<td class="cell c1">80.00 / 100.00</td></tr></table></div>', "html.parser")


SUBMITTED_PAGES = {     # 같은 과제를 네 언어로 본 화면 (2026-12-03 실측)
    "ko": [("제출 여부", "제출 완료", "submissionstatussubmitted"), ("채점 상황", "채점되지 않음", "submissionnotgraded"),
           ("종료 일시", "2026-12-2 16:00", ""), ("마감까지 남은 기한", "과제 제출이 53 분 12 초 빨랐습니다.", "earlysubmission")],
    "en": [("Submission status", "Submitted for grading", "submissionstatussubmitted"),
           ("Grading status", "Not graded", "submissionnotgraded"), ("Due date", "2026-12-2 16:00", ""),
           ("Time remaining", "Assignment was submitted 53 mins 12 secs early", "earlysubmission")],
    "ja": [("提出ステータス", "評定のために提出済み", "submissionstatussubmitted"), ("評定ステータス", "未評定", "submissionnotgraded"),
           ("終了日時", "2026年 12月 2日(水曜日) 16:00", ""), ("残り時間", "課題は 53 分 12 秒 早く提出されました。", "earlysubmission")],
    "zh_cn": [("作业状态", "已提交请评分", "submissionstatussubmitted"), ("评分状态", "未评分", "submissionnotgraded"),
              ("到期日期", "2026年12月2日 星期三 16:00", ""), ("剩余时间", "作业早交53 分钟 12 秒", "earlysubmission")],
}


def test_assignment_state_same_in_every_language():
    """e클래스를 영어·일본어·중국어로 쓰는 학생도 낸 과제가 '제출 완료'·마감이 그대로 (예전엔 한국어 글자만 읽어 전부 미제출·마감 없음)."""
    for lang, rows in SUBMITTED_PAGES.items():
        st = collect.assignment_state(_assign_page(rows), TODAY)
        assert (st["state"], st["graded"], st["due"], st["teacher"]) == ("submitted", False, "2026-12-02 16:00", False), lang
        assert collect.assignment_done(st["state"], st["graded"]) is True
        assert collect.assignment_label(st["state"], st["graded"]) == "제출 완료"
    # 상태 클래스가 없는 화면이어도 글자로 (예전 모양)
    st = collect.assignment_state(_assign_page([("Submission status", "Submitted for grading", ""), ("Due date", "2026-12-2 16:00", "")]), TODAY)
    assert st["state"] == "submitted"


def test_graded_without_submission_is_done():
    """성적 공지용 과제('Midterm score' — 제출물 없이 채점만)·오프라인 채점 과제는 할 일이 아니다 → 채점 완료 (2026-12-03 실측 3건)."""
    st = collect.assignment_state(_assign_page([("제출 여부", "제출 안 함", ""), ("채점 상황", "채점됨", "submissiongraded"),
                                                ("최종 수정 일시", "-", "")]), TODAY)
    assert (st["state"], st["graded"], st["due"]) == ("new", True, "")
    assert collect.assignment_done(st["state"], st["graded"]) and collect.assignment_label(st["state"], st["graded"]) == "채점 완료"
    st = collect.assignment_state(_assign_page([("Submission status", "No attempt", ""),
                                                ("Grading status", "Graded", "submissiongraded")]), TODAY)
    assert collect.assignment_done(st["state"], st["graded"])


def test_not_submitted_draft_and_reopened_stay_open():
    st = collect.assignment_state(_assign_page([("제출 여부", "제출 안 함", ""), ("채점 상황", "채점되지 않음", "submissionnotgraded"),
                                                ("종료 일시", "2026-12-7 00:00", ""), ("마감까지 남은 기한", "3 일 14 시간", "")]), TODAY)
    assert (st["state"], st["due"], st["remaining"]) == ("new", "2026-12-07 00:00", "3 일 14 시간")
    assert not collect.assignment_done(st["state"], st["graded"])
    assert collect.assignment_label(st["state"], st["graded"]) == "제출 안 함"
    # 파일만 올리고 '제출' 버튼을 안 누른 임시 저장 — 교수에게는 미제출이다. 그렇게 보이게
    st = collect.assignment_state(_assign_page([("제출 여부", "초안 (제출되지 않음)", "submissionstatusdraft"),
                                                ("채점 상황", "채점되지 않음", "submissionnotgraded")]), TODAY)
    assert st["state"] == "draft" and not collect.assignment_done(st["state"], st["graded"])
    assert collect.assignment_label(st["state"], st["graded"]) == "임시 저장 (미제출)"
    # 교수가 다시 열어 준 시도 — 앞 시도가 채점됐어도 다시 낼 일이 남았다
    st = collect.assignment_state(_assign_page([("제출 여부", "재개됨", "submissionstatusreopened"),
                                                ("채점 상황", "채점됨", "submissiongraded")]), TODAY)
    assert st["state"] == "reopened" and not collect.assignment_done(st["state"], st["graded"])
    # 마감 지남(overdue) 은 냈다는 뜻이 아니다
    st = collect.assignment_state(_assign_page([("제출 여부", "제출 안 함", ""),
                                                ("마감까지 남은 기한", "제출 마감이 지난 시간: 28 일 9 시간", "overdue")]), TODAY)
    assert st["state"] == "new" and st["remaining"].startswith("제출 마감이")


def test_extension_due_date_wins():
    st = collect.assignment_state(_assign_page([("제출 여부", "제출 안 함", ""), ("종료 일시", "2026-12-7 00:00", ""),
                                                ("연장 기한", "2026-12-9 23:59", "")]), TODAY)
    assert st["due"] == "2026-12-09 23:59"


def test_teacher_view_is_not_my_task():
    """그 과목의 조교·교수(대학원생 조교)는 제출 상태 대신 채점 요약을 본다 — 내 할 일로 올리지 않는다."""
    st = collect.assignment_state(_assign_page([("참여자", "55", ""), ("제출", "40", ""), ("종료 일시", "2026-12-7 00:00", "")],
                                               teacher=True), TODAY)
    assert st["teacher"] is True


class _FakeClient:
    def __init__(self, pages):
        self.pages, self.requests = pages, 0

    def page(self, url):
        self.requests += 1
        html = self.pages.get(url)
        return html if html is None or isinstance(html, BeautifulSoup) else BeautifulSoup(html, "html.parser")


def test_collect_assignment_writes_done_and_label():
    course = {"id": "1", "name": "과목[1] (ABC0001)"}
    acts = [{"mod": "assign", "cmid": str(n), "name": f"{t} 과제", "title": t, "url": f"https://sel.jnu.ac.kr/mod/assign/view.php?id={n}"}
            for n, t in ((1, "레포트 1"), (2, "Midterm score"), (3, "채점 화면"))]
    pages = {acts[0]["url"]: _assign_page(SUBMITTED_PAGES["en"]),
             acts[1]["url"]: _assign_page([("제출 여부", "제출 안 함", ""), ("채점 상황", "채점됨", "submissiongraded")]),
             acts[2]["url"]: _assign_page([("참여자", "55", "")], teacher=True)}
    s = collect.Sync(_FakeClient(pages), {"files": {}, "posts": {}}, dry=True)
    for a in acts:
        s.collect_assignment(course, a)
    got = {a["cmid"]: (a["name"], a["due"], a["done"], a["label"]) for a in s.assignments}
    assert got == {"1": ("레포트 1", "2026-12-02 16:00", True, "제출 완료"),       # 이름은 꼬리(' 과제')를 뗀 것
                   "2": ("Midterm score", "", True, "채점 완료")}                  # 3 은 조교·교수 화면이라 빠진다
    items = collect.merge_deadlines([], s.assignments, [], [course])
    assert [(i["cmid"], i["status"], i["done"]) for i in items] == [("1", "제출 완료", True)]


# 과목 화면: 위쪽 '이번 주' 상자(course_box_current)가 그 주 섹션을 한 번 더 보여 준다 (2026-12-03 실측 모양)
def _vod_li(cmid, name, start, end, length="50:00", tail=" 동영상"):
    acc = f'<span class="accesshide ">{tail}</span>' if tail else ""
    return (f'<li class="activity vod modtype_vod" id="module-{cmid}"><div class="activityinstance">'
            f'<a href="https://sel.jnu.ac.kr/mod/vod/view.php?id={cmid}"><img alt="동영상" class="activityicon" src="x"/>'
            f'<span class="instancename">{name}{acc}</span></a><span class="displayoptions"><span class="text-ubstrap">'
            f'{start}:00 ~ {end}:00</span><span class="text-info">, {length}</span></span></div></li>')


def _section(n, *lis):
    return f'<li id="section-{n}" class="section main clearfix"><div class="content"><ul class="section img-text">{"".join(lis)}</ul></div></li>'


WEEKLY = [(301, 1, "2026-09-01 00:00", "2026-09-07 23:59"), (302, 2, "2026-09-08 00:00", "2026-09-14 23:59"),
          (303, 3, "2026-09-15 00:00", "2026-09-21 23:59")]


def _course_page(name="주간 강의"):
    cur = _section(3, _vod_li(303, name, WEEKLY[2][2], WEEKLY[2][3]))
    total = "".join(_section(sec, _vod_li(cm, name, s, e)) for cm, sec, s, e in WEEKLY)
    return BeautifulSoup(f'<div class="course-content"><div class="course_box course_box_current"><ul class="weeks">{cur}</ul></div>'
                         f'<div class="course_box"><div class="total_sections"><ul class="weeks">{total}</ul></div></div></div>',
                         "html.parser")


def _progress_page(rows):
    """진도 현황 표 — rows = [(주, 이름, 진도율, 기간 or None)]. 같은 주가 이어지면 rowspan 으로 묶고 </tr> 을 빠뜨린다(실측 그대로)."""
    html, i = [], 0
    while i < len(rows):
        sec, j = rows[i][0], i
        while j < len(rows) and rows[j][0] == sec:
            j += 1
        group = rows[i:j]
        for k, (_, name, pct, period) in enumerate(group):
            btn = (f'<br/><button class="btn track_detail" data-modname="vod" title="{name} ({period[0]}:00 ~ {period[1]}:00)">상세보기 (1)</button>'
                   if period else "")
            week = (f'<td class="vmiddle text-center" rowspan="{len(group)}"><div class="sectiontitle" title="{sec}주차">{sec}</div></td>'
                    if k == 0 else "")
            html.append(f'<tr>{week}<td class="text-left"><img src="https://sel.jnu.ac.kr/theme/image.php?theme=coursemosv2&amp;'
                        f'component=vod&amp;image=icon"/> {name}</td><td class="text-center">50:00</td><td class="text-center">45:00</td>'
                        f'<td class="text-center">50:00{btn}</td><td class="text-center">{pct}</td>')
        html.append("</tr>" * len(group))
        i = j
    head = "<tr><th>주</th><th>강의 자료</th><th>콘텐츠 길이</th><th>출석인정 요구시간</th><th>최대 학습위치</th><th>진도율</th></tr>"
    return BeautifulSoup(f'<table class="table table-bordered user_progress"><thead>{head}</thead><tbody>{"".join(html)}</tbody></table>',
                         "html.parser")


def test_activities_title_section_and_order():
    acts = collect.parse_activities(_course_page())
    assert list(acts) == ["301", "302", "303"]                       # '이번 주' 상자의 303 이 맨 앞으로 오지 않는다
    assert [(a["name"], a["title"], a["section"]) for a in acts.values()] == [
        ("주간 강의 동영상", "주간 강의", 1), ("주간 강의 동영상", "주간 강의", 2), ("주간 강의 동영상", "주간 강의", 3)]
    assert acts["302"]["vodEnd"] == "2026-09-14 23:59"


def test_activity_title_english_tail():
    a = BeautifulSoup('<a href="https://sel.jnu.ac.kr/mod/assign/view.php?id=9"><span class="instancename">Midterm score'
                      '<span class="accesshide "> Assignment</span></span></a>', "html.parser").a
    assert collect.activity_title(a) == "Midterm score"


def test_vod_same_name_each_week_is_not_shifted_by_current_week_box():
    """주차마다 같은 이름의 동영상 + 위쪽 '이번 주' 상자 — 예전엔 진도가 한 주씩 밀려 **본 지난주 동영상이 '미시청'**,
    안 본 이번 주 동영상이 '시청 완료'로 보였다(사용자 제보: 시청했는데 계속 할 일로 남음, 2026-12-03)."""
    acts = collect.parse_activities(_course_page())
    vods = [a for a in acts.values() if a["mod"] == "vod"]
    rows = collect.parse_vod_progress(_progress_page([(1, "주간 강의", "100%", WEEKLY[0][2:]), (2, "주간 강의", "100%", WEEKLY[1][2:]),
                                                      (3, "주간 강의", "0%", None)]))
    m = collect.match_vod_progress(vods, rows)
    assert {cm: m[cm]["watched"] for cm in m} == {"301": True, "302": True, "303": False}
    # 예전 방식(화면에 처음 나온 순서 = 이번 주 먼저)으로 넘겨도 주 번호로 맞춘다
    m = collect.match_vod_progress([acts["303"], acts["301"], acts["302"]], rows)
    assert {cm: m[cm]["watched"] for cm in m} == {"301": True, "302": True, "303": False}


def test_vod_short_name_with_tail_matches():
    """'1주차'(짧은 이름) + 화면 낭독용 꼬리 ' 동영상' — 예전엔 진도 표의 '1주차'와 짝을 못 지어 '시청 확인 불가'(할 일)로 남았다."""
    page = BeautifulSoup(f'<div class="total_sections"><ul>{_section(1, _vod_li(11, "1주차", *WEEKLY[0][2:]))}'
                         f'{_section(2, _vod_li(12, "2주차", *WEEKLY[1][2:]))}</ul></div>', "html.parser")
    vods = list(collect.parse_activities(page).values())
    rows = collect.parse_vod_progress(_progress_page([(1, "1주차", "100%", None), (2, "2주차", "95%", None)]))
    m = collect.match_vod_progress(vods, rows)
    assert m["11"]["watched"] and m["12"]["watched"]


def test_vod_matched_by_attendance_period():
    """이름이 조금 달라도(진도 표가 줄여 적음) 출석인정 기간이 같으면 짝 (상세보기 단추의 기간)."""
    rows = collect.parse_vod_progress(_progress_page([(5, "운영체제 강의 1", "100%", ("2026-10-01 00:00", "2026-10-07 23:59"))]))
    assert rows[0]["period"] == ("2026-10-01 00:00", "2026-10-07 23:59") and rows[0]["mod"] == "vod"
    vods = [{"cmid": "7", "name": "운영체제 강의 1 (스케줄링) 동영상", "title": "운영체제 강의 1 (스케줄링)", "section": None,
             "vodStart": "2026-10-01 00:00", "vodEnd": "2026-10-07 23:59"}]
    assert collect.match_vod_progress(vods, rows)["7"]["watched"]


def test_vod_progress_skips_other_modules():
    rows = [{"name": "1주차 자료", "section": 1, "mod": "ubfile", "period": None, "watched": True},
            {"name": "1주차 자료", "section": 1, "mod": "vod", "period": None, "watched": False}]
    m = collect.match_vod_progress([{"cmid": "1", "name": "1주차 자료", "title": "1주차 자료", "section": 1}], rows)
    assert m["1"]["watched"] is False


def test_course_list_empty_is_not_an_error():
    """수강 과목이 없는 학기(휴학 · 방학 중 학기 전환) — '나의 강의실' 표는 있고 비어 있으면 [] (예전엔 '화면 구조 변경 의심' 오류)."""
    full = ('<div class="course_semester"><div class="current_year">2026년 2학기</div></div><div class="course_lists"><table>'
            '<tbody class="my-course-lists"><tr><td>1</td><td><a class="coursefullname" '
            'href="https://sel.jnu.ac.kr/course/view.php?id=74245">운영체제[2] (CIS2001)</a></td></tr></tbody></table></div>'
            '<div class="navbar"><a href="https://sel.jnu.ac.kr/course/view.php?id=60001">지난 학기 과목</a></div>')
    assert [c["id"] for c in collect.parse_course_list(BeautifulSoup(full, "html.parser"))] == ["74245"]   # 머리글 메뉴 링크는 안 센다
    empty = '<div class="course_lists"><table><tbody class="my-course-lists"></tbody></table></div>'
    assert collect.parse_course_list(BeautifulSoup(empty, "html.parser")) == []
    assert collect.parse_course_list(BeautifulSoup("<div>점검 중</div>", "html.parser")) is None


def test_merge_deadlines_carries_video_done_and_unknown():
    v1 = {"course_id": "1", "course": "과목", "cmid": "1", "name": "1주차", "url": "u1", "due": "2026-10-04 23:59",
          "status": "시청 완료", "done": True}
    v2 = {**v1, "cmid": "2", "url": "u2", "status": "시청 확인 불가", "done": None}
    v3 = {**v1, "cmid": "3", "url": "u3", "due": "", "status": "시청 완료", "done": True}      # 기간을 못 읽은 동영상
    ev = {"url": "u3", "start": "", "end": "2026-10-11 23:59", "course": "과목", "type": "동영상", "name": "3주차", "cmid": "3"}
    items = {i["cmid"]: i for i in collect.merge_deadlines([ev], [], [], [{"id": "1", "name": "과목"}], [v1, v2, v3])}
    assert items["1"]["done"] is True and "done" not in items["2"]
    assert (items["3"]["source"], items["3"]["status"], items["3"]["done"]) == ("calendar", "시청 완료", True)


def test_uploaded_at_from_last_modified():
    """파일 응답의 Last-Modified = e클래스에 올린 시각 (2026-10-03 실측: week 5.ppt 'Thu, 01 Oct 2026 04:15:48 GMT')."""
    got = collect.uploaded_at({"Last-Modified": "Thu, 01 Oct 2026 04:15:48 GMT"})
    assert got is not None and got.startswith("2026-10-01T")
    from datetime import datetime, timezone
    assert got == datetime(2026, 10, 1, 4, 15, 48, tzinfo=timezone.utc).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    assert collect.uploaded_at({}) is None and collect.uploaded_at({"last-modified": "nonsense"}) is None
