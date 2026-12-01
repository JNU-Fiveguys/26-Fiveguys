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


@pytest.mark.parametrize("question", ["홍도랑 백도 토요일 운영시간 각각 알려줘", "백도랑 홍도 토요일 운영시간 각각 알려줘"])
def test_multi_facility_selection_uses_one_request_and_keeps_both_sources(public, monkeypatch, question):
    payloads = []
    def choose(messages):
        payload = json.loads(messages[-1]["content"])
        payloads.append(payload)
        ids = [next(row["id"] for row in payload["sources"] if row["part"] == part) for part in (1, 2)]
        return {"content": json.dumps({"use": ids})}
    monkeypatch.setattr(llm, "chat", choose)
    result = grounding.campus_answer(question, "gwangju")
    assert len(payloads) == 1 and len(result["cards"]) == 2
    assert "토요일에는 휴관" in result["message"] and "06:00~24:00" in result["message"]
    assert result["message"] == "\n\n".join(c["data"]["text"] for c in result["cards"])


def test_partial_multi_question_identifies_the_missing_part(public, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda messages: {"content": '{"use":[1]}'})
    result = grounding.campus_answer("홍도 운영시간이랑 기숙사 입주 모집일 알려줘", "gwangju")
    assert len(result["cards"]) == 1 and "본관" in result["cards"][0]["data"]["text"]
    assert "기숙사 입주 모집일" in result["message"] and "찾지 못" in result["message"]
    monkeypatch.setattr(llm, "chat", lambda *a: pytest.fail("근거 없는 요청을 외부로 보냈습니다"))
    result = grounding.campus_answer("학생식당 유아차 대여랑 헬스장 캐리어 보관", "gwangju")
    assert not result["cards"] and result["message"] == grounding.NO_GUIDE


def test_followups_keep_campus_and_stop_at_a_private_turn(public):
    def turns(*items):
        return [{"role":"user", "content":s} for s in items]
    q = grounding.campus_query(turns("여수 보건진료소 운영시간은?", "그럼 점심시간은?"), standalone=False)
    assert "여수" in q and "보건진료소" in q and not search.search(q)
    q = grounding.campus_query(turns("정보마루는 평일 몇 시까지 해?", "그럼 토요일은?", "그럼 방학 중 평일은?"), standalone=False)
    assert search.search(q)[0]["id"] == "infomaru-weekday"
    assert not grounding.campus_query(turns("여수 보건진료소 운영시간은?", "내 과제 마감일", "그럼 토요일은?"), standalone=False)


@pytest.mark.parametrize(("turns", "expected"), [
    (["백도에서 토욜에 간식 살 곳 있어?", "직원 있을 때 가려면 평일 몇 시까지 돼?"], "coop-library-store"),
    (["공대 쿱스켓 언제 가?", "거기 편의점 점원 몇 시에 퇴근해?"], "coop-engineering-store"),
    (["백도 매점 유인 운영이 몇 시까지야?", "그럼 공대는?"], "coop-engineering-store"),
    (["공대 편의점에 밤에도 갈 수 있어?", "거기 편의점에 점원이 있는 시간이 궁금해",
      "평일 몇 시에 가면 돼?"], "coop-engineering-store"),
    (["새 폰에서 에듀롬 아이디에 학번만 넣어?", "포털 비번 바꿨는데 폰에도 다시 넣어야 해?"], "eduroam-reconnect"),
    (["와이파이 네트워크 이름은?", "포털 암호를 바꿨어. 다시 인증해야 해?"], "eduroam-reconnect"),
    (["풋살장 예약 며칠 전부터야?", "다른 대학 친구도 같이 오면 교내 가격을 내?"], "sports-external-guest"),
])
def test_implicit_public_followup_recovers_its_referent(public, turns, expected):
    history = [{"role": "user", "content": text} for text in turns]
    query = grounding.campus_query(history, standalone=False)
    assert query and search.search(query)[0]["id"] == expected


def test_wifi_followup_does_not_inherit_an_unrelated_or_private_facility(public):
    for previous in ("공대 매점 몇 시까지 해?", "내 와이파이 과제 강의자료를 요약해 줘"):
        turns = [{"role": "user", "content": q} for q in (previous, "포털 비번 바꿨는데 다시 로그인해?")]
        assert not grounding.campus_query(turns, standalone=False)


def test_campus_is_preserved_when_a_followup_repeats_only_the_service(public):
    turns = [{"role": "user", "content": s} for s in
             ("여수 캠퍼스 매점은 어디에 있어?", "그 매점에 직원이 있을 때는 언제야?", "그럼 평일 몇 시까지야?")]
    query = grounding.campus_query(turns, standalone=False)
    assert "여수" in query and not search.search(query, campus="gwangju")


@pytest.mark.parametrize("question", [
    "휴대용 독서확대기 찾으러 지원센터로 가야 해, 열람실로 가야 해?",
    "휴대용 독서확대기는 장애학생지원센터에서 받아, 아니면 열람실에서 받아?",
    "휴대용 독서확대기는 장애학생지원센터랑 열람실 중 어디에 있어?",
])
def test_two_destinations_for_one_item_are_one_question(public, question):
    groups = search.search_groups(question)
    assert len(groups) == 1 and "accessibility-reading-aids" in [hit["id"] for hit in groups[0][1][:3]]


def test_staffed_hours_selection_exposes_meaning_and_only_the_requested_branch(public, monkeypatch):
    messages = [{"role": "user", "content": q} for q in
                ("도서관 별관 편의점은 밤에도 들어갈 수 있어?", "점원한테 물어보려면 몇 시 전에 가야 해?")]
    assert [hit["id"] for hit in search.search(messages[0]["content"])] == ["coop-library-store"]
    def choose(prompt):
        data = json.loads(prompt[-1]["content"])
        assert set(data["aspects"]) == {"운영시간", "유인"}
        assert len(data["sources"]) == 1 and "백도" in data["sources"][0]["text"]
        return {"content": '{"use":[1]}'}
    monkeypatch.setattr(llm, "chat", choose)
    answer = grounding.campus_answer(grounding.campus_query(messages, False), "gwangju")
    assert "17:30" in answer["message"] and len(answer["cards"]) == 1


@pytest.mark.parametrize("question", [
    "타대생 친구랑 풋살장 빌리면 교내 요금이야?",
    "다른 학교 학생과 테니스장을 같이 빌려도 일반 요금이야?",
    "타대생이랑 운동장 빌릴 때 적용되는 요금은?",
])
def test_borrowing_a_facility_is_booking(public, question):
    assert search.search(question)[0]["id"] == "sports-external-guest"


@pytest.mark.parametrize("question", ["풋살장에서 축구화를 빌리면 얼마야?", "테니스장에서 라켓 대여해?",
                                      "공대 쿱스켓에 컵라면 재고가 있어?", "백도 컬러 복사 500원이면 충분해?",
                                      "예향관 프린터로 스캔도 가능해?"])
def test_a_location_alone_does_not_answer_questions_about_services_prices_or_stock(public, question):
    assert not search.search(question)
