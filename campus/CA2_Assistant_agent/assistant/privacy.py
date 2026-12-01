"""보내기 전 개인정보 확인 (CA2-R32) — 학번·주민등록번호·비밀번호처럼 보이는 것이 있으면 LLM 으로 보내기 전에 한 번 묻는다."""
from __future__ import annotations

import re

_CHECKS = (
    ("주민등록번호", re.compile(r"\b\d{6}\s*-\s*[1-4]\d{6}\b")),
    ("학번", re.compile(r"학번\D{0,6}\d{5,10}|\b\d{5,10}\s*(?:학번|번\s*학생)")),
)
_PASSWORD_LABEL = re.compile(r"(?:비밀\s*번호|비번|패스워드|password|암호(?!화|학))(?:은|는|이|가|을|를|도)?\s*", re.I)
_DISCUSSION = re.compile(r"(?:바꾸|바꾼|바꿨|바꿔|바뀌|바뀐|변경|재설정|초기화|재입력|입력|재인증|인증|잊어|잊었|분실|찾기|만료)[가-힣]*[.,!?？~]*")
_MIXED_VALUE = re.compile(r"(?=[\w!@#$%&*.-]{4,})(?=[\w!@#$%&*.-]*[A-Za-z])(?=[\w!@#$%&*.-]*[0-9!@#$%&*])[\w!@#$%&*.-]+")


def _password_value(text: str) -> bool:
    for label in _PASSWORD_LABEL.finditer(text):
        tail = text[label.end():].lstrip()
        assigned = tail.startswith((":", "=", "："))
        value = re.match(r"\S+", tail.lstrip(":=：").lstrip() if assigned else tail)
        if not value:
            continue
        if assigned or (len(value[0]) >= 4 and not _DISCUSSION.fullmatch(value[0])):
            return True
        if _DISCUSSION.fullmatch(value[0]) and _MIXED_VALUE.search(tail[value.end():][:80]):
            return True
    return False


def find(text: str) -> list[str]:
    text = text or ""
    found = [label for label, pat in _CHECKS if pat.search(text)]
    if _password_value(text):
        found.append("비밀번호")
    return found
