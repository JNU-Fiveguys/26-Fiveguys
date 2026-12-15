"""가져오기 작업의 배관 — 종료 코드별 처리 · 저장 · 프로필 넘기기 · 성적 파일 삭제.
실제 학사정보시스템에는 접속하지 않는다 (C.run_group 을 가짜로 바꾼다)."""
import json
import subprocess

import pytest

from graduation import config as C, jobs, service, store

DOC = {"fetchedAt": "2026-09-28T10:00:00",
       "courses": [{"year": 2024, "semester": "1", "rawCategory": "전필", "code": "CIS3001", "name": "자료구조",
                    "grade": "A0", "credits": 3.0}],
       "profile": {"gpa": {"value": 3.5, "scale": 4.5, "basis": "전체"}, "earned_credits": 3}}


@pytest.fixture()
def fake_run(monkeypatch, db):
    calls = {}

    def install(code: int, doc=DOC):
        def run(cmd, **kw):
            calls["cmd"] = cmd
            if code == 0:
                C.IMPORT_OUT.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, code)
        monkeypatch.setattr(C, "run_group", lambda cmd, timeout, **kw: run(cmd, **kw).returncode)
        return calls
    yield install
    jobs.on_profile = None
    jobs.on_change = None
    with jobs._lock:
        jobs._state["import"].update(running=False, startedAt=None)


def test_import_ok_saves_courses_and_hands_profile_to_c2(fake_run):
    calls = fake_run(0)
    got = {}
    jobs.on_profile = lambda p: got.update(p) or {"changed": ["gpa"]}
    st = jobs.run_import_blocking()
    assert st["ok"] and st["result"]["count"] == 1 and st["result"]["profile"] == {"changed": ["gpa"]}
    assert got["gpa"]["value"] == 3.5
    assert calls["cmd"][3:5] == ["-m", "graduation.hakstd"]
    assert not C.IMPORT_OUT.exists()                              # 성적이 담긴 파일은 남기지 않는다
    with store.connect() as con:
        assert [c["name"] for c in service.load_courses(con)] == ["자료구조"]


def test_import_login_required(fake_run):
    fake_run(2)
    st = jobs.run_import_blocking()
    assert st["ok"] is False and st["needLogin"]


def test_import_format_change_keeps_previous_courses(fake_run):
    with store.connect() as con:
        service.apply_import(con, DOC["courses"])
    fake_run(1)
    st = jobs.run_import_blocking()
    assert st["ok"] is False and "형식 변경" in st["error"]
    with store.connect() as con:
        assert len(service.load_courses(con)) == 1                # 이전 이수 내역은 그대로


def test_freshman_with_no_courses_is_not_a_failure(fake_run):
    """첫 학기 신입생 — 학사정보시스템에 이수한 과목이 한 건도 없다. 예전에는 '형식 변경 의심'으로 실패했다 (전역 G7)."""
    fake_run(0, {"fetchedAt": "2026-03-10T10:00:00", "courses": [], "grid": {"state": "empty", "skipped": 0, "pages": 1},
                 "profile": {"grade": 1}})
    st = jobs.run_import_blocking()
    assert st["ok"] and st["result"]["count"] == 0 and st["result"]["empty"] is True
    with store.connect() as con:
        assert service.load_courses(con) == [] and store.get_meta(con, "imported_at")


def test_empty_result_never_wipes_existing_courses(fake_run):
    with store.connect() as con:
        service.apply_import(con, DOC["courses"])
    fake_run(0, {"fetchedAt": "2026-03-10T10:00:00", "courses": [], "grid": {"state": "empty", "skipped": 0, "pages": 1}, "profile": {}})
    st = jobs.run_import_blocking()
    assert st["ok"] is False and "그대로" in st["error"]
    with store.connect() as con:
        assert len(service.load_courses(con)) == 1


def test_curriculum_job_keeps_empty_codes_and_still_gets_the_rest(monkeypatch, db):
    """전공 코드에 교과목이 없어도(학부 코드에만 편성) 작업이 실패하지 않고, '없음'을 남겨 다시 받으라고 되풀이하지 않는다."""
    def crawl(college, code, year, http=None, log=print):
        courses = [] if code == "m9" else [{"category": "전필", "name": "개론", "code": "X1", "credits": 3}]
        return {"code": code, "collegeCode": college, "year": year, "fetchedAt": jobs.datetime.now().isoformat(), "courses": courses}
    monkeypatch.setattr(jobs.curriculum, "crawl", crawl)
    monkeypatch.setattr(jobs.curriculum, "Http", lambda: None)
    try:
        jobs._run_curriculum("c9", ["d9", "m9"], 2026)
        st = jobs.state("curriculum")
        assert st["ok"] and st["result"]["codes"] == [{"code": "d9", "count": 1}] and st["result"]["empty"] == ["m9"]
        cs = service.curriculum_state({"collegeCode": "c9", "deptCode": "d9", "majorCode": "m9", "admissionYear": 2026})
        assert cs["missing"] == [] and cs["have"] == ["d9", "m9"]
    finally:
        for code in ("d9", "m9"):
            (C.LOCAL_CURRICULUM / code / "2026.json").unlink(missing_ok=True)
        with jobs._lock:
            jobs._state["curriculum"].update(running=False, startedAt=None)


def test_auto_curriculum_is_off_in_tests_and_throttled(monkeypatch):
    p = {"collegeCode": "c9", "deptCode": "d8", "majorCode": None, "admissionYear": 2026}
    assert jobs.auto_curriculum(p) is None                        # F2_AUTOSYNC=off (conftest) — 학교 서버에 요청하지 않는다
    started = []
    monkeypatch.setattr(C, "autosync_enabled", lambda: True)
    monkeypatch.setattr(jobs, "start_curriculum", lambda college, codes, year: started.append((college, codes, year)) or {"running": True})
    jobs._auto_tried.clear()
    assert jobs.auto_curriculum(p) == {"running": True} and started == [("c9", ["d8"], 2026)]
    assert jobs.auto_curriculum(p) is None and len(started) == 1  # 같은 대상은 한동안 다시 시도하지 않는다
    assert jobs.auto_curriculum(None) is None
    jobs._auto_tried.clear()


def test_profile_callback_failure_does_not_undo_courses(fake_run):
    fake_run(0)

    def boom(_):
        raise RuntimeError("C2 가 잠겨 있음")
    jobs.on_profile = boom
    st = jobs.run_import_blocking()
    assert st["ok"] and "error" in st["result"]["profile"]
