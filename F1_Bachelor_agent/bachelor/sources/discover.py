"""홈페이지 주소 하나 → 그 사이트의 학사 공지 게시판 (원천 ③·④) — 사이트 종류를 가려 맞는 수집기로 보낸다.

전남대 단과대학·학부 홈페이지 128곳 실측(2026-11-25):
    K2Web Wizard    125곳   → k2web_discover (메뉴에서 공지 게시판·말머리 '학사' 찾기)
    그누보드          1곳   → gnuboard   (공학대학 건축디자인학과)
    coursemos         1곳   → coursemos  (자율전공학부(1년) — 교육혁신본부 사이트의 '학부 공지사항')
    자체 CMS          1곳   → xmboard    (의과대학 — 공개 공지 게시판 + 학사일정 달력)
모든 학과가 같은 방식으로 되지는 않는다 — 새 종류가 나오면 수집기를 하나 더 만들고 여기에 잇는다(요구사항정의서 전역 G7).
반환하는 게시판 설명에는 항상 kind 가 있고, pipeline 이 그 kind 의 수집기(sources.BOARD_KINDS)로 읽는다.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from . import coursemos, gnuboard, k2web_discover, xmboard
from .base import FormatChanged, Http


def discover(homepage: str, http: Http, today: Optional[date] = None) -> dict:
    first = http.get(homepage)
    if k2web_discover.is_k2web(first.text):
        return k2web_discover.discover(homepage, http, today, first=first)
    for mod in (gnuboard, coursemos, xmboard):
        found = mod.discover(first, http)
        if found:
            return found
    raise FormatChanged(f"{homepage} 에서 공지 게시판을 찾지 못했습니다 — 주소를 직접 지정해 주세요")


def identity(board: dict) -> str:
    """읽는 게시판이 바뀌었는지 가리는 키."""
    return f"{board.get('kind') or 'k2web'}|{board.get('boardUrl') or ''}|{board.get('category') or ''}"
