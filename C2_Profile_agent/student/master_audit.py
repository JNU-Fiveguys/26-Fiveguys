"""학과 마스터 점검 — 선택기 줄마다 '언제까지 신입생을 받은 곳인가'를 실측해 master/status.json 을 만든다. 표준 라이브러리만.
(요구사항정의서 C2-R12 · 전역 G7. 별표1 이 개정되거나 학과 목록을 다시 받은 뒤 개발자가 한 번 돌리는 도구 — 앱은 결과 파일만 읽는다)

    python -m student master-audit                교육과정검색 실측 → master/status.json (처음엔 한 시간 남짓, 받아 둔 것은 건너뛴다)
    python -m student master-audit --offline      받아 둔 실측(state/master-audit.json)만으로 다시 판정 (학교에 접속하지 않는다)
    python -m student master-audit --reclassify   결과 파일에 적힌 실측 원본으로 판정만 다시 (규칙·별표1 을 고친 뒤 — 받아 둔 파일이 없어도 된다)

왜 필요한가
  교육과정검색의 학과 select 는 **지금까지 있었던 코드 전부**를 준다(학년도를 바꿔도 같다). 없어진 학과, 이름은 같고 코드만 다른
  옛 조직, 의학과 아래 교실, 도서관·연수원이 섞여 있는데 어느 것이 지금 것인지 표시가 없다 → 옛 줄을 고르면 교육과정이 비고(F2)
  학과 홈페이지도 못 찾는다(F1).

근거 둘 — 둘 다 '그 해 입학자' 기준이라 같은 것을 잰다
  ① 「교학규정」[별표 1] : 입학년도마다 그 해 신입생을 받은 학과(부)·전공 전부. 이름만 있고 코드가 없다.
     F2_Graduation_agent/credits/jnu-credits.json — 2011학년도 표부터 쓴다(2007~2010 표는 이름 칸이 겹쳐 읽혀 있다).
     **학부 이름까지 같아야** 전공 줄로 친다(F2 의 credits.find 는 계산용이라 '그 해에 하나뿐인 전공 이름'·'학부 줄로 대신'까지
     붙여 주지만, 그렇게 세면 옛 학부의 전공 줄이 모두 지금 것으로 보인다).
  ② 교육과정검색 : 코드 × 학년도에 교과목이 편성돼 있는가(aYear = 그 해 입학자용 교육과정, 2021학년도부터). 올해부터 거꾸로
     내려가며 **마지막으로 편성된 학년도**를 찾는다. 이름이 같은 줄이 여럿일 때 어느 코드가 살아 있는지는 이것으로만 가린다.

판정 — 줄마다 last(마지막으로 신입생을 받은 학년도)를 정한다
  · 표에 그 이름이 있는 마지막 해와 그 코드에 교과목이 있던 마지막 해 중 늦은 쪽
  · 표의 같은 자리를 여러 줄이 차지하면(같은 이름) 교과목이 있는 코드가 그 자리의 주인이다 — 교과목이 없는 쪽은, 주인이 올해도
    있으면 같은 이름의 옛 코드(why=dup). 전공 코드에는 교과목이 없고 학부 코드에만 편성된 전공이 흔해서, 전공 줄끼리는 학부 코드의
    교과목으로도 가린다. 어느 쪽에도 교과목이 없으면 가릴 수 없다 — 둘 다 표의 해를 받는다(숨기는 것은 근거가 있을 때만).
    둘 다 교과목이 있었으면 가장 늦게까지 있던 코드가 주인이고 표의 그 뒤 해도 주인 것이다(표가 교육과정보다 한 해 앞서 나와도
    주인이 밀리지 않는다). 목록에서 사라진 줄(retired)은 자리를 다투지 않는다
  · 근거가 하나도 없는 줄: 이름이 조직이면 why=org(교실·도서관·연수원·묶음 이름), 새로 생긴 줄이면 new — 번호가 '작년에 이미 있던
    코드'(작년 표에도 이름이 있고 올해보다 앞선 해의 교과목도 있는 코드) 어느 것보다 뒤이거나, 목록에 처음 올라온 해가 표의 마지막
    해나 그 전해다(다음 학년도 신설 — 아직 표도 교육과정도 없다). 나머지는 why=none(2010학년도 이전 조직 · 쓰이지 않는 코드)
  · 모르는 것은 '없음'으로 굳히지 않는다 — 요청이 실패한 해가 있는 코드는 '확인하지 못함'(unverified)이고, 그런 코드가 남으면
    앱이 읽는 결과 파일을 바꾸지 않는다(run). 올해·다음 학년도의 '교과목 없음'은 한 달이 지나면 다시 묻는다(Presence._stale)
last 를 '지금 고를 만한가'로 바꾸는 일(current·past·old)은 master.py 가 읽을 때 한다 — 해가 바뀌면 저절로 옮겨 가게.
'지금'의 기준 해(latest)는 별표1 의 마지막 입학년도다.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import config as C
from . import master
from .master_crawl import Http, SourceError

TABLE_FIRST_YEAR = 2011          # 별표1 을 이름으로 맞출 수 있는 첫 해 (그 앞 표는 이름 칸이 겹쳐 읽혀 있다 — 2010 표 158곳 중 76곳만 맞음)
CURRICULUM_FIRST_YEAR = 2021     # 교육과정검색이 주는 가장 이른 학년도
CONTAINERS = ("연계전공", "융합전공")   # 학과가 아니라 묶음 이름 — '연계전공 › 연계전공 › 국제통상연계전공' 은 표에 학과처럼 적힌다
SEQ_LIMIT = 30_900_000           # 이 아래가 차례로 매기는 학부 코드(3000xxxx). 309…·4… 는 다른 번호 체계(다른 기관 코드)라 '새 코드' 판정에서 뺀다
NEGATIVE_TTL_DAYS = 30           # 올해·다음 학년도의 '교과목 없음'을 믿는 기간 — 지나면 다시 묻는다 (F2 가 빈 교육과정을 다시 받는 기간과 같다)
CREDITS = C.PROJECT_ROOT / "F2_Graduation_agent" / "credits" / "jnu-credits.json"
CACHE = C.STATE_DIR / "master-audit.json"


class Incomplete(SourceError):
    """확인하지 못한 코드가 남아 결과 파일을 쓰지 않았다."""


def norm(s: Optional[str]) -> str:
    """이름 비교용 — 공백·가운뎃점·괄호 같은 표기 차이를 지운다 (F2 credits.norm 과 같은 규칙 + 별표1 에 섞인 '․')."""
    return re.sub(r"[\s·ㆍ‧･∙․.,\-()（）\[\]]", "", s or "")


_CONTAINERS = {norm(x) for x in CONTAINERS}


# ── ① 별표1 ────────────────────────────────────────────────

def load_tables(path: Optional[Path] = None, first: int = TABLE_FIRST_YEAR) -> dict[int, dict]:
    """입학년도 → {units: 학과처럼 적힌 이름, majors: (학부, 전공), parents: 전공을 둔 학부}.
    1학년분만 적힌 줄(자율전공학부(1년)·창의융합학부)도 '신입생을 받는 곳'이라 넣는다."""
    doc = json.loads(Path(path or CREDITS).read_text(encoding="utf-8"))
    out: dict[int, dict] = {}
    for y, rows in (doc.get("years") or {}).items():
        if int(y) < first:
            continue
        majors = {(norm(r["dept"]), norm(r["name"])) for r in rows if r.get("dept")}
        out[int(y)] = {"units": {norm(r["name"]) for r in rows if not r.get("dept")}, "majors": majors,
                       "parents": {d for d, _ in majors}}
    return out


def place(e: dict) -> tuple[str, str]:
    """이 줄이 별표1 에서 차지하는 자리 — (학부, 전공) 또는 ('', 학과)."""
    d, m = norm(e["department"]), norm(e.get("major"))
    if not e.get("major"):
        return ("", d)
    if d in _CONTAINERS or m.startswith(d):          # '자율전공학부 › 자율전공학부(4년)' 도 표에는 학과처럼 한 줄이다
        return ("", m)
    return (d, m)


def listed(pl: tuple[str, str], table: dict) -> bool:
    d, m = pl
    if d:
        return (d, m) in table["majors"]
    return m in table["units"] or m in table["parents"]


# ── ② 교육과정검색 ──────────────────────────────────────────

class Presence:
    """코드 × 학년도에 교과목이 편성돼 있는가. 받은 것은 파일에 쌓아 두고 다시 묻지 않는다 (요청 간격 1.5초·동시성 1 — Http)."""

    def __init__(self, cache: Optional[Path] = None, offline: bool = False, http: Optional[Http] = None,
                 log: Callable[[str], None] = print):
        self.path, self.offline, self.log = Path(cache or CACHE), offline, log
        self.http = http or (None if offline else Http())
        try:
            self.data: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.fetched = self.errors = 0

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def _stale(self, hit: dict, year: int) -> bool:
        """'교과목 없음'으로 받아 둔 것이 낡았는가 — 올해·다음 학년도분은 뒤늦게 편성될 수 있어 한 달이 지나면 다시 묻는다.
        (지난 학년도분과 '있음'은 바뀌지 않는다. 받은 날이 안 적힌 예전 기록은 낡은 것으로 본다.)"""
        if hit.get("has") or year < C.current_year():
            return False
        try:
            return (date.today() - date.fromisoformat(str(hit.get("at")))).days >= NEGATIVE_TTL_DAYS
        except ValueError:
            return True

    def has(self, college: str, code: str, year: int) -> Optional[bool]:
        """교과목이 있으면 True, 없으면 False, 모르면(오프라인인데 받아 둔 것이 없다 · 요청 실패) None."""
        key = f"{code}:{year}"
        hit = self.data.get(key)
        if self.offline or self.http is None:        # 오프라인 — 받아 둔 것을 그대로 믿는다(낡았어도)
            return bool(hit["has"]) if hit else None
        if hit and not self._stale(hit, year):
            return bool(hit["has"])
        url = f"{C.CURRICULUM_URL}?aYear={year}&aLanguage=1&aColl={college}&aDept={code}&aPageNum=1"
        try:
            html = self.http.get(url)
        except SourceError as e:
            self.errors += 1
            self.log(f"  ! {code} {year}: {e}")
            return None
        found = "grvwList" in html                  # 교과목이 없는 코드·학년도는 결과 표가 통째로 없다(검색 칸만 있다)
        if not found and "ddl_sch_DEPT" not in html:
            self.errors += 1
            self.log(f"  ! {code} {year}: 교육과정검색 화면이 아니다 (형식 변경?)")
            return None
        pages = max([int(x) for x in re.findall(r"aPageNum=(\d+)'\s*onclick", html)] or [1]) if found else 0
        self.data[key] = {"has": found, "pages": pages, "at": date.today().isoformat()}
        self.fetched += 1
        if self.fetched % 25 == 0:
            self.save()
        return found

    def last_years(self, codes: dict[str, str], years: Iterable[int]) -> tuple[dict[str, Optional[int]], list[str], set[str]]:
        """코드마다 교과목이 있던 마지막 학년도. 올해분을 모든 코드에 묻고, 없던 코드만 한 해씩 거슬러 올라간다.
        올해 교과목이 있는 코드에는 작년분을 한 번 더 묻는다 — '올해보다 전부터 있던 코드'를 알아야 새 코드를 가릴 수 있다.
        반환 (코드 → 학년도|None, 확인하지 못한 해가 있는 코드들, 올해보다 앞선 해에 교과목이 있던 코드들).
        요청이 실패한 해가 하나라도 있으면 그 코드는 '확인하지 못함'이다 — 더 앞선 해에서 교과목을 찾았어도, 실패한 해가 진짜 마지막 해일 수 있다."""
        ys = sorted(years, reverse=True)
        out: dict[str, Optional[int]] = {c: None for c in codes}
        unknown: set[str] = set()
        before: set[str] = set()
        pending = sorted(codes)
        t0 = time.monotonic()
        for n, year in enumerate(ys):
            nxt = []
            for i, code in enumerate(pending, 1):
                h = self.has(codes[code], code, year)
                if h:
                    out[code] = year
                    if n:
                        before.add(code)
                    continue
                if h is None:
                    unknown.add(code)
                nxt.append(code)
                if self.fetched and i % 100 == 0:
                    self.log(f"  {year}학년도 {i}/{len(pending)} · {int(time.monotonic() - t0)}초")
            self.log(f"  {year}학년도 — {len(pending)}개 코드 중 교과목 있음 {len(pending) - len(nxt)}")
            pending = nxt
            if not self.offline:
                self.save()
        if len(ys) > 1:
            alive = sorted(c for c, y in out.items() if y == ys[0])
            for c in alive:
                h = self.has(codes[c], c, ys[1])
                if h:
                    before.add(c)
                elif h is None:
                    unknown.add(c)
            self.log(f"  {ys[0]}학년도에 교과목이 있는 {len(alive)}개 코드 중 {ys[1]}학년도에도 있던 것 {len(before & set(alive))}")
            if not self.offline:
                self.save()
        return out, sorted(unknown), before


# ── 판정 ───────────────────────────────────────────────────

def classify(entries: list[dict], tables: dict[int, dict], cur: dict[str, Optional[int]],
             before: Optional[set[str]] = None) -> dict[str, dict]:
    """선택기 줄 코드 → {last, table:[처음, 마지막], cur, new, why}. 순수 함수 — 네트워크 없음.
    entries = master.entries() 모양, tables = load_tables(), cur = 코드 → 교과목이 있던 마지막 학년도,
    before = 올해보다 앞선 해에 교과목이 있던 코드(없으면 cur 에서 아는 만큼만)."""
    years = sorted(tables)
    latest = horizon(tables, cur)
    listed_now = [e for e in entries if not _gone(e)]        # 목록에서 사라진 줄은 자리를 다투지 않는다 — 제 근거만 적어 둔다
    kids: dict[str, list[str]] = {}
    for e in listed_now:
        if e.get("major") and e.get("majorCode"):
            kids.setdefault(e["deptCode"], []).append(e["majorCode"])

    def best(*ys: Optional[int]) -> Optional[int]:
        return max((y for y in ys if y), default=None)

    info: dict[str, dict] = {}
    groups: dict[tuple[str, str], list[str]] = {}
    for e in entries:
        pl = place(e)
        is_major = bool(e.get("major"))
        if e.get("majorCode"):          # 전공 줄 — 제 코드의 교과목. 전공 하나뿐인 줄은 학과 코드와 전공 코드가 한 줄이다
            own = cur.get(e["majorCode"]) if is_major else best(cur.get(e["majorCode"]), cur.get(e["deptCode"]))
        else:                           # 학과 줄 — 학과 코드나 그 아래 전공 코드 어디든
            own = best(cur.get(e["deptCode"]), *(cur.get(k) for k in kids.get(e["deptCode"], [])))
        info[e["code"]] = {"place": pl, "tab": [y for y in years if listed(pl, tables[y])], "own": own, "major": is_major,
                           "parent": cur.get(e["deptCode"]) if is_major else None}      # 전공 줄의 학부 코드에 교과목이 있던 해
        if not _gone(e):
            groups.setdefault(pl, []).append(e["code"])

    def known_by(year: int) -> int:
        """그 해까지 교과목이 있던 것이 확인된 코드 가운데 가장 큰 번호 — 이보다 뒤의 번호는 그 뒤에 만들어진 코드다."""
        return max((int(c) for c, y in cur.items() if y and y <= year and int(c) < SEQ_LIMIT), default=0)

    def seen_alive(o: dict, by: dict) -> Optional[int]:
        """줄 o 가 살아 있던 마지막 해를 by 가 얼마나 쳐 주나. 제 코드의 교과목은 늘 친다. 전공 코드에는 교과목이 없고 학부 코드에만
        편성된 전공이 흔해서 전공 줄끼리는 학부 코드의 교과목도 친다 — 학과 줄과 전공 줄은 그렇게 견줄 수 없다(학부의 교과목은 다른
        전공 것일 수 있다)."""
        return best(o["own"], o["parent"] if (o["major"] and by["major"]) else None)

    out: dict[str, dict] = {}
    took_over: dict[tuple[str, str], int] = {}       # 자리 → 뒤를 이은 코드가 생긴 곳에서, 앞 코드의 교과목이 끊긴 해
    for e in entries:
        x = info[e["code"]]
        tab = x["tab"]
        whole = best(x["own"], tab[-1] if tab else None)          # 표의 해를 모두 내 것으로 칠 때
        if not x["major"] and x["place"][1] in _CONTAINERS:      # '연계전공 › 연계전공' — 학과가 아니라 묶음 이름이다
            out[e["code"]] = {"last": None, "table": None, "cur": None, "why": "org"}
            continue
        others = [] if _gone(e) else [info[c] for c in groups[x["place"]] if c != e["code"]]
        rival = best(*(seen_alive(o, x) for o in others))         # 같은 자리의 다른 코드가 살아 있던 마지막 해
        mine = seen_alive(x, x)
        lost = False
        if rival is None or (mine is not None and mine >= rival):
            # 견줄 코드가 없거나 내가 가장 늦게까지 살아 있던 코드다 → 표의 해는 (그 뒤 해도) 내 것.
            # 표가 교육과정보다 한 해 앞서 나와도(별표1 개정 직후) 자리의 주인이 '예전'으로 밀리지 않는다
            last = whole
        elif mine is not None:          # 나보다 늦게까지 살아 있던 코드가 있다 → 표의 해는 내 교과목이 있던 해까지만
            last = best(x["own"], *(y for y in tab if y <= mine))
            lost = last is None         # 그 해까지의 표에는 이 자리가 없었다 — 자리를 내준 줄이다
        elif (rival <= latest - 2 and tab and tab[-1] > rival and known_by(rival) < int(e["code"]) < SEQ_LIMIT):
            # 뒤를 이은 코드 — 다른 코드의 교과목이 두 해 넘게 끊겼는데 표에는 그 자리가 계속 있고, 내 코드는 그 뒤에 만들어진 번호다
            # (자율전공학부(1년): 옛 코드의 교과목은 2023학년도까지, 같은 이름의 새 코드가 2025년에 생겼다 — 1학년 과정이라 교과목이 편성되지 않는다).
            # 한 해 끊긴 것은 올해분이 아직 안 올라온 것일 수 있어 치지 않는다
            last = tab[-1]
            took_over[x["place"]] = max(rival, took_over.get(x["place"], 0))
        else:
            last, lost = None, True     # 같은 자리를 다른 코드에 내준 줄
        out[e["code"]] = {"last": last, "table": [tab[0], tab[-1]] if tab else None, "cur": x["own"], "why": None, "lost": lost}
    for e in listed_now:                # 뒤를 이은 코드가 있는 자리 — 앞 코드는 제 교과목이 있던 해까지만
        x = info[e["code"]]
        ended = took_over.get(x["place"])
        if ended and x["own"] and x["own"] <= ended:
            out[e["code"]]["last"] = x["own"]

    # 근거가 없는 줄 — 조직 / 새로 생긴 줄 / 같은 이름의 옛 코드 / 옛 조직
    settled = settled_code(entries, tables, cur, before)
    for e in entries:
        f = out[e["code"]]
        lost = f.pop("lost", False)
        if f["last"] is not None or f["why"]:
            continue
        mates = [] if _gone(e) else [out[c] for c in groups[info[e["code"]]["place"]] if c != e["code"]]
        # 새로 생긴 줄 — 번호가 '작년에 이미 있던 코드'보다 뒤이거나, 학과 목록에 처음 올라온 것이 표의 마지막 해나 그 전해다
        # (예전 번호를 다시 쓰는 곳이 있어 번호만으로는 모자란다 — 2027학년도 공학대학 컴퓨터공학과. 다음 학년도 신설은 전해에 목록에 오르므로
        # 표가 그 학년도로 넘어간 뒤에도 한 해는 더 봐준다). 근거가 쌓일 시간이 없었으니 숨기지 않는다.
        # 같은 이름의 줄이 따로 있어도 마찬가지다 — 새로 생긴 코드는 '옛 코드'일 수 없다
        recent = settled < int(e["code"]) < SEQ_LIMIT or first_listed(e) >= latest - 1
        if master.is_org(e["department"], e.get("major")):
            f["why"] = "org"
        elif recent:
            f["new"] = True
        elif lost and any((m["last"] or 0) >= latest for m in mates):
            f["why"] = "dup"            # 그 자리의 지금 주인이 따로 있다
        else:
            f["why"] = "none"
    return {c: {k: v for k, v in f.items() if v not in (None, False)} | {"last": f["last"]} for c, f in out.items()}


def _gone(e: dict) -> bool:
    """목록에서 사라져 retired 로만 남은 줄인가 (master.entries 가 why='gone' 으로 알려 준다)."""
    return e.get("why") == "gone"


def first_listed(e: dict) -> int:
    """이 줄이 학과 목록에 처음 올라온 해 — 목록을 갱신할 때 새로 보인 코드에 적어 둔 since (master.merge_retired). 모르면 0."""
    s = str(e.get("since") or "")
    return int(s[:4]) if s[:4].isdigit() else 0


def settled_code(entries: list[dict], tables: dict[int, dict], cur: dict[str, Optional[int]],
                 before: Optional[set[str]] = None) -> int:
    """'작년에 이미 있던 코드' 가운데 가장 큰 번호. 코드는 차례로 매겨지므로 이보다 뒤의 코드는 올해 이후에 만들어진 것 —
    근거(표·교과목)가 쌓일 시간이 없었으니 숨기지 않는다(다음 학년도 신설 모집단위가 이렇다). 이보다 앞의 코드가 근거 없이 남아 있으면
    쓰이지 않는 코드다.

    '이미 있던 코드'는 **두 근거가 다 있어야** 친다 — 그 코드에 올해보다 앞선 해의 교과목이 있고, 그 줄의 이름이 표의 마지막 해보다
    앞선 표에도 있다. 하나만으로는 틀린다: 융합전공은 만들어진 해에 앞 학년도용 교과목까지 한꺼번에 편성되고(2026학년도에 생긴
    디지털경제융합전공에 2025학년도 교과목이 있다), 이름은 새 코드가 물려받기도 한다(자율전공학부(1년)).
    교과목 실측이 하나도 없으면 0 — 근거가 없다는 이유로는 아무것도 숨기지 않는다."""
    years = sorted(tables)
    latest = horizon(tables, cur)
    top = max((y for y in cur.values() if y), default=0)
    existed = set(before or ()) | {c for c, y in cur.items() if y and y < top}
    out = 0
    for e in entries:
        pl = place(e)
        if not any(y < latest and listed(pl, tables[y]) for y in years):
            continue
        for c in (e["deptCode"], e.get("majorCode")):
            if c and c in existed and int(c) < SEQ_LIMIT:
                out = max(out, int(c))
    return out


def horizon(tables: dict[int, dict], cur: dict[str, Optional[int]]) -> int:
    """'지금 신입생을 받는다'의 기준 해 = 별표1 이 있는 마지막 입학년도. 교육과정검색에 그다음 해가 먼저 올라와도(3월 전후)
    기준은 표를 따른다 — 교과목이 아직 덜 올라온 학과들이 한꺼번에 '예전'으로 밀리지 않게."""
    return max(tables) if tables else max((y for y in cur.values() if y), default=C.current_year())


def build(entries: list[dict], tables: dict[int, dict], cur: dict[str, Optional[int]], unknown: list[str],
          master_doc: dict, before: Optional[set[str]] = None) -> dict:
    facts = classify(entries, tables, cur, before)
    latest = horizon(tables, cur)
    return {
        "_": "학과 마스터 점검 결과 — python -m student master-audit 가 만든다(손으로 고치지 않는다). 코드 = 선택기 한 줄의 code. "
             "last = 마지막으로 신입생을 받은 학년도(근거: table 별표1 에 그 이름이 있는 해 [처음, 마지막] · cur 교육과정검색에 교과목이 있던 마지막 해), "
             "new = 근거는 아직 없지만 가장 최근에 만들어진 코드(다음 학년도 신설), why = 근거가 없는 이유(dup 같은 이름의 다른 코드가 지금 것이다 · "
             "org 학생 소속이 아닌 조직 · none 표·교육과정 어디에도 없다). latest = '지금 모집'의 기준 해(별표1 의 마지막 입학년도). "
             "앱은 codes·latest 만 읽는다(student/master.py tier) — courses·existedBefore 는 판정을 다시 만들 때 쓰는 실측 원본.",
        "builtAt": date.today().isoformat(),
        "latest": latest,
        "tableYears": [min(tables), max(tables)] if tables else None,
        "curriculumYears": [CURRICULUM_FIRST_YEAR, max([latest] + [y for y in cur.values() if y])],
        "masterUpdatedAt": master_doc.get("updatedAt"),
        "settledCode": str(settled_code(entries, tables, cur, before)),   # 이 번호보다 뒤의 코드는 올해 이후에 만들어진 것 (new 판정의 기준)
        "unverified": sorted(unknown),               # 교육과정검색을 확인하지 못한 해가 있는 코드 — 있으면 이 파일을 앱에 쓰지 않는다(run)
        "codes": facts,
        # 실측 원본 — 이것과 별표1·학과 목록만 있으면 판정을 그대로 다시 만들 수 있다(--reclassify, tests/test_master_data.py)
        "courses": {c: cur[c] for c in sorted(cur)},                 # 실측한 학과·전공 코드 전부 → 교과목이 있던 마지막 학년도 (없으면 null)
        "existedBefore": sorted(before or ()),                       # 그 마지막 해보다 앞선 해에도 교과목이 있던 코드
    }


def evidence(doc: dict, codes: Iterable[str]) -> tuple[dict[str, Optional[int]], list[str], set[str]]:
    """결과 파일에 적어 둔 실측 원본 → (cur, unknown, before). 실측한 적이 없는 코드(파일에 없다 — 그 뒤 학과 목록에 새로 올라온 줄)는
    '교과목 없음'이 아니라 '확인하지 못함'이다."""
    codes = list(codes)
    courses = doc.get("courses") or {}
    unknown = set(doc.get("unverified") or []) | {c for c in codes if c not in courses}
    return {c: courses.get(c) for c in codes}, sorted(unknown), set(doc.get("existedBefore") or [])


# ── 결과 요약 (사람이 읽는 것) ───────────────────────────────

def coverage(entries: list[dict], years: Iterable[int]) -> Optional[dict[int, tuple[int, int, list[str]]]]:
    """F2 가 쓰는 방법 그대로(credits.find) — 그 해 별표1 의 '곳'(이름, 학부)마다 그곳을 고를 수 있는 줄이 entries 안에 있는가.
    반환 {해: (곳 수, 덮인 곳 수, 빠진 곳)}. F2 가 없으면 None."""
    f2 = C.PROJECT_ROOT / "F2_Graduation_agent"
    if not (f2 / "graduation" / "credits.py").exists():
        return None
    if str(f2) not in sys.path:
        sys.path.insert(0, str(f2))
    from graduation import credits          # type: ignore[import-not-found]

    def key(r: dict) -> tuple[str, str]:
        return (credits.norm(r["name"]), credits.norm(r.get("dept")))

    out = {}
    for y in years:
        rows = credits.rows(y)
        places = {key(r) for r in rows}
        hit: set[tuple[str, str]] = set()
        for e in entries:
            f = credits.find(y, e["department"], e.get("major"))
            if not f:
                continue
            hit |= {key(r) for r in f["rows"].values()}
            if f["how"] in ("majors", "majors_differ"):          # '전공 배정 전' 줄은 그 학부의 전공 줄 전부를 대표한다
                dn = credits._names(e["department"])
                hit |= {key(r) for r in rows if credits.norm(r.get("dept")) in dn}
        out[y] = (len(places), len(places & hit), sorted("›".join(x for x in reversed(p) if x) for p in places - hit))
    return out


def summarize(doc: dict, entries: list[dict], log: Callable[[str], None] = print) -> dict:
    """판정 결과를 지금 읽으면 선택기가 어떻게 되는가 — 줄 수·이유별 수·별표1 덮임."""
    tiers = [master.tier(doc, e["code"], e["department"], e.get("major"), e.get("why") == "gone") for e in entries]
    count: dict[str, int] = {}
    for st, _until, why in tiers:
        k = st if st != "old" else f"old/{why or '-'}"
        count[k] = count.get(k, 0) + 1
    shown = [e for e, t in zip(entries, tiers) if t[0] != "old"]
    log(f"선택기 {len(entries)}줄 → 고를 수 있는 줄 {len(shown)} (지금 모집 {count.get('current', 0)} · 최근 10년 안에 모집 {count.get('past', 0)})"
        f" · 숨기는 줄 {len(entries) - len(shown)}")
    log("  " + " · ".join(f"{k} {v}" for k, v in sorted(count.items())))
    window = [y for y in range(C.current_year() - 9, doc["latest"] + 1)]
    cov = coverage(shown, window)
    if cov is None:
        log("  (F2_Graduation_agent 가 없어 별표1 덮임은 재지 않았다)")
    else:
        for y, (n, ok, miss) in cov.items():
            log(f"  {y}학년도 별표1 {n}곳 중 {ok}곳을 고를 수 있다" + (f" — 빠진 곳: {', '.join(miss)}" if miss else ""))
    if doc.get("unverified"):
        log(f"  ! 교육과정검색을 끝까지 확인하지 못한 코드 {len(doc['unverified'])}개 — 다시 돌리세요")
    return {"lines": len(entries), "selectable": len(shown), "count": count, "coverage": cov}


def line_codes(entries: list[dict]) -> dict[str, str]:
    """선택기 줄들이 쓰는 학과·전공 코드 → 단과대 코드 (교육과정검색 주소에 둘 다 든다)."""
    codes: dict[str, str] = {}
    for e in entries:
        for c in (e["deptCode"], e.get("majorCode")):
            if c:
                codes.setdefault(c, e["collegeCode"])
    return codes


def run(offline: bool = False, cache: Optional[Path] = None, out: Optional[Path] = None, reclassify: bool = False,
        log: Callable[[str], None] = print) -> dict:
    """실측 → 판정 → master/status.json. 반환: 요약.
    reclassify 면 학교에 접속하지 않고, 지금 결과 파일에 적힌 실측 원본으로 판정만 다시 한다(규칙·별표1 을 고친 뒤)."""
    if not CREDITS.exists():
        raise SourceError(f"별표1 데이터가 없습니다: {CREDITS}")
    target = Path(out or C.BUNDLED_STATUS)
    entries = master.entries()
    tables = load_tables()
    codes = line_codes(entries)
    years = range(CURRICULUM_FIRST_YEAR, max(max(tables), C.current_year()) + 1)
    log(f"학과 마스터 {len(entries)}줄 · 코드 {len(codes)}개 · 별표1 {min(tables)}~{max(tables)} · 교육과정검색 {years[0]}~{years[-1]}")
    if reclassify:
        cur, unknown, before = evidence(json.loads(C.BUNDLED_STATUS.read_text(encoding="utf-8")), codes)
        note = "실측 원본은 그대로"
    else:
        p = Presence(cache or CACHE, offline=offline, log=log)
        cur, unknown, before = p.last_years(codes, years)
        note = f"요청 {p.fetched}건 · 실패 {p.errors}건"
    doc = build(entries, tables, cur, unknown, master.load(), before)
    if doc["unverified"] and target == Path(C.BUNDLED_STATUS):
        # '모른다'를 '교과목 없음'으로 굳히면 살아 있는 줄이 숨는다 — 앱이 읽는 파일은 다 확인됐을 때만 바꾼다
        raise Incomplete(f"교육과정검색을 확인하지 못한 코드가 {len(doc['unverified'])}개라 결과 파일을 바꾸지 않았습니다 ({note}) — "
                         "다시 돌리면 못 받은 것만 묻습니다. 학과 목록에 새 줄이 생겼으면 --reclassify 가 아니라 실측을 돌려야 합니다")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(target)
    log(f"→ {target} ({note})")
    return summarize(doc, master.entries(), log)
