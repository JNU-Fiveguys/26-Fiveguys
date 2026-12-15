"""저장소에 넣어 둔 학과 목록(master/departments.json)과 점검 결과(master/status.json) — 실제 파일이 서로 맞는가.

전 학과 범용(요구사항정의서 전역 G7): 프로필에서 고를 수 있는 입학년도(올해부터 10개)의 「교학규정」[별표 1] **모든 줄**을
선택기 기본 목록(숨기지 않은 줄)에서 고를 수 있어야 한다. 학과 목록이나 별표1 을 갱신하고 점검(`python -m student master-audit`)을
다시 돌리지 않았으면 여기서 걸린다. 학교에 접속하지 않는다.
"""
import collections

import pytest

from conftest import REAL_STATUS, _forget

from student import config as C, master, master_audit as A


@pytest.fixture()
def real(monkeypatch):
    """저장소의 스냅숏·점검 결과를 그대로 읽은 선택기 목록 (2026학년도 기준)."""
    if not REAL_STATUS.exists():
        pytest.skip("master/status.json 이 없다 — python -m student master-audit")
    monkeypatch.setattr(C, "LOCAL_MASTER", C.DATA_DIR / "no-such-dir" / "departments.json")
    monkeypatch.setattr(C, "BUNDLED_STATUS", REAL_STATUS)
    monkeypatch.setattr(C, "current_year", lambda: 2026)
    _forget()
    yield master.entries()
    _forget()


def _by_path(entries):
    return {e["path"]: e for e in entries}


def test_every_line_has_a_verdict(real):
    doc = master.status()
    missing = [e["path"] for e in real if e["code"] not in doc["codes"]]
    assert not missing, f"점검 결과에 없는 줄 — 학과 목록을 갱신했으면 master-audit 을 다시 돌린다: {missing[:5]}"
    assert doc["unverified"] == [], "교육과정검색을 끝까지 확인하지 못한 코드가 있다"
    assert doc["latest"] >= 2026 and doc["tableYears"][0] == A.TABLE_FIRST_YEAR
    s = master.summary()
    assert s["count"] + s["hidden"] == s["total"] == len(real) and 0 < s["current"] <= s["count"]


def test_the_verdict_is_what_the_rules_make_of_the_evidence(real):
    """결과 파일의 판정 = (학과 목록 + 별표1 + 파일에 적힌 실측 원본)에 규칙을 돌린 것. 별표1 이 개정되거나 규칙을 고쳤는데
    결과 파일을 다시 만들지 않았으면 여기서 걸린다 — `python -m student master-audit --reclassify`."""
    if not A.CREDITS.exists():
        pytest.skip("F2_Graduation_agent(별표1 데이터)가 없다")
    doc = master.status()
    cur, unknown, before = A.evidence(doc, A.line_codes(real))
    again = A.build(real, A.load_tables(), cur, unknown, master.load(), before)
    changed = {c: (doc["codes"].get(c), f) for c, f in again["codes"].items() if doc["codes"].get(c) != f}
    assert not changed, f"다시 판정하면 달라지는 줄 {len(changed)}개: {list(changed.items())[:3]}"
    assert (again["latest"], again["settledCode"]) == (doc["latest"], doc["settledCode"])


def test_every_table_row_of_the_last_ten_years_is_selectable(real):
    """F2 가 졸업요건을 찾을 때 쓰는 방법 그대로(credits.find) — 그 해 별표1 의 줄마다 그것을 고르게 되는 줄이 기본 목록에 있다."""
    shown = [e for e in real if e["status"] != "old"]
    cov = A.coverage(shown, range(2017, master.status()["latest"] + 1))
    if cov is None:
        pytest.skip("F2_Graduation_agent(별표1 데이터)가 없다")
    assert len(cov) >= 10
    for year, (places, covered, missing) in cov.items():
        assert covered == places, f"{year}학년도 별표1 {places}곳 중 {covered}곳만 고를 수 있다 — 빠진 곳: {missing}"


# 별표1 을 읽다가 이름이 깨진 줄 — 자리를 글자 그대로는 맞출 수 없어, 실제로 그 자리인 줄을 적어 둔다.
# (F2 의 credits.find 는 '그 해에 하나뿐인 전공 이름'으로 이 줄들을 찾는다. 별표1 데이터가 고쳐지면 여기서 지운다)
TABLE_GLITCHES = {
    ("터공학부", "전기및반도체공학전공"): ("전기전자통신컴퓨터공학부", "전기및반도체공학전공"),     # 2017·2018학년도 — 학부 이름 앞이 잘렸다
    ("터공학부", "전자통신공학전공"): ("전기전자통신컴퓨터공학부", "전자통신공학전공"),
    ("터공학부", "컴퓨터공학전공"): ("전기전자통신컴퓨터공학부", "컴퓨터공학전공"),
    ("", "디지털헬스케어전공"): ("헬스케어메디컬공학부", "디지털헬스케어전공"),                     # 2021·2022학년도 — 학부 칸이 비었다
    ("", "바이오헬스케어전공"): ("헬스케어메디컬공학부", "바이오헬스케어전공"),
}


def test_every_table_place_has_its_own_line(real):
    """위의 덮임은 느슨한 이름 맞추기(그 해에 하나뿐인 전공 이름 · 학부 줄로 대신)로 잰다 — 다른 학부의 줄로도 '덮였다'가 될 수 있다.
    여기서는 엄격하게: 별표1 의 자리마다 **학부 이름까지 같은 바로 그 자리**의 줄이 기본 목록에 있고, 그 줄이 그 해까지 신입생을 받은 것으로
    판정돼 있다(옛 코드가 자리를 차지하고 지금 코드가 숨는 일이 없다)."""
    if not A.CREDITS.exists():
        pytest.skip("F2_Graduation_agent(별표1 데이터)가 없다")
    doc = master.status()
    tables = A.load_tables()
    last = {e["code"]: doc["codes"][e["code"]].get("last") or 0 for e in real}
    shown = [e for e in real if e["status"] != "old"]
    total, missing = 0, []
    for year in range(2017, doc["latest"] + 1):
        held = {A.place(e) for e in shown if last[e["code"]] >= year}
        places = {("", u) for u in tables[year]["units"]} | tables[year]["majors"]
        total += len(places)
        missing += [(year, p) for p in sorted(places) if TABLE_GLITCHES.get(p, p) not in held]
    assert total > 1500 and not missing, f"별표1 의 자리 {total}곳 중 제 줄이 없는 곳 {len(missing)}: {missing[:10]}"
    unused = [p for p in TABLE_GLITCHES if not any(p in ({("", u) for u in t["units"]} | t["majors"]) for t in tables.values())]
    assert not unused, f"별표1 이 고쳐졌다 — TABLE_GLITCHES 에서 지운다: {unused}"


def test_hidden_lines_are_the_ones_measured_as_old(real):
    by = _by_path(real)

    def st(path):
        e = by[path]
        return e["status"], e["until"], e["why"]

    # 같은 이름의 옛 코드 — 교과목이 나오는 코드만 남는다
    assert st("사회과학대학 › 행정학과") == ("current", None, None)
    assert st("법과대학 › 행정학과") == ("old", None, "dup") and st("문화사회과학대학 › 행정학과") == ("old", None, "dup")
    assert st("간호대학 › 간호학과")[0] == "current" and st("의과대학 › 간호학과") == ("old", None, "dup")
    assert st("자연과학대학 › 생명과학기술학부 › 생명과학전공")[0] == "current"
    assert st("직할학부 › 생명과학기술학부 › 생명과학전공") == ("old", None, "dup")
    assert st("AI융합대학 › 로봇공학융합전공")[0] == "current" and st("융합전공 › 융합전공 › 로봇공학융합전공")[2] == "dup"
    # 옛 학부 아래 같은 이름의 전공 — 학부 이름까지 같아야 그 전공이다
    assert st("사범대학 › 특수교육학부 › 유아특수교육전공")[0] == "current"
    assert st("사범대학 › 교육학부 › 유아특수교육전공")[0] == "old"
    assert st("자연과학대학 › 화학과")[0] == "current" and st("자연과학대학 › 분자생명과학계열 › 화학과")[0] == "old"
    # 학생 소속이 아닌 조직 · 묶음 이름
    assert st("의과대학 › 의학과 › 내과학교실") == ("old", None, "org") and st("의과대학 › 의학과 › 감염내과") == ("old", None, "org")
    assert st("의과대학 › 의학도서관") == ("old", None, "org") and st("연계전공 › 연계전공") == ("old", None, "org")
    assert by["의과대학 › 의학과"]["status"] == "current" and by["의과대학 › 의학과"]["note"] is None
    # 재학생용 — 신입생은 더 받지 않지만 최근 10년 안에 받았던 곳
    assert st("공학대학 › 기계설계공학부 › 기계설계공학전공") == ("past", 2022, None)
    assert st("사회과학대학 › 신문방송학과") == ("past", 2023, None)
    # 다음 학년도 신설(2027학년도 모집요강의 광역 모집단위) — 표도 교육과정도 아직 없지만 숨기지 않는다
    for path in ("공과대학 › 에너지공학부", "공학대학 › 전기전자컴퓨터공학계열", "수산해양대학 › 해양수산자율전공계열"):
        assert st(path) == ("current", None, None) and by[path]["upcoming"], path
    # 만든 지 얼마 안 된 번호('작년 표에도 있고 작년 교과목도 있던 코드'보다 뒤)는 근거가 쌓일 시간이 없었다 — 숨기지 않는다
    assert st("공학대학 › 융합산업학과") == ("current", None, None) and by["공학대학 › 융합산업학과"]["upcoming"]
    assert master.status()["settledCode"] == "30001364"             # 국제개발협력학융합전공 — 2025 표·2025 교과목 둘 다 있는 가장 늦은 번호
    # 예전 번호를 다시 쓰는 신설(2027학년도 공학대학 컴퓨터공학과 — 번호는 2011년 것) — 목록에 처음 올라온 날(since)로 새 줄임을 안다
    # (같은 이름으로 며칠 있다 목록에서 사라진 번호 30001391 이 retired 로 남아 있어, 길이 아니라 코드로 본다)
    renewed, dropped = master.find("30000861"), master.find("30001391")
    assert renewed["path"] == dropped["path"] == "공학대학 › 컴퓨터공학과"
    assert (renewed["status"], renewed["upcoming"], renewed["since"]) == ("current", True, "2026-11-27")
    assert (dropped["status"], dropped["why"]) == ("old", "gone")
    # 표에는 그 이름이 없어도 올해 교과목이 있으면 고를 수 있다 (별표1 에는 '의학과'로만 적힌다)
    assert by["의과대학 › 의학과(6년제)"]["status"] == "current"
    # 자기설계전공(`자율전공학부(○○)` 54줄)은 표에도 교육과정에도 없어 살아 있는지 알 길이 없다 — 숨긴다(미결 C2-Q5).
    # 번호가 가장 최근 것 하나(공학과디자인 30001372)만 '만든 지 얼마 안 된 번호'라 보인다
    own = [e for e in real if e["department"] == "자율전공학부" and (e["major"] or "").startswith("자율전공학부(")
           and e["major"] not in ("자율전공학부(1년)", "자율전공학부(4년)")]
    assert len(own) == 54 and [e["major"] for e in own if e["status"] != "old"] == ["자율전공학부(공학과디자인)"]
    assert {e["why"] for e in own if e["status"] == "old"} == {"none"}
    # 뒤를 이은 코드 — 옛 코드의 교과목은 2023학년도에서 끊겼고 같은 이름의 새 코드가 그 뒤에 생겼다(1학년 과정이라 교과목이 없다).
    # 새 코드를 '같은 이름의 옛 코드'로 숨기면 올해 신입생의 소속이 예전 학과가 된다
    assert st("직할학부 › 자율전공학부(1년)") == ("current", None, None)
    assert st("직할학부 › 자율전공학부 › 자율전공학부(1년)") == ("past", 2023, None)
    assert master.find_by_names("직할학부", "자율전공학부(1년)")["code"] == "30001365"


def test_one_current_line_per_place(real):
    """'지금 모집'인 줄 가운데 별표1 의 같은 자리를 두 줄이 차지하는 곳이 없다 — 같은 이름의 줄은 지금 코드 하나만 남는다.
    (둘 다 교과목이 없어 가릴 수 없는 곳이 생기면 둘 다 남는다 — 그때는 이 수를 올리고 구현 메모에 적는다.)"""
    groups = collections.defaultdict(list)
    for e in real:
        if e["status"] == "current":
            groups[A.place(e)].append(e["path"])
    twice = {"›".join(x for x in pl if x): paths for pl, paths in groups.items() if len(paths) > 1}
    assert not twice, twice
