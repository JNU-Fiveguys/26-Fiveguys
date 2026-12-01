"""공개 근거 선택과 화면 카드, 학사 도구와의 경계에 대한 회귀 테스트."""
import json

import pytest

from assistant import agent, config, grounding, llm, search


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setattr(config, "KNOWLEDGE_DIRS", (config.ROOT / "knowledge",))


@pytest.mark.parametrize("raw", [
    "근거에 없는 자유 답변", '{"use":[0]}', '{"use":[999]}', '{"use":[true]}', '{"use":["1"]}',
    '{"use":[1,2,3,4]}', '{"use":[1', '["1"]',
])
def test_invalid_or_empty_selection_never_creates_a_card(public, monkeypatch, raw):
    hits = search.search("중앙도서관 운영시간")
    monkeypatch.setattr(llm, "chat", lambda *a: {"content": raw})
    assert grounding.answer("중앙도서관 운영시간", hits) == {"message": grounding.SELECTION_FAILED, "cards": []}


def test_model_can_decline_all_sources_without_displaying_candidates(public, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a: {"content": '{"use":[]}'})
    assert grounding.answer("중앙도서관 운영시간", search.search("중앙도서관 운영시간")) == {
        "message": grounding.NO_GUIDE, "cards": []}


def test_choice_order_and_budget_control_which_text_and_cards_can_appear(public, monkeypatch):
    hits = search.search("학생증 재발급")
    assert len(hits) >= 3
    monkeypatch.setattr(config, "TOOL_RESULT_CHARS", 1800)
    offered = [dict(hits[0], text="a" * 2000), *hits[1:3]]
    def choose(messages):
        sources = json.loads(messages[-1]["content"])["sources"]
        assert [source["text"] for source in sources] == [h["text"] for h in offered[1:]]
        return {"content": '```json\n{"use":[2,1,2],"answer":"다른 설명"}\n```'}
    monkeypatch.setattr(llm, "chat", choose)
    result = grounding.answer("학생증 재발급", offered)
    texts = [c["data"]["text"] for c in result["cards"]]
    assert texts == [offered[2]["text"], offered[1]["text"]]
    assert result["message"] == "\n\n".join(texts)
    monkeypatch.setattr(config, "TOOL_RESULT_CHARS", 1)
    assert grounding.answer("학생증 재발급", offered) == {"message": grounding.NO_GUIDE, "cards": []}


@pytest.mark.parametrize("connected", [False, True])
def test_crisis_is_answered_locally_in_either_mode(monkeypatch, connected):
    def unexpected(*args, **kwargs):
        pytest.fail("위기 안내가 모델을 호출했습니다")
    monkeypatch.setattr(llm, "available", lambda: connected)
    monkeypatch.setattr(llm, "chat", unexpected)
    monkeypatch.setattr(llm, "stream", unexpected)
    for campus, phone in (("gwangju", "062-530-3787"), ("yeosu", "061-659-6214")):
        events = dict(agent.run([{"role": "user", "content": "너무 우울해서 죽고 싶어"}], campus=campus))
        assert phone in events["delta"] and "109" in events["delta"] and "119" in events["delta"]


def test_public_followup_only_sends_facility_terms(public, monkeypatch):
    sent = []
    def select(messages):
        sent.append(json.loads(messages[-1]["content"]))
        return {"content": '{"use":[1]}'}
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat", select)
    messages = [{"role":"user","content":"이름은 가상이야. 정보마루 평일 운영시간은?"},
                {"role":"assistant","content":"이전 대화만의 메모"},
                {"role":"user","content":"그럼 토요일은?"}]
    events = list(agent.run(messages))
    assert "09:00~13:00" in dict(events)["delta"] and len(sent) == 1
    assert "정보마루" in sent[0]["question"] and "토요일" in sent[0]["question"]
    assert all(term not in str(sent) for term in ("이름은 가상", "이전 대화만의 메모"))
    messages[0]["content"] = "정보마루에서 볼 내 강의자료 요약해줘"
    assert not grounding.campus_query(messages, standalone=False)


def test_academic_help_without_key_points_to_desktop(public):
    events = dict(agent.run([{"role": "user", "content": "다음 주 시험 일정 알려줘"}]))
    assert "학사 화면" in events["delta"] and "card" not in events


def test_public_search_does_not_end_a_mixed_tool_turn(public, monkeypatch):
    rounds = []
    def stream(messages, tools):
        rounds.append(list(messages))
        if len(rounds) == 1:
            yield "message", {"role": "assistant", "tool_calls": [
                {"id": "a", "function": {"name": "search_campus_info", "arguments": '{"query":"홍도 운영시간"}'}},
                {"id": "b", "function": {"name": "create_reminder", "arguments": '{"title":"반납","at":"16:00"}'}},
            ]}
        else:
            yield "delta", "알림 미리보기를 확인해 주세요."
            yield "message", {"role": "assistant", "content": "알림 미리보기를 확인해 주세요."}
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda m: {"content": '{"use":[1]}'})
    monkeypatch.setattr(llm, "stream", stream)
    events = list(agent.run([{"role": "user", "content": "홍도 운영시간 알려주고 반납 알림도 만들어줘"}]))
    assert len(rounds) == 2 and any(k == "pending" for k, _ in events)
    assert any(k == "card" and data["type"] == "source" for k, data in events)
    assert "알림 미리보기" in "".join(data for k, data in events if k == "delta")
