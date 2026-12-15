"""수집기 — 원천 설정의 kind 로 고른다.

    calendar_table  학사일정 표 (JSON 이 박힌 페이지)          → extract.from_table
    jnu_board       전남대 홈페이지 공지사항(ASP.NET 게시판)     → extract.from_post
    k2web           학과·단과대 홈페이지 (K2Web Wizard — 128곳 중 125곳)
    gnuboard        그누보드 (건축디자인학과)
    coursemos       교육혁신본부 사이트의 학부 공지 (자율전공학부(1년))
    xmboard         의과대학 자체 CMS (공지 + 학사일정 달력)
게시판 수집기는 모두 list_posts(cfg, http, pages) · fetch_detail(post, http, cfg) · select(posts, cfg) 를 갖는다.
어느 수집기로 읽을지는 sources/discover.py 가 홈페이지를 보고 정한다. 구조가 다른 사이트가 나오면 파일을 하나 더 만든다.
"""
from . import calendar_table, coursemos, discover, gnuboard, jnu_board, k2web, k2web_discover, xmboard  # noqa: F401

BOARD_KINDS = {"jnu_board": jnu_board, "k2web": k2web, "gnuboard": gnuboard, "coursemos": coursemos, "xmboard": xmboard}
