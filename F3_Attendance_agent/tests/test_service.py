"""사용자 조작 — 과목 동기화 · 시간표 저장/자동 반영 · 출결·휴강·보강 · 자동 휴강(학사일정·공지) · 누적 조정 · 경고 · 캘린더 · 이전."""
from datetime import timedelta

import pytest

from attendance import jobs, notices, service, store
from conftest import ECLASS, NOW, OS_MEETINGS, SE_MEETINGS, make_eclass


def setup(con, meetings=None):
    service.sync_courses(con, "2026-2", ECLASS)
    service.save_timetable(con, {"courses": [{"courseId": "74245", "meetings": meetings or OS_MEETINGS},
                                             {"courseId": "74261", "meetings": SE_MEETINGS}]},
                           semester="2026-2", now=NOW)


def view(con, cid="74245"):
    return service.course_view(con, "2026-2", cid, NOW)


def past_ids(con, cid="74245"):
    return [s["id"] for s in view(con, cid)["sessions"] if s["ended"] and s["state"] == "scheduled" and s["kind"] == "regular"]


def test_overview_current_semester_and_sync(db):
    o = service.overview(db, eclass=ECLASS, now=NOW)
    assert o["current"] == "2026-2" and o["semester"]["start"] == "2026-09-01"
    assert [c["short"] for c in o["courses"]] == ["운영체제", "소프트웨어공학론"]
    assert o["totals"]["needsTimetable"] == ["운영체제", "소프트웨어공학론"]
    assert o["courses"][0]["summary"]["level"] is None and o["periods"]["mwf"]["5"] == ["13:00", "13:50"]
    assert o["labels"]["attendance"] == {"present": "출석", "absent": "결석", "late": "지각", "excused": "공결", "none": "미입력"}
    service.sync_courses(db, "2026-2", [{**ECLASS[0], "short": "운영체제론"}])      # 이름이 바뀌어도 id 로
    assert view(db)["short"] == "운영체제론"


def test_overview_carries_excused_apply_link(db):
    # 공결 신청 바로가기 (F3-R28) — 학교 내 학사행정의 공결 신청 화면 주소 · 그 메뉴 경로 · 신청 기한. 지난 학기를 봐도 같이 온다
    for o in (service.overview(db, eclass=ECLASS, now=NOW), service.overview(db, "2026-1", now=NOW)):
        assert o["excusedApply"] == {"url": "https://hakstd.jnu.ac.kr/web/Suup/Suup230", "site": "전남대학교 내 학사행정",
                                     "path": ["수업", "시간표조회", "공결 신청"],
                                     "deadline": "사후 신청은 공결일 기준 2주 이내, 생리공결은 당일만"}


def test_save_timetable_generates_by_day(db):
    service.sync_courses(db, "2026-2", ECLASS)
    res = service.save_timetable(db, {"courses": [{"courseId": "74245", "meetings": OS_MEETINGS}]}, semester="2026-2", now=NOW)
    g = res["generated"][0]
    # 월 16 + 수 16 = 32회 + 학교 보강 1, 10/5 휴업(자동 휴강) → 총 32 − 1 + 1 = 32
    assert (g["sessions"], g["total"], g["text"]) == (33, 32, "월 5·6교시 · 수 5교시")
    assert view(db)["timetable"]["filledBy"] == "user"
    assert view(db)["summary"]["allowed"] == 8


def test_import_fills_auto_but_keeps_user_edits(db):
    service.sync_courses(db, "2026-2", ECLASS)
    found = {"status": "found", "meetings": OS_MEETINGS, "message": "", "raw": {"times": "월5월6수5"}}
    r = service.apply_import(db, "2026-2", [{"courseId": "74245", **found},
                                            {"courseId": "74261", "status": "not_found", "message": "없음"}])
    assert [f["name"] for f in r["filled"]] == ["운영체제"] and r["missing"][0]["name"] == "소프트웨어공학론"
    tt = view(db)["timetable"]
    assert tt["filledBy"] == "auto" and tt["autoText"] == "월 5·6교시 · 수 5교시" and tt["raw"]["times"] == "월5월6수5"
    service.save_timetable(db, {"courses": [{"courseId": "74245", "meetings": [{"weekday": 4, "periods": [1]}]}]},
                           semester="2026-2", now=NOW)
    r = service.apply_import(db, "2026-2", [{"courseId": "74245", **found}])
    assert r["kept"] and view(db)["timetable"]["text"] == "금 1교시"
    service.revert_timetable(db, "74245", semester="2026-2", now=NOW)
    assert view(db)["timetable"]["filledBy"] == "auto"


def test_attendance_alert_once_per_rise(db):
    setup(db)                                   # 운영체제 총 32회, 허용 8
    got = []
    ids = past_ids(db)                          # 9/2 · 9/7 · 9/9 · 9/14 · 9/16 · 9/21 · 9/23 · 9/28 · 9/30 · 10/7 · 10/12 · 10/14 · 10/19
    alerts = []
    for sid in ids[:4]:
        alerts += service.patch_session(db, sid, {"attendance": "absent"}, now=NOW, notify=got.append)["alerts"]
    assert [a["level"] for a in alerts] == ["caution"]            # 4 ≥ 4 → 주의, 한 번만
    assert got[0]["href"] == "/attendance?course=74245" and "4번 더 빠질 수 있습니다" in got[0]["body"]
    for sid in ids[4:7]:
        res = service.patch_session(db, sid, {"attendance": "absent"}, now=NOW, notify=got.append)
    assert res["alerts"] == [] and res["course"]["summary"]["level"] == "caution"     # 7, 여유 1 — 주의
    res = service.patch_session(db, ids[7], {"attendance": "absent"}, now=NOW, notify=got.append)   # 8, 여유 0
    assert [a["level"] for a in res["alerts"]] == ["danger"] and "한 번 더 빠지면 F" in res["alerts"][0]["title"]
    # 잘못 찍어 되돌렸다가 다시 찍어도 10분 안의 같은 단계는 다시 알리지 않는다
    service.patch_session(db, ids[7], {"attendance": None}, now=NOW, notify=got.append)
    res = service.patch_session(db, ids[7], {"attendance": "absent"}, now=NOW, notify=got.append)
    assert res["alerts"] == [] and len(got) == 2
    later = NOW + timedelta(minutes=30)
    service.patch_session(db, ids[7], {"attendance": "present"}, now=later)
    res = service.patch_session(db, ids[7], {"attendance": "absent"}, now=later, notify=got.append)
    assert [a["level"] for a in res["alerts"]] == ["danger"]
    res = service.patch_session(db, ids[8], {"attendance": "absent"}, now=later, notify=got.append)
    assert [a["level"] for a in res["alerts"]] == ["over"]
    assert [a["level"] for a in service.alert_history(db, "2026-2")] == ["over", "danger", "danger", "caution"]


def test_attendance_validation(db):
    setup(db)
    future = [s for s in view(db)["sessions"] if not s["started"]][0]["id"]
    with pytest.raises(service.Invalid):
        service.patch_session(db, future, {"attendance": "absent"}, now=NOW)
    service.patch_session(db, future, {"attendance": "excused", "memo": "예비군"}, now=NOW)   # 공결은 미리 적을 수 있다
    for bad in ("early", "skipped"):                                                        # 조퇴는 없다 (수정 ②)
        with pytest.raises(service.Invalid):
            service.patch_session(db, past_ids(db)[0], {"attendance": bad}, now=NOW)
    with pytest.raises(service.NotFound):
        service.patch_session(db, "cl:74245:2026-09-08", {"attendance": "absent"}, now=NOW)
    auto = [s for s in view(db)["sessions"] if s["state"] == "canceled"][0]["id"]
    with pytest.raises(service.Invalid):
        service.patch_session(db, auto, {"attendance": "absent"}, now=NOW)


def test_cancel_chip_and_attendance_in_one_step(db):
    setup(db)
    total = view(db)["summary"]["totalCount"]
    sid = past_ids(db)[1]
    service.patch_session(db, sid, {"attendance": "absent"}, now=NOW)
    res = service.patch_session(db, sid, {"state": "canceled"}, now=NOW)                  # 휴강 칩
    assert res["course"]["summary"]["totalCount"] == total - 1
    assert res["course"]["summary"]["absentCount"] == 0 and res["session"]["cancelSource"] == "user"
    res = service.patch_session(db, sid, {"state": "scheduled", "attendance": "late"}, now=NOW)   # 휴강 → 지각 칩
    assert res["session"]["state"] == "scheduled" and res["session"]["attendance"] == "late"
    # 자동 휴강(학사일정 휴업)을 풀면 수업함 — 학교 보강일 회차는 빠진다
    hol = [s for s in view(db)["sessions"] if s["cancelSource"] == "academic"][0]["id"]
    res = service.patch_session(db, hol, {"state": "scheduled"}, now=NOW)
    assert res["course"]["summary"]["makeupCount"] == 0 and res["course"]["summary"]["totalCount"] == total


def test_eclass_notice_auto_cancel(db):
    make_eclass([("74245", "2026-09-16 07:44", "오늘 수업 휴강(9/16)", "오늘 수업은 부득이 휴강 합니다."),
                 ("74245", "2026-09-20 10:00", "공지", "사정상 휴강합니다"),
                 ("74245", "2026-09-10 10:00", "9월 17일 휴강", "")])      # 목요일 — 운영체제는 수업 없음
    setup(db)
    v = view(db)
    s = [x for x in v["sessions"] if x["date"] == "2026-09-16"][0]
    assert s["state"] == "canceled" and s["cancelSource"] == "eclass" and s["autoCancel"]["reason"] == "오늘 수업 휴강(9/16)"
    assert v["summary"]["autoCanceled"] == {"academic": 1, "eclass": 1, "end": 0}
    assert [h["reason"] for h in v["noticeHints"]] == ["공지", "9월 17일 휴강"]
    assert "수업일이 아닙니다" in v["noticeHints"][1]["why"]
    res = service.patch_session(db, s["id"], {"state": "scheduled", "attendance": "present"}, now=NOW)   # 사실 수업함
    assert res["session"]["state"] == "scheduled" and res["session"]["autoCancel"]["source"] == "eclass"
    # 공지가 바뀌면(eclass 동기화) 도장이 바뀌어 화면이 다시 부른다
    stamp = service.data_stamp(db)
    make_eclass([])
    assert service.data_stamp(db) != stamp and view(db)["summary"]["autoCanceled"]["eclass"] == 0


def test_bulk_present_skips_future(db):
    setup(db)
    ids = past_ids(db)[:3]
    future = [s for s in view(db)["sessions"] if not s["started"]][0]["id"]
    res = service.bulk_attendance(db, [{"id": i, "attendance": "present"} for i in ids + [future]], now=NOW)
    assert res["updated"] == 3 and len(res["skipped"]) == 1 and res["courses"][0]["summary"]["presentCount"] == 3


def test_user_makeup_add_delete(db):
    setup(db)
    total = view(db)["summary"]["totalCount"]
    res = service.add_makeup(db, {"courseId": "74245", "date": "2026-10-17", "periods": [1, 2], "memo": "토요 보강"}, now=NOW)
    assert res["id"] == "cl:74245:2026-10-17:mk" and res["course"]["summary"]["totalCount"] == total + 1
    with pytest.raises(service.Conflict):
        service.add_makeup(db, {"courseId": "74245", "date": "2026-10-17", "periods": [3]}, now=NOW)
    with pytest.raises(service.Conflict):                                   # 학교 보강일과 같은 날
        service.add_makeup(db, {"courseId": "74245", "date": "2026-12-09", "periods": [3]}, now=NOW)
    with pytest.raises(service.Invalid):
        service.add_makeup(db, {"courseId": "74245", "date": "2026-10-24", "periods": [1, 3]}, now=NOW)
    service.patch_session(db, res["id"], {"attendance": "absent"}, now=NOW)
    service.delete_makeup(db, res["id"], now=NOW)
    assert view(db)["summary"]["totalCount"] == total and view(db)["summary"]["absentCount"] == 0
    school = [s for s in view(db)["sessions"] if s["origin"] == "school"][0]["id"]
    with pytest.raises(service.NotFound):
        service.delete_makeup(db, school)


def test_patch_course_settings_and_adjust(db):
    setup(db)
    res = service.patch_course(db, "74245", {"adjust": {"absent": 4, "late": 0}}, semester="2026-2", now=NOW)
    assert res["course"]["summary"]["effectiveAbsent"] == 4 and [a["level"] for a in res["alerts"]] == ["caution"]
    res = service.patch_course(db, "74245", {"limitRatio": 1 / 3, "lateToAbsence": 2}, semester="2026-2", now=NOW)
    assert res["course"]["settings"] == {"limitRatio": 1 / 3, "lateToAbsence": 2}
    assert res["course"]["summary"]["allowed"] == round(32 / 3, 2)
    for bad in ({"limitRatio": 0.9}, {"lateToAbsence": 1.5}, {"adjust": {"absent": "2"}}, {"name": "바꿈"}, {},
                {"countEarlyLeaveAsLate": True}):
        with pytest.raises(service.Invalid):
            service.patch_course(db, "74245", bad, semester="2026-2", now=NOW)
    res = service.patch_course(db, "74245", {"excluded": True}, semester="2026-2", now=NOW)
    assert res["course"]["excluded"] and service.overview(db, "2026-2", now=NOW)["totals"]["courses"] == 1


def test_manual_course(db):
    service.sync_courses(db, "2026-2", ECLASS)
    r = service.add_manual_course(db, {"name": "집중 세미나", "meetings": [{"weekday": 5, "periods": [1, 2, 3]}]},
                                  semester="2026-2", now=NOW)
    assert r["id"].startswith("mc:") and r["course"]["source"] == "manual"
    assert r["course"]["timetable"]["text"] == "토 1·2·3교시"
    sid = [s["id"] for s in r["course"]["sessions"] if s["ended"]][0]
    service.patch_session(db, sid, {"attendance": "late"}, now=NOW)        # 과목 id 에 ':' 가 있어도 찾는다
    service.patch_course(db, r["id"], {"name": "세미나"}, semester="2026-2", now=NOW)
    with pytest.raises(service.Conflict):
        service.add_manual_course(db, {"name": "집중 세미나"}, semester="2026-2")
    with pytest.raises(service.Conflict):
        service.delete_course(db, "74245", semester="2026-2")
    service.delete_course(db, r["id"], semester="2026-2")
    assert not db.execute("SELECT 1 FROM marks WHERE course_id = ?", (r["id"],)).fetchone()


def test_timetable_change_keeps_records(db):
    setup(db)
    past = past_ids(db)[:2]                                                # 9/2(수) · 9/7(월)
    for sid in past:
        service.patch_session(db, sid, {"attendance": "absent"}, now=NOW)
    # 교시만 바뀌면(월 5·6 → 월 5·6·7) 날짜가 같아 기록이 그대로 따라간다
    service.save_timetable(db, {"courses": [{"courseId": "74245", "meetings": [{"weekday": 0, "periods": [5, 6, 7]},
                                                                              {"weekday": 2, "periods": [5]}]}]},
                           semester="2026-2", now=NOW)
    assert view(db)["summary"]["absentCount"] == 2
    # 학기 중에 요일이 바뀌면 '그날부터' 새 판 — 지난 기록은 그대로
    res = service.save_timetable(db, {"courses": [{"courseId": "74245", "meetings": [{"weekday": 1, "periods": [1]}]}],
                                      "validFrom": "2026-10-19"}, semester="2026-2", now=NOW)
    v = view(db)
    assert len(v["timetable"]["versions"]) == 2 and v["summary"]["absentCount"] == 2 and res["generated"][0]["orphans"] == 0
    assert {s["weekday"] for s in v["sessions"] if s["date"] >= "2026-10-19" and s["kind"] == "regular"} == {1}


def test_semester_override_and_missing_f1(db):
    from attendance import config as C
    C.F1_DB.unlink()
    o = service.overview(db, "2026-2", eclass=ECLASS, now=NOW)
    assert o["semester"]["start"] is None and o["semester"]["warnings"]
    service.set_semester(db, "2026-2", {"start": "2026-09-01", "end": "2026-12-18",
                                        "holidays": [{"date": "2026-10-05", "name": "대체휴일"}]})
    service.save_timetable(db, {"courses": [{"courseId": "74245", "meetings": OS_MEETINGS}]}, semester="2026-2", now=NOW)
    sem = service.overview(db, "2026-2", now=NOW)["semester"]
    assert sem["startSource"] == "user" and any("양력 고정" in w for w in sem["warnings"])
    assert {h["date"]: h["source"] for h in sem["holidays"]} == {"2026-10-03": "fixed", "2026-10-05": "user",
                                                                 "2026-10-09": "fixed"}
    with pytest.raises(service.Invalid):
        service.set_semester(db, "2026-2", {"start": "2026-12-01", "end": "2026-09-01"})


def test_period_map_edit_changes_times(db):
    setup(db)
    service.set_period_map(db, {"mwf": {"5": ["13:10", "14:00"]}})
    s = [x for x in view(db)["sessions"] if x["weekday"] == 2][0]
    assert (s["start"], s["end"]) == ("13:10", "14:00")
    assert service.period_view(db)["edited"]
    with pytest.raises(service.Invalid):
        service.set_period_map(db, {"tt": {"1": ["10:00", "09:00"]}})
    service.set_period_map(db, None)
    assert not service.period_view(db)["edited"]


def test_calendar_events_and_today(db):
    setup(db)
    evs = service.calendar_events(db, "2026-10-01", "2026-10-11", now=NOW)
    assert all(e["extendedProps"]["kind"] == "class" for e in evs)
    mon = [e for e in evs if e["start"].startswith("2026-10-05")][0]                     # 휴강도 싣는다 (취소선)
    assert mon["extendedProps"]["state"] == "canceled" and mon["extendedProps"]["cancelSource"] == "academic"
    tue = [e for e in evs if e["start"].startswith("2026-10-06")][0]
    assert (tue["start"], tue["end"]) == ("2026-10-06T15:00:00", "2026-10-06T16:15:00") and tue["id"] == "cl:74261:2026-10-06"
    t = service.today(db, now=NOW)
    assert [c["name"] for c in t["classes"]] == ["소프트웨어공학론"]              # 10/20 화


def test_status_summary_and_warning(db):
    setup(db)
    for sid in past_ids(db)[:8]:
        service.patch_session(db, sid, {"attendance": "absent"}, now=NOW)
    st = service.status_summary(db, now=NOW)
    assert st["semester"] == "2026-2" and st["risky"][0]["name"] == "운영체제" and st["risky"][0]["level"] == "danger"
    w = service.academic_warning(db, {"lastSemesterGpa": {"value": 1.6, "scale": 4.5}})
    assert w["below"] is True and "1.75" in w["message"]
    assert service.academic_warning(db, {"lastSemesterGpa": {"value": 3.1, "scale": 4.5}})["below"] is False
    assert service.academic_warning(db, None)["below"] is None


def test_migration_from_period_ids(db):
    """v1(교시 단위 회차) 기록을 날 단위 id 로 옮기고 조퇴는 지각으로."""
    db.execute("DELETE FROM meta WHERE key = 'schema'")
    rows = [("cl:74245:2026-09-07:5-6", "absent"), ("cl:74245:2026-09-09:5", "early"),
            ("cl:mc:ab12:2026-09-12:1-2", "present"), ("cl:74245:2026-09-14", "late")]
    for i, a in rows:
        db.execute("INSERT INTO marks(id, semester, course_id, date, attendance, updated_at) VALUES (?, '2026-2', 'x', '', ?, '')",
                   (i, a))
    db.execute("INSERT INTO makeups(id, semester, course_id, date, periods, created_at) VALUES "
               "('cl:74245:2026-10-17:1-2:mk', '2026-2', '74245', '2026-10-17', '[1,2]', '')")
    store._migrate(db)
    got = dict(db.execute("SELECT id, attendance FROM marks").fetchall())
    assert got == {"cl:74245:2026-09-07": "absent", "cl:74245:2026-09-09": "late", "cl:mc:ab12:2026-09-12": "present",
                   "cl:74245:2026-09-14": "late"}
    assert [r[0] for r in db.execute("SELECT id FROM makeups")] == ["cl:74245:2026-10-17:mk"]


class FakeSearch:
    def search(self, name):
        return [{"name": name, "code": "CIS2001", "section": "2", "times": "월5월6수5", "rooms": ["공2-100"] * 3,
                 "professor": "", "campus": "광주", "credits": "3", "category": "전선"}]


def test_import_job_pipeline(db):
    service.sync_courses(db, "2026-2", ECLASS)
    targets = service.import_targets(db, "2026-2")
    db.commit()                                   # 작업은 자기 연결로 쓴다 (백엔드 스레드와 같다)
    changed = []
    jobs.on_change = lambda: changed.append(1)
    try:
        st = jobs.start_import("2026-2", targets, 3, search=FakeSearch(), background=False)
    finally:
        jobs.on_change = None
    assert st["ok"] and st["result"]["found"] == 1 and st["result"]["total"] == 2 and changed
    assert st["result"]["missing"][0]["name"] == "소프트웨어공학론"
    assert service.course_view(db, "2026-2", "74245", NOW)["timetable"]["filledBy"] == "auto"
    assert jobs.start_import("2026-2", [])["error"]
    assert notices.load()["available"]


# ── 종강 (F3-R18, 2026-11-27) ──

END_NOTICE = ("74245", "2026-11-20 09:00", "종강 안내", "12월 9일(수) 수업을 끝으로 종강합니다.")


def _end_ids(v):
    return [s["date"] for s in v["sessions"] if s["state"] == "canceled" and (s["autoCancel"] or {}).get("kind") == "end"]


def test_early_end_from_notice_latest_wins(db):
    make_eclass([END_NOTICE])
    setup(db)
    v = view(db)
    e = v["earlyEnd"]
    assert (e["status"], e["source"], e["lastDay"], e["canceledCount"]) == ("applied", "eclass", "2026-12-09", 3)
    assert e["notice"]["reason"] == "종강 안내" and e["notice"]["url"] == "https://sel.jnu.ac.kr/0"
    assert _end_ids(v) == ["2026-12-14", "2026-12-16", "2026-12-21"]       # 12/9(수) 마지막 수업 · 학교 보강일 12/9 는 그대로
    s = v["summary"]
    assert (s["totalCount"], s["endCanceledCount"]) == (29, 3) and "3회는 종강 뒤" in s["basis"]
    # 나중 공지가 앞 공지를 고친다 — 연기
    make_eclass([END_NOTICE, ("74245", "2026-11-25 18:30", "종강 일정 변경", "종강이 12월 16일로 연기되었습니다.")])
    assert view(db)["earlyEnd"]["lastDay"] == "2026-12-16" and _end_ids(view(db)) == ["2026-12-21"]
    # 조기 종강 취소 → 종강 없음 · 학기 밖 날짜만 말한 공지(학사일정 종강일 등)는 앞 공지를 무르지 않는다
    make_eclass([END_NOTICE, ("74245", "2026-11-26 10:00", "안내", "조기 종강은 취소되었습니다.")])
    assert view(db)["earlyEnd"]["status"] is None and _end_ids(view(db)) == []
    make_eclass([END_NOTICE, ("74245", "2026-11-26 10:00", "안내", "12월 21일 종강 전까지 보고서를 내세요.")])
    assert view(db)["earlyEnd"]["lastDay"] == "2026-12-09"
    # 캘린더 일정에도 근거가 실린다
    ev = service.calendar_events(db, "2026-12-14", "2026-12-14", now=NOW)[0]["extendedProps"]
    assert ev["state"] == "canceled" and ev["autoCancel"]["kind"] == "end"


def test_early_end_ignore_user_date_and_week(db):
    make_eclass([END_NOTICE])
    setup(db)
    res = service.patch_course(db, "74245", {"earlyEnd": {"ignore": True}}, semester="2026-2", now=NOW)
    e = res["course"]["earlyEnd"]
    assert (e["status"], e["candidate"]["lastDay"], e["canceledCount"]) == ("ignored", "2026-12-09", 0)
    res = service.patch_course(db, "74245", {"earlyEnd": None}, semester="2026-2", now=NOW)
    assert res["course"]["earlyEnd"]["status"] == "applied"
    # 내가 정한 마지막 수업 날이 공지보다 먼저 — 학교 보강일 12/9 도 그 뒤라 휴강
    res = service.patch_course(db, "74245", {"earlyEnd": {"date": "2026-12-02"}}, semester="2026-2", now=NOW)
    c = res["course"]
    assert (c["earlyEnd"]["source"], c["earlyEnd"]["lastDay"]) == ("user", "2026-12-02")
    assert _end_ids(c) == ["2026-12-07", "2026-12-09", "2026-12-09", "2026-12-14", "2026-12-16", "2026-12-21"]
    assert c["earlyEnd"]["canceledCount"] == 5 and c["summary"]["makeupCount"] == 0
    s = [x for x in c["sessions"] if x["date"] == "2026-12-07"][0]
    assert s["cancelSource"] == "user" and s["autoCancel"]["source"] == "user"   # 내가 정한 것 — '자동'으로 세지 않는다
    assert c["summary"]["autoCanceledCount"] == 1                                  # 10/5 휴업만
    with pytest.raises(service.Invalid):
        service.patch_course(db, "74245", {"earlyEnd": {"date": "2027-01-10"}}, semester="2026-2", now=NOW)
    with pytest.raises(service.Invalid):
        service.patch_course(db, "74261", {"earlyEnd": {"ignore": True}}, semester="2026-2", now=NOW)   # 걸린 공지가 없다
    # 'N주차' — 개강(9/1 화)한 주가 1주차 → 14주차 = 11/30~12/6
    make_eclass([("74261", "2026-11-20 09:00", "공지", "14주차 수업을 끝으로 종강합니다.")])
    v = view(db, "74261")
    assert v["earlyEnd"]["lastDay"] == "2026-12-06" and _end_ids(v)[0] == "2026-12-08"


def test_early_end_too_early_asks(db):
    """마지막 수업 날이 학기 끝보다 5주 넘게 이르면 걸지 않고 묻는다 — 잘못 읽었을 수 있다."""
    make_eclass([("74245", "2026-10-01 09:00", "안내", "10월 7일(수) 수업을 끝으로 종강합니다.")])
    setup(db)
    e = view(db)["earlyEnd"]
    assert e["status"] == "needsConfirm" and e["candidate"]["lastDay"] == "2026-10-07" and "주 넘게 이릅니다" in e["candidate"]["why"]
    assert _end_ids(view(db)) == []
    res = service.patch_course(db, "74245", {"earlyEnd": {"date": "2026-10-07"}}, semester="2026-2", now=NOW)
    assert res["course"]["earlyEnd"]["status"] == "applied" and res["course"]["earlyEnd"]["canceledCount"] == 21


def test_end_hint_when_title_says_end_without_date(db):
    make_eclass([("74245", "2026-11-26 10:00", "종강 안내", "자세한 내용은 수업 시간에 말씀드리겠습니다.")])
    setup(db)
    h = view(db)["noticeHints"]
    assert [x.get("kind") for x in h] == ["end"] and "마지막 수업 날짜" in h[0]["why"]


# ── 기본값을 출석으로 (F3-R27, 2026-11-27) ──

def test_default_present_enable_fills_ended_only(db):
    setup(db)
    first = past_ids(db)[0]
    service.patch_session(db, first, {"attendance": "absent"}, now=NOW)              # 내가 적은 것은 그대로
    service.patch_course(db, "74261", {"excluded": True}, semester="2026-2", now=NOW)  # 계산 제외 과목은 채우지 않는다
    assert service.on_launch(db, NOW) is None                                         # 꺼져 있으면 아무것도 안 한다
    res = service.set_default_present(db, True, now=NOW)
    assert res["filled"] == 12 and res["defaultPresent"]["enabled"] and res["defaultPresent"]["filledCount"] == 12
    v = view(db)
    ss = {s["id"]: s for s in v["sessions"]}
    assert ss[first]["attendance"] == "absent" and ss[first]["filledBy"] is None
    filled = [s for s in v["sessions"] if s["filledBy"] == "default"]
    assert len(filled) == 12 and all(s["attendance"] == "present" and s["ended"] for s in filled)
    assert ss["cl:74245:2026-10-05"]["attendance"] is None                           # 휴강(휴업일)은 채우지 않는다
    assert not [s for s in v["sessions"] if not s["ended"] and s["attendance"]]     # 아직 안 끝난 수업은 채우지 않는다
    assert v["summary"]["uncheckedSessions"] == 0 and v["summary"]["defaultPresentCount"] == 12
    assert view(db, "74261")["summary"]["presentCount"] == 0
    # 칩을 누르면 내가 적은 것이 된다 · 메모만 바꾸면 기본값 표시는 남는다
    r = service.patch_session(db, filled[0]["id"], {"attendance": "late"}, now=NOW)
    assert r["session"]["filledBy"] is None and r["course"]["summary"]["defaultPresentCount"] == 11
    r = service.patch_session(db, filled[1]["id"], {"memo": "메모"}, now=NOW)
    assert r["session"]["filledBy"] == "default"
    o = service.overview(db, "2026-2", now=NOW)
    assert o["defaultPresent"]["enabled"] and o["defaultPresent"]["lastRun"]["trigger"] == "enable"


def test_default_present_on_launch_and_revert(db):
    setup(db)
    service.set_default_present(db, True, now=NOW)                                   # 운영체제 13 + 소공 13 = 26
    later = NOW + timedelta(days=2)                                                   # 10/22(목) 12:00 — 그 사이 10/20(화)·10/21(수)
    r = service.on_launch(db, later)
    assert r["run"]["filled"] == 2 and r["run"]["trigger"] == "launch" and r["run"]["at"] == "2026-10-22T12:00"
    assert service.on_launch(db, later)["run"]["filled"] == 0                         # 같은 시각에 다시 켜도 더 채울 것이 없다
    assert service.default_present_state(db, "2026-2")["filledCount"] == 28
    # 끄면 다음 실행부터 채우지 않는다
    service.set_default_present(db, False, now=later)
    assert service.on_launch(db, later + timedelta(days=7)) is None
    # 끄면서 되돌리기 — 기본값으로 적은 출석만 미입력으로 (내가 고친 것 · 메모는 그대로)
    some = [s for s in view(db)["sessions"] if s["filledBy"] == "default"][0]["id"]
    service.patch_session(db, some, {"attendance": "absent"}, now=later)
    keep_memo = [s for s in view(db)["sessions"] if s["filledBy"] == "default"][0]["id"]
    service.patch_session(db, keep_memo, {"memo": "남김"}, now=later)
    res = service.set_default_present(db, False, revert=True, now=later)
    assert res["reverted"] == 27 and res["defaultPresent"]["filledCount"] == 0
    ss = {s["id"]: s for s in view(db)["sessions"]}
    assert ss[some]["attendance"] == "absent" and ss[keep_memo]["attendance"] is None and ss[keep_memo]["memo"] == "남김"
    assert view(db)["summary"]["presentCount"] == 0


def test_migration_v3_adds_columns(f1):
    """2026-11-27 전에 만든 DB(v2) — courses.early_end · marks.filled_by 칸을 더한다. 기록은 그대로."""
    import sqlite3 as sq
    from attendance import config as C
    for p in C.DB_PATH.parent.glob("attendance.db*"):
        p.unlink()
    store._initialized.clear()
    old = store.SCHEMA.replace("    early_end         TEXT,\n", "").replace("    filled_by   TEXT,\n", "")
    con = sq.connect(C.DB_PATH)
    con.executescript(old)
    assert "filled_by" not in {r[1] for r in con.execute("PRAGMA table_info(marks)")}
    con.execute("INSERT INTO meta VALUES ('schema', '2')")
    con.execute("INSERT INTO marks(id, semester, course_id, date, attendance, updated_at) VALUES "
                "('cl:74245:2026-09-07', '2026-2', '74245', '2026-09-07', 'absent', '')")
    con.commit()
    con.close()
    with store.connect() as c2:
        assert "early_end" in {r[1] for r in c2.execute("PRAGMA table_info(courses)")}
        assert tuple(c2.execute("SELECT id, attendance, filled_by FROM marks").fetchone()) == \
            ("cl:74245:2026-09-07", "absent", None)
        assert store.get_meta(c2, "schema") == "3"


def test_default_present_once_a_day_while_running(db, capsys):
    """2026-11-29 사용자 결정 '하루 한 번도 채우기' — 앱을 끄지 않고 둔 채 날이 바뀌면 /api/status·/summary 가 한 번 채운다."""
    setup(db)
    service.set_default_present(db, True, now=NOW)                    # 10/20(화) 12:00 — 26회
    evening = NOW.replace(hour=20)                                     # 소공 10/20 15:00~16:15 는 끝났지만 같은 날
    assert service.fill_if_new_day(db, evening) is None               # 오늘 이미 채웠다
    assert service.status_summary(db, now=evening)["unchecked"] == 1  # 다음 날 채운다
    after_midnight = NOW.replace(day=21, hour=0, minute=5)
    st = service.status_summary(db, now=after_midnight)               # 날이 바뀐 뒤 처음 부를 때 — 하루 한 번
    last = service.default_present_state(db, "2026-2")["lastRun"]
    assert (last["trigger"], last["filled"], last["at"]) == ("daily", 1, "2026-10-21T00:05") and st["unchecked"] == 0
    assert "기본값 출석(날이 바뀌어)" in capsys.readouterr().err       # backend.log 에 한 줄
    assert service.fill_if_new_day(db, after_midnight.replace(hour=23)) is None   # 같은 날 두 번은 없다
    # 화면(/summary)을 먼저 열어도 같다 — 10/21(수) 운영체제 13:00 수업
    o = service.overview(db, "2026-2", now=NOW.replace(day=22, hour=9))
    assert o["defaultPresent"]["lastRun"]["trigger"] == "daily" and o["defaultPresent"]["lastRun"]["at"] == "2026-10-22T09:00"
    assert o["totals"]["unchecked"] == 0
    # 꺼져 있으면 하지 않는다
    service.set_default_present(db, False, now=NOW.replace(day=22, hour=10))
    assert service.fill_if_new_day(db, NOW.replace(day=23, hour=9)) is None
