"""학과 마스터 — 교육과정검색 select 읽기 · 계층 되살리기 · 펼친 목록 · 옛 코드 보존 · 줄 상태(지금 모집/최근 모집/예전)."""
import copy

from conftest import MASTER, write_master

from student import master
from student.master_crawl import build_departments, parse_selects

PAGE = """<select name="x" id="ctl00_ctl00_ContentPlaceHolder1_PageContent_ddl_sch_COLL">
<option value="">선택하세요</option><option selected value="30001229">AI융합대학</option>
<option value="20000150">[광주]일반대학원 석사과정</option></select>
<select id="ctl00_ctl00_ContentPlaceHolder1_PageContent_ddl_sch_DEPT"><option value="">선택하세요</option>
<option value="30001231">로봇공학융합전공 로봇공학융합전공</option><option value="30001230">로봇공학융합전공</option>
<option value="30001265">인공지능학부</option><option value="30001266">인공지능학부 소프트웨어전공</option>
<option value="30001267">인공지능학부  인공지능전공</option><option value="30001264">빅데이터융합학과</option></select>"""

# 같은 이름이 옛 조직의 코드로 남아 있는 모양 (실제 마스터의 행정학과·화학과·의학과 교실을 줄인 것)
DUPLICATES = {
    "updatedAt": "2026-09-28T00:00:00", "year": 2026,
    "colleges": [
        {"code": "30000377", "name": "법과대학", "departments": [{"code": "30000382", "name": "행정학과", "majors": []}]},
        {"code": "30000309", "name": "사회과학대학", "departments": [
            {"code": "30000657", "name": "행정학과", "majors": []},
            {"code": "30000316", "name": "신문방송학과", "majors": []},
            {"code": "30001337", "name": "미디어커뮤니케이션학과", "majors": []}]},
        {"code": "30000471", "name": "의과대학", "departments": [
            {"code": "30000476", "name": "의학과", "majors": [{"code": "30000486", "name": "내과학교실"}]},
            {"code": "40000114", "name": "의학도서관", "majors": []}]},
        {"code": "30000454", "name": "경영대학", "departments": [
            {"code": "30000467", "name": "경제학부", "majors": [{"code": "30000468", "name": "경제학전공"}]}]},
        {"code": "30000088", "name": "공과대학", "departments": [
            {"code": "30000142", "name": "공업화학과", "majors": []},
            {"code": "30001388", "name": "에너지공학부", "majors": []}]},
    ],
}
FACTS = {
    "30000382": {"last": None, "why": "dup"},                       # 법과대학 행정학과 — 같은 이름의 옛 코드
    "30000657": {"last": 2026, "table": [2011, 2026], "cur": 2026},
    "30000316": {"last": 2023, "table": [2011, 2023], "cur": 2023},  # 2023학년도까지 모집 → 재학생용
    "30001337": {"last": 2026, "table": [2024, 2026], "cur": 2026},
    "30000476": {"last": 2026, "table": [2011, 2026]},
    "30000486": {"last": None, "why": "org"},
    "40000114": {"last": None, "why": "org"},
    "30000467": {"last": 2026, "table": [2011, 2026], "cur": 2026},
    "30000468": {"last": 2019, "table": [2011, 2019]},               # 전공을 없앤 학부의 예전 전공
    "30000142": {"last": None, "why": "none"},
    "30001388": {"last": None, "new": True},                          # 다음 학년도 신설 — 표도 교육과정도 아직 없다
}


def test_parse_and_build():
    sel = parse_selects(PAGE)
    assert sel["COLL"] == [("30001229", "AI융합대학"), ("20000150", "[광주]일반대학원 석사과정")]
    depts = {d["name"]: d for d in build_departments(sel["DEPT"])}
    assert [m["name"] for m in depts["인공지능학부"]["majors"]] == ["소프트웨어전공", "인공지능전공"]
    assert depts["로봇공학융합전공"]["majors"] == [{"code": "30001231", "name": "로봇공학융합전공"}]
    assert depts["빅데이터융합학과"]["majors"] == []


def test_entries_and_find(db):
    paths = [e["path"] for e in master.entries()]
    assert "AI융합대학 › 인공지능학부" in paths                       # 전공 배정 전
    assert "AI융합대학 › 인공지능학부 › 인공지능전공" in paths
    assert "AI융합대학 › 로봇공학융합전공" in paths                   # 같은 이름 전공은 한 번만
    assert "AI융합대학 › 로봇공학융합전공 › 로봇공학융합전공" not in paths
    assert master.find("30001265", "30001267")["major"] == "인공지능전공"
    assert master.find("30001265")["majorCode"] is None
    assert master.find("30001230")["majorCode"] == "30001231"       # 전공 하나뿐 → 그 줄
    assert master.find("99999999") is None
    assert master.find_by_names("AI융합대학", "인공지능학부")["deptCode"] == "30001265"
    assert master.find_by_names(None, "컴퓨터공학과")["collegeCode"] == "30000088"


def test_merge_retired_keeps_old_codes():
    new = copy.deepcopy(MASTER)
    new["colleges"][0]["departments"][0]["majors"].pop()            # 인공지능전공이 사라짐
    new["colleges"].pop()                                            # 공과대학이 사라짐
    merged = master.merge_retired(new, MASTER)
    ai = merged["colleges"][0]["departments"][0]
    assert {"code": "30001267", "name": "인공지능전공", "retired": True} in ai["majors"]
    assert merged["colleges"][-1]["code"] == "30000088" and merged["colleges"][-1]["retired"]


def test_merge_marks_newly_listed_codes(db):
    """갱신 때 새로 보인 학과·전공에는 처음 본 날(since)을 적는다 — 다음 갱신에도 그대로 이어진다."""
    new = copy.deepcopy(MASTER)
    new["updatedAt"] = "2026-11-27T22:18:05"
    new["colleges"][0]["departments"][0]["majors"].append({"code": "30001336", "name": "정보보안전공"})
    new["colleges"][1]["departments"].append({"code": "30000861", "name": "전자통신공학과", "majors": []})   # 예전 번호를 다시 쓰는 줄
    merged = master.merge_retired(new, MASTER)
    ai = merged["colleges"][0]["departments"][0]
    assert "since" not in ai and [m.get("since") for m in ai["majors"]] == [None, None, "2026-11-27"]
    assert merged["colleges"][1]["departments"][-1]["since"] == "2026-11-27"
    later = copy.deepcopy(MASTER)                                    # 다음에 받은 목록(since 는 받은 것에 없다)
    later["updatedAt"] = "2027-03-02T09:00:00"
    later["colleges"][0]["departments"][0]["majors"].append({"code": "30001336", "name": "정보보안전공"})
    later["colleges"][1]["departments"].append({"code": "30000861", "name": "전자통신공학과", "majors": []})
    again = master.merge_retired(later, merged)
    assert again["colleges"][0]["departments"][0]["majors"][-1]["since"] == "2026-11-27"
    write_master(merged)
    assert master.find("30000861")["since"] == "2026-11-27" and master.find("30000150")["since"] is None
    assert master.find("30001265", "30001336")["since"] == "2026-11-27"


def test_update_snapshot_merges_into_the_bundled_file(db, tmp_path, monkeypatch):
    """개발자용 `master-sync --snapshot` — 저장소 스냅숏을 새 목록으로 바꾸되 사라진 코드는 retired, 새 코드는 since 로 남긴다."""
    import json

    from student import config as C
    snap = tmp_path / "departments.json"
    snap.write_text(json.dumps(MASTER, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(C, "BUNDLED_MASTER", snap)
    new = copy.deepcopy(MASTER)
    new["updatedAt"] = "2026-11-27T22:18:05"
    new["colleges"][1]["departments"] = [{"code": "30000861", "name": "전자통신공학과", "majors": []}]   # 컴퓨터공학과가 사라지고 새 줄이 생김
    merged = master.update_snapshot(new)
    saved = json.loads(snap.read_text(encoding="utf-8"))
    assert saved == merged and saved["updatedAt"] == "2026-11-27T22:18:05"
    depts = {d["code"]: d for d in saved["colleges"][1]["departments"]}
    assert depts["30000861"]["since"] == "2026-11-27" and depts["30000150"]["retired"] is True
    snap.unlink()                                                    # 스냅숏이 없으면 받은 그대로
    assert "since" not in master.update_snapshot(copy.deepcopy(MASTER))["colleges"][1]["departments"][0]


# ── 줄 상태 (C2-R12) ─────────────────────────────────────────

def test_without_audit_every_line_is_selectable(db):
    """점검 결과가 없으면 예전처럼 모두 보인다 — 파일이 없다고 선택기가 비면 안 된다."""
    es = master.entries()
    assert {e["status"] for e in es} == {"current"} and not any(e["retired"] for e in es)
    assert master.summary()["count"] == len(es) == master.summary()["total"] and master.summary()["hidden"] == 0
    assert master.find("30001265")["note"] == "전공 배정 전"


def test_broken_audit_file_is_ignored(db):
    """결과 파일이 깨졌거나 모양이 다르면 없는 것으로 본다 — 선택기가 죽지 않는다."""
    from conftest import _forget
    from student import config as C
    try:
        for text in ("{반쯤 쓴", '["codes"]', '{"latest": 2026, "codes": ["30001265"]}', '{"codes": {"30001265": 2026}}',
                     '{"latest": "2026", "codes": {}}', '{"latest": true, "codes": {}}',                 # 기준 해가 숫자가 아니다
                     '{"latest": 2026, "codes": {"30001265": {"last": "2026"}}}',                         # 학년도가 글자다
                     '{"latest": 2026, "codes": {"30001265": {"last": 2026}, "30000150": null}}'):
            C.BUNDLED_STATUS.write_text(text, encoding="utf-8")
            _forget()
            assert master.status() == {} and {e["status"] for e in master.entries()} == {"current"}, text
            assert master.summary()["hidden"] == 0
    finally:
        C.BUNDLED_STATUS.unlink(missing_ok=True)
        _forget()


def test_audit_file_that_cannot_be_read_right_now_is_read_again(db, set_status, monkeypatch):
    """점검 도구가 결과 파일을 바꾸는 순간에 읽으면 실패할 수 있다 — 그때는 '모두 보인다'로 답하되 굳히지 않고, 다음에 다시 읽는다
    (파일의 고친 시각은 그대로라, 굳히면 앱을 다시 켤 때까지 예전 줄이 모두 보인다)."""
    from pathlib import Path

    from student import config as C
    write_master(DUPLICATES)
    set_status(FACTS)
    read_text, busy = Path.read_text, {"on": True}

    def flaky(self, *a, **k):
        if busy["on"] and self == C.BUNDLED_STATUS:
            raise PermissionError("다른 프로세스가 쓰는 중")
        return read_text(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", flaky)
    assert master.status() == {} and master.find("30000382")["status"] == "current"
    busy["on"] = False
    assert master.find("30000382")["status"] == "old" and master.status()["latest"] == 2026


def test_status_tiers(db, set_status):
    write_master(DUPLICATES)
    set_status(FACTS)
    by = {e["path"]: e for e in master.entries()}

    def st(path):
        e = by[path]
        return e["status"], e["until"], e["why"]

    assert st("사회과학대학 › 행정학과") == ("current", None, None)
    assert st("법과대학 › 행정학과") == ("old", None, "dup")                     # 같은 이름의 옛 코드
    assert st("사회과학대학 › 신문방송학과") == ("past", 2023, None)             # 재학생이 고른다
    assert st("의과대학 › 의학과 › 내과학교실") == ("old", None, "org")
    assert st("의과대학 › 의학도서관") == ("old", None, "org")
    assert st("공과대학 › 공업화학과") == ("old", None, "none")
    assert st("공과대학 › 에너지공학부") == ("current", None, None)              # 새 코드는 숨기지 않는다
    assert [e["path"] for e in master.entries() if e["upcoming"]] == ["공과대학 › 에너지공학부"]      # 화면에 '(신설)'
    assert st("경영대학 › 경제학부 › 경제학전공") == ("past", 2019, None)
    assert [e["path"] for e in master.entries() if e["retired"]] == [
        "법과대학 › 행정학과", "의과대학 › 의학과 › 내과학교실", "의과대학 › 의학도서관", "공과대학 › 공업화학과"]
    # '전공 배정 전'은 지금 고를 전공이 있는 학부에만 — 의학과 아래는 교실뿐이고 경제학부는 전공을 없앴다
    assert by["의과대학 › 의학과"]["note"] is None and by["경영대학 › 경제학부"]["note"] is None
    s = master.summary()
    assert (s["count"], s["current"], s["hidden"], s["total"]) == (7, 5, 4, 11)
    assert (s["checkedAt"], s["checkedYear"]) == ("2026-11-27", 2026)


def test_old_lines_still_resolve_by_code(db, set_status):
    """숨긴 줄도 코드로는 찾는다 — 옛 코드로 저장된 프로필이 깨지지 않게 (C2-R10)."""
    write_master(DUPLICATES)
    set_status(FACTS)
    assert master.find("30000382")["path"] == "법과대학 › 행정학과"
    assert master.find("30000476", "30000486")["major"] == "내과학교실"
    assert master.by_code("40000114")["retired"] is True


def test_past_becomes_old_as_years_pass(db, set_status, monkeypatch):
    """past 는 '프로필에서 고를 수 있는 입학년도(올해부터 10개)' 안에 모집한 곳 — 해가 지나면 저절로 old 가 된다."""
    from student import config as C
    write_master(DUPLICATES)
    set_status(FACTS)
    line = lambda: master.find("30000316")                          # noqa: E731  2023학년도까지 모집
    assert (line()["status"], line()["until"]) == ("past", 2023)
    monkeypatch.setattr(C, "current_year", lambda: 2032)             # 고를 수 있는 입학년도 2023~2032
    assert line()["status"] == "past"
    monkeypatch.setattr(C, "current_year", lambda: 2033)             # 2024~2033
    assert (line()["status"], line()["until"], line()["why"]) == ("old", 2023, "closed")
    # 지금 모집하는 곳은 점검이 본 마지막 해(latest) 기준이라, 점검을 다시 하기 전까지 그대로 current 다
    assert master.find("30000657")["status"] == "current"


def test_codes_newer_than_the_audit_stay_visible(db, set_status):
    """점검 뒤에 '학과 목록 갱신'으로 생긴 코드는 근거가 없으니 숨기지 않는다 — 이름이 조직이면 숨긴다."""
    doc = copy.deepcopy(DUPLICATES)
    doc["colleges"][-1]["departments"] += [{"code": "30001401", "name": "양자공학과", "majors": []},
                                           {"code": "30001402", "name": "공학교육원", "majors": []}]
    write_master(doc)
    set_status(FACTS)
    assert master.find("30001401")["status"] == "current"
    assert (master.find("30001402")["status"], master.find("30001402")["why"]) == ("old", "org")


def test_gone_from_the_list_is_old(db, set_status):
    """갱신 때 목록에서 사라져 retired 로 남긴 코드 (C2-R10)."""
    doc = copy.deepcopy(DUPLICATES)
    doc["colleges"][1]["departments"][0]["retired"] = True           # 사회과학대학 행정학과가 목록에서 사라졌다면
    write_master(doc)
    set_status(FACTS)
    e = master.find("30000657")
    assert (e["status"], e["why"], e["retired"]) == ("old", "gone", True)


def test_find_by_names_prefers_the_current_code(db, set_status):
    """학사정보시스템의 '주전공'을 마스터 줄로 — 같은 이름이면 지금 코드로."""
    write_master(DUPLICATES)
    set_status(FACTS)
    assert master.find_by_names(None, "행정학과")["deptCode"] == "30000657"         # 예전에는 둘이라 못 정했다
    assert master.find_by_names("사회과학대학", "행정학과")["deptCode"] == "30000657"
    assert master.find_by_names("법과대학", "행정학과")["deptCode"] == "30000382"   # 학사시스템이 그 단과대라고 하면 그 줄
    assert master.find_by_names(None, "신문방송학과")["deptCode"] == "30000316"     # 재학생용 줄
    assert master.find_by_names(None, "공업화학과")["deptCode"] == "30000142"       # 예전 줄뿐이면 그것
    assert master.find_by_names(None, "없는학과") is None
    doc = copy.deepcopy(DUPLICATES)                                               # 지금 코드가 둘이면 정하지 않는다
    doc["colleges"][0]["departments"][0]["code"] = "30009999"
    write_master(doc)
    set_status({**FACTS, "30009999": {"last": 2026}})
    assert master.find_by_names(None, "행정학과") is None


def test_find_by_names_takes_enrolled_lines_before_new_ones(db, set_status):
    """가져오기를 하는 사람은 이미 재학생이다 — 같은 이름으로 다음 학년도 신설 줄이 생겨도(예전 번호를 다시 쓰기도 한다) 재학생용 줄이 먼저다.
    목록에서 사라진 줄은 보지 않는다."""
    doc = copy.deepcopy(DUPLICATES)
    doc["colleges"][-1]["departments"].append({"code": "30000861", "name": "신문방송학과", "majors": [], "since": "2026-11-27"})
    write_master(doc)
    facts = {**FACTS, "30000861": {"last": None, "new": True}}
    set_status(facts)
    assert master.find("30000861")["upcoming"] is True
    assert master.find_by_names(None, "신문방송학과")["deptCode"] == "30000316"     # 2023학년도까지 모집한 줄 — 신설 줄보다 먼저
    assert master.find_by_names("공과대학", "신문방송학과")["deptCode"] == "30000861"  # 학사시스템이 그 단과대라고 하면 그 줄
    assert master.find_by_names(None, "에너지공학부")["deptCode"] == "30001388"     # 신설 줄뿐이면 그것
    doc["colleges"][1]["departments"][1]["retired"] = True                        # 신문방송학과(30000316)가 목록에서 사라졌다면
    write_master(doc)
    set_status(facts)
    assert master.find("30000316")["why"] == "gone"
    assert master.find_by_names(None, "신문방송학과")["deptCode"] == "30000861"     # 남은 줄로
    assert master.find_by_names("사회과학대학", "신문방송학과")["deptCode"] == "30000861"
