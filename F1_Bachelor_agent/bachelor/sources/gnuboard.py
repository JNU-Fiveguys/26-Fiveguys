"""그누보드 게시판 — K2Web 이 아닌 학과 홈페이지 (2026-11-25 실측: 공학대학 건축디자인학과 adcnu.jnu.ac.kr).

  목록  GET <base>/bbs/board.php?bo_table=<table>&page=N
        #bo_list table tbody tr → td.td_subject a[href](…/<table>/<글번호> 또는 board.php?…&wr_id=<글번호>),
        td.td_datetime ('26-10-22' · 올해 글은 '10-22' · 오늘 글은 '14:03'), tr.bo_notice = 상단 고정
  상세  #bo_v_title(.bo_v_tit) · #bo_v_info 의 날짜 · #bo_v_con(본문) · #bo_v_file a[href*=download]
말머리 탭이 없어 제목으로 학사 글을 거른다(is_academic).
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional
from urllib.parse import parse_qs, urljoin, urlparse

from .base import FormatChanged, Http, Post, finish, recent
from .jnu_board import is_academic

_LINK = re.compile(r"""href=["']([^"']*?/bbs/board\.php\?bo_table=([\w-]+))["'][^>]*>([^<]{0,30})""")


def _posted(text: str, today: Optional[date] = None) -> Optional[str]:
    """'26-10-22' · '2026-10-22' · '10-22'(올해) · '14:03'(오늘) → YYYY-MM-DD."""
    today = today or date.today()
    t = text.strip()
    m = re.search(r"(\d{2,4})[-.](\d{1,2})[-.](\d{1,2})", t)
    if m:
        y = int(m.group(1))
        y += 2000 if y < 100 else 0
        return f"{y:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{1,2})[-.](\d{1,2})", t)
    if m:
        return f"{today.year:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    if re.fullmatch(r"\d{1,2}:\d{2}", t):
        return today.isoformat()
    return None


def discover(first, http: Http) -> Optional[dict]:
    """첫 화면에 그누보드 게시판 링크(board.php?bo_table=…)가 있으면 그중 공지 게시판."""
    links = _LINK.findall(first.text)
    if not links:
        return None
    base = f"{urlparse(first.url).scheme}://{urlparse(first.url).netloc}"
    pick = next(((u, t, lab) for u, t, lab in links if re.search(r"notice|공지", f"{t} {lab}", re.I)), None)
    if pick is None:
        return None
    _u, table, _lab = pick
    return {"kind": "gnuboard", "base": base, "table": table, "boardLabel": "공지사항",
            "boardUrl": f"{base}/bbs/board.php?bo_table={table}", "category": None, "categoryParam": None,
            "categoryLabel": None, "discoveredAt": datetime.now().isoformat(timespec="seconds")}


def list_posts(cfg: dict, http: Http, pages: int) -> list[Post]:
    posts: dict[str, Post] = {}
    for page in range(1, pages + 1):
        soup = http.soup(f"{cfg['base']}/bbs/board.php?bo_table={cfg['table']}&page={page}")
        box = soup.select_one("#bo_list")
        if page == 1 and box is None:
            raise FormatChanged("그누보드 게시판 목록(#bo_list)을 찾지 못했습니다")
        found = 0
        for tr in (box.select("tbody tr") if box else []):
            a = tr.select_one(".td_subject a[href], .bo_tit a[href]")
            if a is None:
                continue
            href = urljoin(cfg["base"], a["href"])
            q = parse_qs(urlparse(href).query)
            m = re.search(r"/(\d+)/?$", urlparse(href).path)
            pid = (q.get("wr_id") or [None])[0] or (m.group(1) if m else None)
            if not pid:
                continue
            d = tr.select_one(".td_datetime")
            posts.setdefault(pid, Post(post_id=pid, title=re.sub(r"\s+", " ", a.get_text(" ", strip=True)), url=href,
                                       posted_at=_posted(d.get_text()) if d else None,
                                       pinned="bo_notice" in (tr.get("class") or [])))
            found += 1
        if found == 0:
            break
    return list(posts.values())


def fetch_detail(post: Post, http: Http, cfg: Optional[dict] = None) -> Post:
    soup = http.soup(post.url)
    t = soup.select_one("#bo_v_title .bo_v_tit") or soup.select_one("#bo_v_title")
    if t:
        post.title = re.sub(r"\s+", " ", t.get_text(" ", strip=True))
    info = soup.select_one("#bo_v_info")
    if info:
        posted = _posted(info.get_text(" ", strip=True))
        if posted:
            post.posted_at = posted
    post.attachments = [{"name": re.sub(r"\s+", " ", a.get_text(" ", strip=True)), "url": urljoin(post.url, a["href"])}
                        for a in soup.select("#bo_v_file a[href]") if "download" in a["href"]]
    return finish(post, soup.select_one("#bo_v_con"))


def select(posts: list[Post], cfg: Optional[dict] = None) -> list[Post]:
    return [p for p in recent(posts) if is_academic(p.title, None)]
