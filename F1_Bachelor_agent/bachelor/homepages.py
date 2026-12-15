"""내 소속 → 홈페이지 찾기 (원천 ③ 내 단과대학 · ④ 내 학부). 표준 라이브러리만 — 백엔드도 import 한다.

목록: directory/homepages.json (저장소에 넣어 둔 스냅숏) — `python -m bachelor directory-sync` 로 다시 받으면
data/directory/homepages.json 이 이긴다. 목록의 원천은 전남대 대표 홈페이지 '대학·학부(과)' 안내 표 + 단과대학 홈페이지(빈 칸 보충).

이름 맞추기 — 어느 학과든 프로필만 고르면 되게 (요구사항정의서 전역 G7)
  프로필(C2)의 단과대학·학과 이름은 교육과정검색 기준이고, 목록은 대표 홈페이지 기준이라 표기가 조금 다르다
  ('공학대학' ↔ '공학대학(여수)', '전자컴퓨터공학부' 처럼 옛 이름). 괄호·공백을 빼고 맞춘 뒤, 학부(과)는 같은 단과대학 안에서
    0) 괄호까지 같은 이름 — **전공부터**. 전공이 홈페이지를 따로 가진 곳(여수 국제학부의 '일본학전공', '자율전공학부(4년)')은
       학부 사이트보다 전공 사이트가 내 공지다
    0-1) 이름이 바뀐 학과·같이 쓰는 사이트 (directory/aliases.json — 근거를 적어 둔 것만. 비슷한 이름 맞추기보다 먼저 본다)
    1) 이름 그대로(괄호 무시)   2) '학부/학과/전공' 꼬리를 뗀 이름   2-1) '○○융합전공' → 그 단과대학의 '융합전공'
    3) 학부 자체가 단과대학급인 곳   4) 학과 마스터(C2)를 다리로 — 프로필의 학과·전공 이름이 목록에 있는 학부의 **전공 이름**과
       같으면 그 학부 ('전기및반도체공학과' → '전기컴퓨터공학부'[전기및반도체공학전공] · '헬스케어메디컬공학부' → 전공이 같은 '의공학부')
  순으로 찾는다. C2 학과 마스터에는 없어진 학과·연구소·도서관도 섞여 있어 다 맞지는 않는다 — 못 찾으면 화면에서 게시판을 직접 지정한다.

단과대학(③)
  단과대학 홈페이지가 곧 내 학부 홈페이지인 곳(간호대학·약학대학·수의과대학·의과대학 …)과, 단과대학에 속하지 않는 학부
  ('직할학부' — 자율전공학부·창의융합학부)는 status 'same_as_dept' — ④ 가 그 게시판을 읽으므로 ③ 은 읽지 않는다
  (같은 글을 두 번 받지 않게 · 있지도 않은 단과대학 홈페이지를 '못 찾음'으로 보이지 않게).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from . import config as C

_cache: dict = {"path": None, "mtime": None, "data": None}
_side: dict = {}                       # aliases · master — (경로, 고친 시각) 으로 한 번만 읽는다
ALIASES = C.ROOT / "directory" / "aliases.json"
C2_DIR = Path(os.environ.get("C2_AGENT_DIR") or C.ROOT.parent / "C2_Profile_agent")


def _path() -> Path:
    return C.LOCAL_DIRECTORY if C.LOCAL_DIRECTORY.exists() else C.BUNDLED_DIRECTORY


def load() -> dict:
    p = _path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {"colleges": []}
    if _cache["path"] != p or _cache["mtime"] != mtime:
        _cache.update(path=p, mtime=mtime, data=json.loads(p.read_text(encoding="utf-8")))
    return _cache["data"]


def _read_json(p: Path) -> Optional[dict]:
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return None
    if _side.get(str(p), (None, None))[0] != key:
        try:
            _side[str(p)] = (key, json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None
    return _side[str(p)][1]


def _master() -> list[dict]:
    """C2 학과 마스터의 단과대학 목록 [{name, departments: [{name, majors: [{name}]}]}] — 없으면 빈 목록."""
    data_dir = Path(os.environ.get("C2_DATA_DIR") or C2_DIR / "data")
    for p in (data_dir / "master" / "departments.json", C2_DIR / "master" / "departments.json"):
        d = _read_json(p)
        if d and d.get("colleges"):
            return d["colleges"]
    return []


def _norm(s: Optional[str]) -> str:
    s = re.sub(r"\(.*?\)", "", s or "")
    return re.sub(r"[\s·・.]+", "", s)


def _full(s: Optional[str]) -> str:
    """괄호를 남긴 이름 — '자율전공학부(1년)' 과 '자율전공학부(4년)' 을 가린다."""
    return re.sub(r"[\s·・.]+", "", s or "")


def _site(url: Optional[str]) -> str:
    return re.sub(r"^https?://", "", (url or "").strip().lower()).rstrip("/")


def _cores(s: Optional[str]) -> set[str]:
    """꼬리를 뗀 이름들. '기계공학부' 는 '기계공학'+'부' 도 '기계공'+'학부' 도 되므로 둘 다 만든다
    → '기계공학전공'(→ 기계공학) · '전자컴퓨터공학과'(→ 전자컴퓨터공학) 와 맞는다."""
    n = _norm(s)
    return {x for x in (n, re.sub(r"(학부|학과|전공|계열)$", "", n), re.sub(r"[과부]$", "", n)) if len(x) >= 2}


def find_college(name: Optional[str]) -> Optional[dict]:
    n = _norm(name)
    if not n:
        return None
    cols = load().get("colleges", [])
    return next((c for c in cols if _norm(c["name"]) == n), None) \
        or next((c for c in cols if _norm(c["name"]).startswith(n) or n.startswith(_norm(c["name"]))), None)


def _alias(college: Optional[str], name: str) -> Optional[str]:
    """이름이 바뀐 학과 → 목록의 이름 (directory/aliases.json). college 는 이름 하나 또는 여럿(프로필에 적히는 이름이 둘일 때)."""
    for a in (_read_json(ALIASES) or {}).get("departments", []):
        cols = a.get("college")
        cols = cols if isinstance(cols, list) else [cols]
        if _norm(college) in {_norm(c) for c in cols} and _norm(name) in {_norm(x) for x in a.get("names", [])}:
            return a.get("use")
    return None


def _by_majors(home: dict, college: Optional[str], names: list[str]) -> Optional[dict]:
    """학과 마스터를 다리로 — 목록의 학부 가운데 **전공 이름**이 내 학과·전공 이름(또는 내 학과의 전공들)과 같은 곳."""
    mc = next((c for c in _master() if _norm(c.get("name")) == _norm(college)), None)
    if not mc:
        return None
    majors_of = {_norm(d["name"]): [m["name"] for m in d.get("majors") or []] for d in mc.get("departments", [])}

    def theirs(d: dict) -> set[str]:
        out: set[str] = set()
        for key, majors in majors_of.items():
            if key == _norm(d["name"]) or _cores(key) & _cores(d["name"]):
                for m in majors:
                    out |= _cores(m)
        return out

    listed = [d for d in home.get("departments", []) if d.get("homepage")]
    # 먼저 내 학과·전공 이름 자체가 어느 학부의 전공 이름인지 — 그다음에 내 학과에 딸린 전공들로 넓힌다(없어진 학과의 뒤를 이은 곳)
    own = set().union(*({x for x in _cores(n) if len(x) >= 4} for n in names))
    wider = set().union(set(), *({x for x in _cores(m) if len(x) >= 4} for m in majors_of.get(_norm(names[0]), [])))
    for mine in (own, wider):
        if mine:
            hit = next((d for d in listed if mine & theirs(d)), None)
            if hit:
                return hit
    return None


def find_department(college: Optional[str], names: list[Optional[str]]) -> Optional[tuple[dict, dict]]:
    """(단과대학, 학부(과)) — names 는 [학과, 전공] 순서의 후보.
    단과대학을 목록에서 찾았으면 **그 안에서만** 찾는다 — 여수 '경영학과'가 광주 '경영학부'로 가는 식의 엉뚱한 연결을 막는다.
    단과대학이 목록에 없을 때('직할학부' 등)만 전체에서 찾는다."""
    cols = load().get("colleges", [])
    home = find_college(college)
    ordered = [home] if home else cols
    wanted = [x for x in names if x]
    for n in reversed(wanted):                     # 0) 괄호까지 같은 이름 — 전공부터 (전공이 홈페이지를 따로 가진 곳)
        for c in ordered:
            for d in c.get("departments", []):
                if d.get("homepage") and _full(d["name"]) == _full(n):
                    return c, d
    for n in wanted:
        use = _alias(college, n)                   # 0-1) 이름이 바뀐 학과 — 적어 둔 것이 비슷한 이름 맞추기보다 먼저
        if use:
            for same in (_full, _norm):
                for c in ordered:
                    for d in c.get("departments", []):
                        if d.get("homepage") and same(d["name"]) == same(use):
                            return c, d
        for c in ordered:                          # 1) 이름이 같은 곳 (괄호 무시)
            for d in c.get("departments", []):
                if d.get("homepage") and _norm(d["name"]) == _norm(n):
                    return c, d
        cores = _cores(n)
        for c in ordered:                          # 2) '학부/학과/전공' 을 뗀 이름이 같은 곳
            for d in c.get("departments", []):
                if d.get("homepage") and cores & _cores(d["name"]):
                    return c, d
        if home and _norm(n).endswith("융합전공"):  # 2-1) '○○융합전공' — 목록에는 단과대학마다 '융합전공' 한 줄로만 있다.
            for d in home.get("departments", []):   #      그 줄도 없으면 융합전공을 운영하는 단과대학 홈페이지
                if d.get("homepage") and _norm(d["name"]) == "융합전공":
                    return home, d
            if home.get("homepage"):
                return home, {"name": home["name"], "homepage": home["homepage"]}
        for c in cols:                             # 3) 학부 자체가 단과대학급인 곳 ('창의융합학부(여수)')
            if c.get("homepage") and _norm(c["name"]) == _norm(n):
                return c, {"name": c["name"], "homepage": c["homepage"]}
    if home and wanted:                            # 4) 학과 마스터를 다리로 — 전공 이름이 같은 학부
        d = _by_majors(home, college, wanted)
        if d:
            return home, d
    return None


def resolve(scope: str, profile: Optional[dict]) -> dict:
    """원천 ③·④ 가 읽을 곳.
    반환 {status: ok|needs_profile|not_found|same_as_dept, target(소속 이름), homepage, listedAs(목록의 이름)}
    same_as_dept(③ 만) = 단과대학 홈페이지가 곧 내 학부 홈페이지 — ④ 가 읽으므로 ③ 은 읽지 않는다."""
    p = profile or {}
    if scope == "college":
        if not p.get("college"):
            return {"status": "needs_profile", "target": None, "homepage": None, "listedAs": None}
        c = find_college(p["college"])
        dept = find_department(p.get("college"), [p.get("department"), p.get("major")]) if p.get("department") else None
        if not c or not c.get("homepage"):
            if dept:                               # 단과대학에 속하지 않는 학부('직할학부' — 자율전공학부·창의융합학부): 단과대학 공지가 따로 없다
                return {"status": "same_as_dept", "target": p["college"], "homepage": dept[1]["homepage"],
                        "listedAs": dept[1]["name"]}
            return {"status": "not_found", "target": p["college"], "homepage": None, "listedAs": None}
        same = bool(dept) and _site(dept[1]["homepage"]) == _site(c["homepage"])
        return {"status": "same_as_dept" if same else "ok", "target": p["college"], "homepage": c["homepage"],
                "listedAs": c["name"]}
    if not p.get("department"):
        return {"status": "needs_profile", "target": None, "homepage": None, "listedAs": None}
    hit = find_department(p.get("college"), [p.get("department"), p.get("major")])
    if not hit:
        return {"status": "not_found", "target": p["department"], "homepage": None, "listedAs": None}
    return {"status": "ok", "target": p["department"], "homepage": hit[1]["homepage"], "listedAs": hit[1]["name"]}


def summary() -> dict:
    d = load()
    return {"updatedAt": d.get("updatedAt"), "colleges": len(d.get("colleges", [])),
            "departments": sum(len(c.get("departments", [])) for c in d.get("colleges", [])),
            "source": "local" if C.LOCAL_DIRECTORY.exists() else "bundled"}
