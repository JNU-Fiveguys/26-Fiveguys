"""학과(부)·전공 · 입학년도 → 졸업소요학점 (「전남대학교 교학규정」[별표 1]). 표준 라이브러리만.

credits/jnu-credits.json 은 byltable.py 가 별표1 원문에서 만든 것이다 — 전 학과·융합전공·연계전공, 2007~2026학년도 입학자용.
한 줄 = {name(전공 또는 학과 이름), dept(전공이면 그 학부), variant(공학인증|없음), 교필·교선·전필·전선·심화·일선·졸업학점·부전공 …}.

학과는 코드가 아니라 **이름**으로 찾는다 — 별표1 에 코드가 없고, 프로필(C2)이 학과 마스터에서 붙인 이름을 준다.
  ① 전공 이름 + 학부 이름   ② 전공 이름(그 해에 하나뿐일 때)   ③ 학과 이름
  ④ 전공을 아직 안 고른 학부: 그 학부 전공들의 값이 모두 같으면 그 값, 다르면 첫 전공 + '전공에 따라 다름'
그 해 표에 없으면 가장 가까운 해(이전 → 이후)에서 찾고 nearest 로 알린다 (C2 6절 ③).
이름이 바뀐 학과는 credits/aliases.json 에 근거와 함께 적는다.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from . import config as C

_cache: dict[str, Any] = {"sig": None, "doc": None, "alias": {}, "patterns": []}
NUMS = ("geRequired", "geElective", "ge", "majorRequired", "majorElective", "majorOther", "majorBase", "advanced", "major", "free",
        "total", "minorRequired", "minorOther", "minorElective", "minor")


def norm(s: Optional[str]) -> str:
    """이름 비교용 — 공백·가운뎃점·괄호 같은 표기 차이를 지운다."""
    return re.sub(r"[\s·ㆍ‧･∙.,\-()（）\[\]]", "", s or "")


def _load() -> dict:
    files = [C.BUNDLED_CREDITS, C.BUNDLED_CREDITS.with_name("aliases.json")]
    sig = tuple((str(p), p.stat().st_mtime if p.exists() else 0) for p in files)
    if sig != _cache["sig"]:
        doc = {"years": {}, "source": {}}
        if files[0].exists():
            try:
                doc = json.loads(files[0].read_text(encoding="utf-8"))
            except ValueError:
                pass
        alias: dict[str, list[str]] = {}
        patterns: list[tuple[re.Pattern, str]] = []
        if files[1].exists():
            try:
                adoc = json.loads(files[1].read_text(encoding="utf-8"))
                for a in adoc.get("aliases", []):
                    alias.setdefault(norm(a["name"]), []).extend(norm(x) for x in a.get("was", []))
                patterns = [(re.compile(p["match"]), p["to"]) for p in adoc.get("patterns", [])]
            except (ValueError, KeyError, TypeError, re.error):
                pass
        _cache.update(sig=sig, doc=doc, alias=alias, patterns=patterns)
    return _cache["doc"]


def source() -> dict:
    return dict(_load().get("source") or {}, builtAt=_load().get("builtAt"))


def years() -> list[int]:
    return sorted(int(y) for y in _load().get("years", {}))


def rows(year: int) -> list[dict]:
    """그 해 표에서 쓸 수 있는 줄 (검산 통과 · 1학년분만 적힌 줄 제외)."""
    return [r for r in _load().get("years", {}).get(str(year), []) if r.get("ok", True) and not r.get("partial")]


def _names(s: Optional[str]) -> set[str]:
    """이 이름으로 별표1 에서 찾을 이름들 — 그대로 · 옛 이름(aliases) · 규칙으로 바꾼 이름(patterns)."""
    n = norm(s)
    out = {n} | set(_cache["alias"].get(n, []))
    for pat, to in _cache.get("patterns") or []:
        if s and pat.search(s.strip()):
            out.add(norm(to))
    return out - {""}


def find(year: int, department: Optional[str], major: Optional[str] = None) -> Optional[dict]:
    """그 해 표에서 한 곳을 찾는다. 반환 {rows: {variant|None: 줄}, how: major|dept|majors|majors_differ, names…} 또는 None."""
    _load()
    rs = rows(year)
    if not rs or not (department or major):
        return None
    dn, mn = _names(department), _names(major)
    hit: list[dict] = []
    how = ""
    if mn:
        hit = [r for r in rs if norm(r["name"]) in mn and norm(r.get("dept")) in dn]
        if not hit:
            cand = [r for r in rs if norm(r["name"]) in mn]
            if len({norm(r.get("dept")) for r in cand}) == 1:
                hit = cand
        how = "major" if hit else ""
    if not hit:
        hit = [r for r in rs if norm(r["name"]) in dn and not r.get("dept")] or [r for r in rs if norm(r["name"]) in dn]
        how = "dept" if hit else ""
    if not hit and dn:                                   # 전공 배정 전 — 학부 이름은 머리줄에만 있고 숫자는 전공 줄에 있다
        kids = [r for r in rs if norm(r.get("dept")) in dn and not r.get("variant")]
        if kids:
            same = len({tuple(r.get(k) for k in NUMS) for r in kids}) == 1
            first = kids[0]
            hit = [r for r in rs if norm(r.get("dept")) in dn and r["name"] == first["name"]]
            how = "majors" if same else "majors_differ"
    if not hit:
        return None
    by_variant: dict[Optional[str], dict] = {}
    for r in hit:
        by_variant.setdefault(r.get("variant"), r)
    if None not in by_variant:                           # 일반 줄 없이 공학인증 줄만 있는 일은 없지만, 있으면 그것을 기본으로
        by_variant[None] = next(iter(by_variant.values()))
    return {"rows": by_variant, "how": how, "year": year}


def lookup(year: Optional[int], department: Optional[str], major: Optional[str] = None) -> Optional[dict]:
    """find + 그 해에 없으면 가까운 해. 반환에 exact(bool)·year(실제로 쓴 해)를 붙인다."""
    if not year:
        return None
    ys = years()
    if not ys:
        return None
    f = find(year, department, major) if year in ys else None
    if f:
        return {**f, "exact": True, "asked": year}
    for y in sorted(ys, key=lambda v: (abs(v - year), v > year)):      # 가까운 해부터, 같은 거리면 이전 해 먼저
        if y == year:
            continue
        f = find(y, department, major)
        if f:
            return {**f, "exact": False, "asked": year}
    return None
