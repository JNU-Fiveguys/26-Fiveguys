"""학과 마스터 — 읽기·찾기·갱신 (C2 4절 departments.json, C2-R01·R02·R10·R12). 표준 라이브러리만.

파일 셋
  master/departments.json       저장소에 넣어 두는 스냅숏 (처음 실행에도 네트워크 없이 뜬다, 5-2 '오프라인')
  data/master/departments.json  '학과 목록 갱신'으로 내려받은 것 — 있으면 이것을 쓴다
  master/status.json            줄마다 '언제까지 신입생을 받은 곳인가' — master_audit.py 가 실측해 만든다 (C2-R12)
갱신할 때 새 목록에서 사라진 학과·전공은 지우지 않고 retired=true 로 남긴다 (C2-R10 — 옛 코드로 저장된 프로필이 깨지지 않게).

화면(학과 선택기)에는 계층을 펼친 목록(entries)을 준다. 한 줄 = 고를 수 있는 한 곳.
  - 전공이 여러 개인 학부: '인공지능학부 (전공 배정 전)' 한 줄 + 전공마다 한 줄
  - 전공이 학과 이름과 같은 하나뿐(융합전공 등): 한 줄 (전공 코드는 저장하되 이름은 한 번만)
  - 전공이 없는 학과: 한 줄

줄마다 상태(status) — 교육과정검색은 지금까지 있었던 코드를 모두 주므로, 고를 만한 줄과 옛 줄을 가려 준다 (2026-11-27, 전역 G7)
  current  지금 신입생을 받는 곳 (올해 별표1·교육과정에 있다 · 다음 학년도 신설은 upcoming=true)
  past     신입생은 더 받지 않지만 최근 10년 안에 받았던 곳 — 재학생이 고른다. until = 마지막으로 받은 학년도
  old      그보다 전에 없어진 곳 · 같은 이름의 옛 코드 · 학생 소속이 아닌 조직(교실·도서관) · 목록에서 사라진 코드.
           선택기는 기본으로 숨기되(retired=true) **코드로는 계속 찾는다** — 이미 저장된 프로필이 깨지지 않게 (C2-R10)
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Optional

from . import config as C

NOT_DEPARTMENT = re.compile(r"사업단|센터|공장|연구소|연구원|위원회|\(주\)|교직부")
# 교육과정 DB 에 학과·전공처럼 섞여 있지만 학생 소속이 아닌 조직 — 의학과 아래 '○○학교실'·'○○내과', 도서관, 연수원 …
# (위의 NOT_DEPARTMENT 는 목록에서 아예 빼지만, 이쪽은 숨기기만 한다 — 실수로라도 저장된 코드가 있으면 계속 읽혀야 한다)
ORG_NAME = re.compile(r"도서관|연수원|교육원|준비단|교실$|내과$")
ADMISSION_YEARS = 10                   # 프로필에서 고를 수 있는 입학년도 수 (올해부터 거슬러 — 화면의 입학년도 선택지와 같다)
NOTE_UNASSIGNED = "전공 배정 전"

_lock = threading.Lock()
_cache: dict = {"mtime": None, "path": None, "data": None, "entries": None, "key": None}
_status: dict = {"sig": None, "doc": {}}


def _path() -> Path:
    return C.LOCAL_MASTER if C.LOCAL_MASTER.exists() else C.BUNDLED_MASTER


def _load() -> tuple[dict, tuple]:
    """(마스터 dict, 그 파일의 서명 = (경로, 고친 시각)). 둘을 한 번에 돌려준다 — 서명을 나중에 따로 읽으면 그 사이 다른 스레드가
    새 파일을 읽어, 옛 데이터로 만든 목록이 새 서명으로 캐시될 수 있다('학과 목록 갱신'이 끝나는 순간)."""
    p = _path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {"updatedAt": None, "year": None, "colleges": []}, (str(p), None)
    with _lock:
        if _cache["path"] != p or _cache["mtime"] != mtime:
            _cache.update(path=p, mtime=mtime, data=json.loads(p.read_text(encoding="utf-8")), entries=None)
        return _cache["data"], (str(p), mtime)


def load() -> dict:
    """마스터 dict (파일이 바뀌었으면 다시 읽는다). 둘 다 없으면 빈 마스터."""
    return _load()[0]


def source() -> str:
    return "local" if C.LOCAL_MASTER.exists() else ("bundled" if C.BUNDLED_MASTER.exists() else "none")


def _year(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _valid(doc) -> dict:
    """모양이 맞는 점검 결과만 쓴다 — 아니면 없는 것으로 본다(선택기가 죽는 것보다 모두 보이는 편이 낫다)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("codes"), dict) or not _year(doc.get("latest")):
        return {}
    for fact in doc["codes"].values():
        if not isinstance(fact, dict) or not (fact.get("last") is None or _year(fact["last"])):
            return {}
    return doc


def _read_status() -> tuple[dict, tuple]:
    """(점검 결과, 그 파일의 서명). 읽다가 실패하면(점검 도구가 파일을 바꾸는 순간) 빈 결과를 주되 굳히지 않는다 — 다음에 다시 읽는다."""
    p = C.BUNDLED_STATUS
    try:
        sig = (str(p), p.stat().st_mtime)
    except OSError:
        sig = (str(p), None)
    with _lock:
        if _status["sig"] != sig:
            doc: dict = {}
            if sig[1] is not None:
                try:
                    doc = json.loads(p.read_text(encoding="utf-8"))
                except OSError:
                    return {}, (str(p), "unreadable")
                except ValueError:
                    doc = {}
            _status.update(sig=sig, doc=_valid(doc))
        return _status["doc"], sig


def status() -> dict:
    """점검 결과(master/status.json). 없거나 깨졌으면 빈 dict — 그러면 조직 이름만 빼고 모든 줄이 보인다(예전 동작)."""
    return _read_status()[0]


def is_org(department: Optional[str], major: Optional[str] = None) -> bool:
    """학과·전공처럼 적혀 있지만 학생 소속이 아닌 조직인가 (이름으로)."""
    return bool(ORG_NAME.search(department or "") or ORG_NAME.search(major or ""))


def tier(doc: dict, code: str, department: Optional[str] = None, major: Optional[str] = None, gone: bool = False,
         now: Optional[int] = None) -> tuple[str, Optional[int], Optional[str]]:
    """선택기 한 줄의 (status, until, why).
    until = 마지막으로 신입생을 받은 학년도(past·old 에서 알 때), why = old 인 이유
      gone 목록에서 사라진 코드 · dup 같은 이름의 다른 코드가 지금 것 · org 학생 소속이 아닌 조직 · closed 오래전에 모집을 그침 · none 모집 기록이 없다
    점검 뒤에 새로 생긴 코드(결과 파일에 없다)는 근거가 없으니 숨기지 않는다."""
    if gone:
        return "old", None, "gone"
    fact = (doc.get("codes") or {}).get(code)
    if not isinstance(fact, dict):
        return ("old", None, "org") if is_org(department, major) else ("current", None, None)
    if fact.get("new"):
        return "current", None, None
    last = fact.get("last")
    if not _year(last):
        return "old", None, fact.get("why") or "none"
    latest = doc.get("latest")
    if last >= (latest if _year(latest) else last):
        return "current", None, None
    first_choice = (now or C.current_year()) - (ADMISSION_YEARS - 1)     # 프로필에서 고를 수 있는 가장 이른 입학년도
    return ("past", last, None) if last >= first_choice else ("old", last, "closed")


def entries() -> list[dict]:
    """학과 선택기용 펼친 목록 (옛 줄 포함 — 화면은 status 로 가린다)."""
    data, sig_master = _load()
    doc, sig_status = _read_status()
    # 마스터 파일·점검 결과가 바뀌거나 학년도가 넘어가면 다시 만든다 (past → old 는 해가 바뀌면 저절로 옮겨 간다)
    key = (sig_master, sig_status, C.current_year())
    with _lock:
        if _cache["entries"] is not None and _cache["key"] == key:
            return _cache["entries"]
    out: list[dict] = []
    for col in data.get("colleges", []):
        for d in col.get("departments", []):
            if NOT_DEPARTMENT.search(d["name"]) and not d.get("majors"):
                continue            # 교육과정 DB 에 섞여 있는 조직('국책사업단', '○○산학협력센터', '부속공장') — 학생 소속이 아니다
            majors = d.get("majors", [])
            base = {"collegeCode": col["code"], "college": col["name"], "deptCode": d["code"], "department": d["name"]}
            gone_d = bool(d.get("retired") or col.get("retired"))
            if len(majors) == 1 and majors[0]["name"] == d["name"]:
                m = majors[0]
                out.append({**base, "code": m["code"], "majorCode": m["code"], "major": None,
                            "_gone": gone_d or bool(m.get("retired")), "since": m.get("since") or d.get("since")})
                continue
            out.append({**base, "code": d["code"], "majorCode": None, "major": None, "_gone": gone_d,
                        "note": NOTE_UNASSIGNED if majors else None, "since": d.get("since")})
            for m in majors:
                out.append({**base, "code": m["code"], "majorCode": m["code"], "major": m["name"],
                            "_gone": gone_d or bool(m.get("retired")), "since": m.get("since")})   # 목록에 처음 올라온 날(갱신 때 새로 보인 줄만)
    live_majors: set[str] = set()      # 지금 고를 전공이 있는 학부
    facts = doc.get("codes") or {}
    for e in out:
        e["path"] = " › ".join(x for x in (e["college"], e["department"], e["major"]) if x)
        gone = e.pop("_gone")
        e["status"], e["until"], e["why"] = tier(doc, e["code"], e["department"], e["major"], gone)
        e["retired"] = e["status"] == "old"        # 선택기가 기본으로 숨기는 줄 (예전 이름 그대로 — F2 의 '같은 이름 줄 찾기'도 이것을 본다)
        e["upcoming"] = not gone and bool((facts.get(e["code"]) or {}).get("new"))    # 새로 생긴 곳 — 아직 표도 교육과정도 없다
        if e["major"] and e["status"] == "current":
            live_majors.add(e["deptCode"])
    for e in out:
        # '전공 배정 전'은 지금 고를 전공이 있는 학부에만 붙인다 — 의학과 아래는 교실뿐이고, 전공을 없앤 학부(예전 전공만 남은 곳)도 있다
        if e.get("note") and e["deptCode"] not in live_majors:
            e["note"] = None
    with _lock:
        _cache.update(entries=out, key=key)
    return out


def find(dept_code: Optional[str], major_code: Optional[str] = None) -> Optional[dict]:
    """코드로 한 줄 찾기 (옛 줄도 찾는다). 전공 코드가 있으면 그 전공, 없으면 학과(전공 배정 전) 줄."""
    if not dept_code:
        return None
    for e in entries():
        if e["deptCode"] == dept_code and (e["majorCode"] == major_code or (major_code is None and e["majorCode"] is None)):
            return e
    if major_code is None:           # 전공이 하나뿐인 학과는 학과 줄이 따로 없다 → 그 한 줄
        rows = [e for e in entries() if e["deptCode"] == dept_code]
        if len(rows) == 1:
            return rows[0]
    return None


def by_code(code: Optional[str]) -> Optional[dict]:
    """학과든 전공이든 선택기 한 줄의 코드로 (옛 화면은 전공 코드를 deptCode 칸에 저장했다)."""
    return next((e for e in entries() if e["code"] == code), None) if code else None


def find_by_names(college: Optional[str], department: Optional[str]) -> Optional[dict]:
    """학사정보시스템의 '주전공 : AI융합대학 / 인공지능학부' 를 마스터 한 줄로 (학과 줄, 목록에서 사라진 줄 제외).
    같은 이름의 줄이 여럿이면 **지금 것 → 재학생용 → 새로 생긴 것 → 예전 것** 순으로 본다 — 옛 조직의 코드가 같은 이름으로 남아 있어도
    지금 코드가 하나면 그것으로 정해진다. 가져오기를 하는 사람은 이미 재학생이라, 다음 학년도 신설 줄은 재학생용 줄보다 뒤에 본다.
    같은 단계에 둘 이상이면 정하지 않는다(사용자가 고른다)."""
    if not department:
        return None
    norm = lambda s: "".join((s or "").split())          # noqa: E731
    rows = [e for e in entries() if e["why"] != "gone" and norm(e["department"]) == norm(department)
            and (e["majorCode"] is None or e["major"] is None)]
    if college:
        by_col = [e for e in rows if norm(e["college"]) == norm(college)]
        rows = by_col or rows
    steps = (lambda e: e["status"] == "current" and not e["upcoming"], lambda e: e["status"] == "past",
             lambda e: e["status"] == "current", lambda e: True)
    for step in steps:
        hit = [e for e in rows if step(e)]
        if hit:
            return hit[0] if len(hit) == 1 else None
    return None


def merge_retired(new: dict, old: Optional[dict]) -> dict:
    """새 목록에 없는 옛 단과대·학과·전공을 retired=true 로 덧붙인다 (C2-R10).
    새로 올라온 학과·전공에는 since(처음 본 날)를 적는다 — 번호가 새것이 아니어도(예전 번호를 다시 쓰는 곳이 있다) '새로 생긴 줄'임을
    알 수 있게. 점검(master_audit)이 근거가 아직 없는 새 줄을 숨기지 않는 데 쓴다."""
    if not old:
        return new
    known: dict[str, Optional[str]] = {}                 # 옛 목록의 학과·전공 코드 → since
    for oc in old.get("colleges", []):
        for od in oc.get("departments", []):
            known[od["code"]] = od.get("since")
            known.update({om["code"]: om.get("since") for om in od.get("majors", [])})
    day = str(new.get("updatedAt") or "")[:10] or None
    for nc in new["colleges"]:
        for nd in nc["departments"]:
            for x in (nd, *nd.get("majors", [])):
                since = known[x["code"]] if x["code"] in known else day
                if since:
                    x["since"] = since
    cols = {c["code"]: c for c in new["colleges"]}
    for oc in old.get("colleges", []):
        nc = cols.get(oc["code"])
        if nc is None:
            cols[oc["code"]] = {**oc, "retired": True}
            new["colleges"].append(cols[oc["code"]])
            continue
        depts = {d["code"]: d for d in nc["departments"]}
        for od in oc.get("departments", []):
            nd = depts.get(od["code"])
            if nd is None:
                nc["departments"].append({**od, "retired": True})
                continue
            have = {m["code"] for m in nd.get("majors", [])}
            for om in od.get("majors", []):
                if om["code"] not in have:
                    nd.setdefault("majors", []).append({**om, "retired": True})
    return new


def save_local(data: dict) -> None:
    C.LOCAL_MASTER.parent.mkdir(parents=True, exist_ok=True)
    tmp = C.LOCAL_MASTER.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(C.LOCAL_MASTER)


def update_snapshot(new: dict) -> dict:
    """저장소에 넣어 두는 스냅숏(master/departments.json)을 새로 받은 목록으로 갱신한다 — 개발자용(`master-sync --snapshot`).
    옛 스냅숏과 합쳐 사라진 코드는 retired, 새로 보인 코드는 since 로 남긴다. 갱신한 뒤에는 점검(master-audit)을 다시 돌린다."""
    old = None
    try:
        old = json.loads(C.BUNDLED_MASTER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    merged = merge_retired(new, old if old and old.get("colleges") else None)
    tmp = C.BUNDLED_MASTER.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(C.BUNDLED_MASTER)
    return merged


def summary() -> dict:
    """count = 고를 수 있는 줄(current + past), hidden = 숨기는 옛 줄, total = 코드로 찾을 수 있는 줄 전부."""
    data = load()
    es = entries()
    doc = status()
    shown = sum(1 for e in es if e["status"] != "old")
    return {"updatedAt": data.get("updatedAt"), "year": data.get("year"), "source": source(),
            "colleges": len(data.get("colleges", [])), "count": shown, "hidden": len(es) - shown, "total": len(es),
            "current": sum(1 for e in es if e["status"] == "current"),
            "checkedAt": doc.get("builtAt"), "checkedYear": doc.get("latest")}
