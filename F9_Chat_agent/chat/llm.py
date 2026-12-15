"""LLM 호출 — OpenAI 호환 POST {base}/chat/completions (tools 포함, 스트리밍 없음).

표준 라이브러리(urllib)만 쓴다. 바깥 서버(config.LLM_*)든 내장 모델(local_llm — llama-server)이든 같은 요청이다.

모델과 주고받는 글의 모양 — **학습 데이터와 한 글자도 다르지 않게** (AI 저장소 src/common.py 와 같은 규칙)
    보낼 때  앞선 assistant 턴의 도구 호출은 OpenAI 모양(tool_calls)이 아니라 학습 때의 글로 펴서 보낸다(wire_messages):
                 <tool_call>{"name": "list_events", "arguments": {"from": "…", "to": "…"}}</tool_call>
             이름 먼저 · 인자는 키 정렬 · 줄바꿈 없음. tool_calls 로 보내면 llama-server 의 chat template 이
             <tool_call> 안에 줄바꿈을 넣어 학습 때와 다른 프롬프트가 된다(2026-11-27 /apply-template 로 확인).
    받을 때  llama-server 는 이 모델의 도구 호출을 tool_calls 가 아니라 content 의 글로 돌려준다
             → content 안의 <tool_call>…</tool_call> 을 읽어 tool_calls 로 바꾼다(read_message).
             tool_calls 를 직접 주는 서버(AI팀 GPU 서버)의 응답은 그대로 둔다.
돌려주는 값은 OpenAI 형식: choices[0].message = {content?, tool_calls?[].function.{name, arguments(JSON 문자열)}}
실패는 도메인 예외로 바꾼다 — api.py 가 HTTP 상태로 옮긴다.
    NotConfigured → 503 · Unreachable(연결·타임아웃·5xx) → 502 · AuthFailed(401·403) → 502 · BadResponse → 502
"""
from __future__ import annotations

import http.client
import json
import re
import socket
import urllib.error
import urllib.request
from typing import Any, Optional

from . import config as C

TOOL_CALL_OPEN = "<tool_call>"
TOOL_CALL_CLOSE = "</tool_call>"
_THINK = re.compile(r"<think>.*?(?:</think>\s*|\Z)", re.DOTALL)        # 닫히지 않은 <think> 꼬리도 지운다
_TOOL_CALL = re.compile(re.escape(TOOL_CALL_OPEN) + r"\s*(.*?)\s*" + re.escape(TOOL_CALL_CLOSE), re.DOTALL)


class LLMError(Exception):
    """LLM 쪽 실패 — str(e) 가 사용자에게 보일 한글 문장이다."""


class NotConfigured(LLMError):
    pass


class Unreachable(LLMError):
    pass


class AuthFailed(LLMError):
    pass


class BadResponse(LLMError):
    pass


# ---------------------------------------------------------------- 보낼 때 — 학습 때의 글로

def tool_call_text(name: Any, arguments: Any) -> str:
    """도구 호출 하나를 학습 데이터와 같은 글로 — "name" 먼저, "arguments" 는 키 정렬(안쪽까지), 줄바꿈 없음."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            pass
    if isinstance(arguments, dict):
        arguments = json.loads(json.dumps(arguments, ensure_ascii=False, sort_keys=True))
    body = json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False)
    return f"{TOOL_CALL_OPEN}{body}{TOOL_CALL_CLOSE}"


def wire_messages(messages: list[dict]) -> list[dict]:
    """모델에 보낼 messages — assistant 의 tool_calls 는 content 글로 펴고, 나머지는 role · content 만 남긴다."""
    out = []
    for m in messages:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            parts = [tool_call_text((tc.get("function") or {}).get("name"), (tc.get("function") or {}).get("arguments", {}))
                     for tc in m["tool_calls"]]
            content = (m.get("content") or "").strip()
            out.append({"role": "assistant", "content": "\n".join(parts) if not content else content + "\n" + "\n".join(parts)})
        else:
            out.append({"role": m["role"], "content": m.get("content") or ""})
    return out


# ---------------------------------------------------------------- 받을 때 — content 의 <tool_call> 읽기

def _first_json_object(text: str) -> Optional[dict]:
    """문자열 안에서 첫 번째 균형 잡힌 JSON 객체 (따옴표 안의 중괄호는 무시)."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except ValueError:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


def parse_tool_calls(text: str) -> list[dict]:
    """모델이 쓴 글 → [{"name", "arguments"}]. 도구 호출이 없으면 빈 목록.
    <tool_call>…</tool_call> 블록을 차례로 읽고, 블록이 없는데 여는 태그나 "name" 이 보이면 글 전체에서 첫 JSON 객체를 본다."""
    text = _THINK.sub("", text or "").strip()
    found = []
    for m in _TOOL_CALL.finditer(text):
        obj = _first_json_object(m.group(1))
        if obj and "name" in obj:
            found.append(obj)
    if not found and (TOOL_CALL_OPEN in text or '"name"' in text):
        obj = _first_json_object(text)
        if obj and "name" in obj:
            found.append(obj)
    calls = []
    for obj in found:
        args = obj.get("arguments", obj.get("parameters", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        calls.append({"name": str(obj["name"]), "arguments": args if isinstance(args, dict) else {}})
    return calls


def read_message(msg: dict) -> dict:
    """서버가 준 message 를 OpenAI 모양으로 맞춘다 — tool_calls 가 있으면 그대로, 없으면 content 의 <tool_call> 을 읽는다."""
    if msg.get("tool_calls"):
        return msg
    content = msg.get("content")
    if not isinstance(content, str):
        return msg
    calls = parse_tool_calls(content)
    if calls:
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_{i}", "type": "function",
             "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
            for i, c in enumerate(calls, 1)]}
    text = _THINK.sub("", content).strip()
    if TOOL_CALL_OPEN in text:                          # 잘린 도구 호출 — 태그를 사용자에게 보여 주지 않는다("다시 말씀해 주세요")
        text = ""
    return {**msg, "content": text}


# ---------------------------------------------------------------- 호출

def not_configured_text() -> str:
    """대화를 보낼 수 없는 이유 — 내장 모델이면 '아직 없다 / 내려받는 중' 을 알려 준다."""
    if C.llm_mode() == "local":
        from . import local_llm
        return local_llm.not_ready_text()
    return C.MSG["not_configured"]


def _endpoint() -> tuple[str, str, str, float, str]:
    """(base_url, key, model, timeout, 연결 실패 문장) — 내장 모델이면 llama-server 를 띄우고 준비될 때까지 기다린다."""
    mode = C.llm_mode()
    if mode == "remote":
        return C.LLM_BASE_URL, C.LLM_API_KEY, C.LLM_MODEL, C.LLM_TIMEOUT, C.MSG["unreachable"]
    if mode == "local":
        from . import local_llm
        try:
            base, key = local_llm.ensure_running()
        except local_llm.LocalError as e:
            raise (NotConfigured if e.kind == "not_ready" else Unreachable)(str(e)) from e
        return base, key, C.LOCAL_LLM_MODEL, C.LOCAL_LLM_TIMEOUT, C.MSG["local_unreachable"]
    raise NotConfigured(C.MSG["not_configured"])


def complete(messages: list[dict], tools: list[dict]) -> dict:
    """한 번 부르고 choices[0].message 를 돌려준다 ({content?, tool_calls?})."""
    base, key, model, timeout, unreachable = _endpoint()
    body: dict[str, Any] = {"model": model, "messages": wire_messages(messages), "temperature": C.TEMPERATURE,
                            "max_tokens": C.MAX_TOKENS, "stream": False}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise AuthFailed(C.MSG["auth"]) from e
        if e.code >= 500:
            raise Unreachable(unreachable) from e
        raise BadResponse(f"{C.MSG['bad_response']} (HTTP {e.code})") from e
    except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError, http.client.HTTPException) as e:
        raise Unreachable(unreachable) from e
    try:
        data = json.loads(raw)
        msg = data["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise BadResponse(C.MSG["bad_response"]) from e
    if not isinstance(msg, dict):
        raise BadResponse(C.MSG["bad_response"])
    return read_message(msg)
