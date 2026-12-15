"""의과대학 홈페이지(medicine.jnu.ac.kr) 게시판 — K2Web 이 아닌 자체 CMS (2026-11-25 실측).

화면(/board/?board=<게시판>&site=<사이트>&mn=<메뉴>)은 빈 틀만 내려주고 스크립트가 목록을 따로 불러 채운다.
그 스크립트와 같은 요청을 보낸다 — 같은 주소의 /board/lists/ · /board/view/ 에 X-Requested-With 머리글을 붙인 GET.
  목록  /board/lists/?board=…&site=…&mn=…&page=N → table tbody tr: td.t_title a(…post_idx=<번호>) · td.t_date · td.t_user
  상세  /board/view/?board=…&site=…&mn=…&post_idx=<번호> → .board-view__title · .board-view__contents
  학사일정 게시판(메뉴 '학사일정')은 목록 대신 달력 자료를 준다 — textarea.schedule_calendar_data 안의 JSON
        [{"date": "2026-12-15", "title": "(~12. 21.) 2026학년도 제2학기 6년제 1·2학년 기말시험", "href": …}, …]
        의과대학은 학년별 시험·실습 일정이 학교 학사일정 표와 다르다 → 이 달력을 표 행처럼 읽는다(extract.from_table).
공지사항 › '학생' 게시판은 로그인해야 열린다('게시판 접근권한이 존재하지 않습니다') — 공개된 게시판만 읽으므로 건너뛰고
'대학일반' 등 다음 공지 게시판을 쓴다. 로그인 게시판을 읽으려 하지 않는다.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Optional
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from .base import FormatChanged, Http, Post, SourceError, finish, recent
from .jnu_board import is_academic

_LINK = re.compile(r"""href=["']([^"']*?/board/\?board=([\w-]+)&(?:amp;)?site=([\w-]+)&(?:amp;)?mn=(\d+))["'][^>]*>\s*([^<]{1,24}?)\s*<""")
_TITLE_END = re.compile(r"^\(\s*[~∼]\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?\s*\)\s*")      # 제목 앞의 '(~12. 21.)' = 끝나는 날
_AJAX = {"X-Requested-With": "XMLHttpRequest"}


def _q(cfg: dict, board: Optional[str] = None, mn: Optional[str] = None) -> str:
    return f"board={board or cfg['board']}&site={cfg['site']}&mn={mn or cfg['mn']}"


def _page_url(cfg: dict, board: Optional[str] = None, mn: Optional[str] = None) -> str:
    return f"{cfg['base']}/board/?{_q(cfg, board, mn)}"


def _fragment(cfg: dict, http: Http, kind: str, extra: str = "", board: Optional[str] = None, mn: Optional[str] = None) -> str:
    """화면의 스크립트가 부르는 조각(lists·view). 접근 권한이 없으면 SourceError."""
    page = _page_url(cfg, board, mn)
    text = http.get(f"{cfg['base']}/board/{kind}/?{_q(cfg, board, mn)}{extra}", headers={**_AJAX, "Referer": page}).text
    if "<title>Message</title>" in text[:300]:
        m = re.search(r"alert\('([^']+)'\)", text)
        raise SourceError(m.group(1) if m else "게시판을 열 수 없습니다")
    return text


def discover(first, http: Http) -> Optional[dict]:
    """첫 화면의 /board/?board=… 링크에서 공개된 공지 게시판(+ 학사일정 달력)을 찾는다."""
    links = _LINK.findall(first.text)
    if not links:
        return None
    base = f"{urlparse(first.url).scheme}://{urlparse(first.url).netloc}"
    soup = BeautifulSoup(first.text, "lxml")
    notice: list[tuple[str, str, str, str]] = []           # (게시판, 사이트, 메뉴, 이름)
    calendar = None
    for a in soup.select("a[href*='/board/?board=']"):
        q = parse_qs(urlparse(a["href"]).query)
        board, site, mn = (q.get(k, [""])[0] for k in ("board", "site", "mn"))
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if not (board and site and mn and label):
            continue
        ups = []                                            # 윗메뉴 이름
        cur = a
        while cur is not None and getattr(cur, "name", None) != "body":
            cur = cur.parent
            if cur is not None and cur.name == "li":
                f = cur.find("a")
                if f is not None and f is not a:
                    ups.append(re.sub(r"\s+", "", f.get_text(" ", strip=True)))
        path = " ".join(ups)
        if label == "학사일정" and calendar is None:
            calendar = {"board": board, "mn": mn}
        if re.search(r"대학원|자료실|갤러리|동문|소식지|칼럼|연구|상담|건의|신고", f"{label} {path}"):
            continue
        if "공지" in label or "공지" in path:
            item = (board, site, mn, label if "공지" in label else f"공지사항 › {label}")
            if item[:3] not in [n[:3] for n in notice]:
                notice.append(item)
    cfg = None
    notice.sort(key=lambda n: 0 if n[3].startswith("공지사항 › ") else 1)     # '공지사항' 아래의 게시판(학생·대학일반)부터
    for board, site, mn, label in notice[:5]:              # 로그인 게시판은 건너뛰고 글이 열리는 첫 게시판
        probe = {"base": base, "site": site, "board": board, "mn": mn}
        try:
            http.get(_page_url(probe))                      # 화면을 먼저 연다(세션)
            if re.search(r"post_idx=\d+", _fragment(probe, http, "lists")):
                cfg = {**probe, "boardLabel": label}
                break
        except SourceError:
            continue
    if cfg is None and calendar is None:
        return None
    if cfg is None:
        site = notice[0][1] if notice else parse_qs(urlparse(links[0][0].replace("&amp;", "&")).query).get("site", [""])[0]
        cfg = {"base": base, "site": site, "board": calendar["board"], "mn": calendar["mn"], "boardLabel": "학사일정"}
    return {"kind": "xmboard", **cfg, "boardUrl": _page_url(cfg), "calendar": calendar, "category": None,
            "categoryParam": None, "categoryLabel": None, "discoveredAt": datetime.now().isoformat(timespec="seconds")}


def list_posts(cfg: dict, http: Http, pages: int) -> list[Post]:
    if cfg.get("calendar") and cfg["calendar"].get("board") == cfg["board"]:
        return []                                           # 공개 공지 게시판이 없어 달력만 읽는 경우
    posts: dict[str, Post] = {}
    http.get(_page_url(cfg))
    for page in range(1, pages + 1):
        soup = BeautifulSoup(_fragment(cfg, http, "lists", f"&page={page}"), "lxml")
        rows = soup.select("table tbody tr")
        if page == 1 and not rows:
            raise FormatChanged("의과대학 게시판 목록(table tbody tr)을 찾지 못했습니다")
        found = 0
        for tr in rows:
            a = tr.select_one("td.t_title a[href]")
            m = re.search(r"post_idx=(\d+)", a["href"]) if a else None
            if not m:
                continue
            d = tr.select_one("td.t_date")
            w = tr.select_one("td.t_user")
            posted = re.search(r"\d{4}-\d{2}-\d{2}", d.get_text()) if d else None
            posts.setdefault(m.group(1), Post(
                post_id=m.group(1), title=re.sub(r"\s+", " ", a.get_text(" ", strip=True)),
                url=f"{_page_url(cfg)}&type=view&post_idx={m.group(1)}", posted_at=posted.group(0) if posted else None,
                writer=w.get_text(" ", strip=True) if w else None,
                pinned=not re.fullmatch(r"\d+", (tr.select_one("td.t_num").get_text(strip=True) if tr.select_one("td.t_num") else "0"))))
            found += 1
        if found == 0:
            break
    return list(posts.values())


def fetch_detail(post: Post, http: Http, cfg: Optional[dict] = None) -> Post:
    if not cfg:
        raise SourceError("의과대학 게시판 설정이 없습니다")
    soup = BeautifulSoup(_fragment(cfg, http, "view", f"&post_idx={post.post_id}"), "lxml")
    t = soup.select_one(".board-view__title")
    if t:
        post.title = re.sub(r"^제목\s*", "", re.sub(r"\s+", " ", t.get_text(" ", strip=True)))
    post.attachments = [{"name": re.sub(r"\s+", " ", a.get_text(" ", strip=True)) or "첨부",
                         "url": a["href"] if a["href"].startswith("http") else cfg["base"] + a["href"]}
                        for a in soup.select("a[href]") if re.search(r"download|/file/", a["href"])]
    return finish(post, soup.select_one(".board-view__contents") or soup.select_one(".board_view_contents"))


def select(posts: list[Post], cfg: Optional[dict] = None) -> list[Post]:
    return [p for p in recent(posts) if is_academic(p.title, None)]


def parse_calendar(html: str, today: Optional[date] = None) -> list[dict]:
    """학사일정 조각 → [{start, end, title}] (calendar_table 과 같은 모양 → extract.from_table).
    제목 앞의 '(~12. 21.)' 은 끝나는 날이다 — 떼어서 end 로 쓴다(시작보다 앞 달이면 해가 넘어간 것)."""
    soup = BeautifulSoup(html, "lxml")
    box = soup.select_one("textarea.schedule_calendar_data")
    raw = box.get_text() if box else (re.search(r"\[\s*\{\s*\"date\".*?\}\s*\]", html, re.S) or [""])[0]
    try:
        rows = json.loads(raw) if raw else []
    except ValueError as e:
        raise FormatChanged(f"학사일정 달력 자료를 읽지 못했습니다: {e}") from e
    out = []
    for r in rows:
        start, title = str(r.get("date") or "").strip(), re.sub(r"\s+", " ", str(r.get("title") or "")).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start) or not title:
            continue
        end = start
        m = _TITLE_END.match(title)
        if m:
            title = title[m.end():].strip()
            y, mo, d = int(start[:4]), int(m.group(1)), int(m.group(2))
            try:
                e = date(y + (1 if mo < int(start[5:7]) else 0), mo, d)
                end = e.isoformat() if e.isoformat() >= start else start
            except ValueError:
                pass
        out.append({"start": start, "end": end, "title": title})
    return out


def calendar_rows(cfg: dict, http: Http) -> list[dict]:
    cal = cfg.get("calendar")
    if not cal:
        return []
    http.get(_page_url(cfg, cal["board"], cal["mn"]))
    return parse_calendar(_fragment(cfg, http, "lists", board=cal["board"], mn=cal["mn"]))


def calendar_url(cfg: dict) -> str:
    cal = cfg.get("calendar") or {}
    return _page_url(cfg, cal.get("board"), cal.get("mn"))
