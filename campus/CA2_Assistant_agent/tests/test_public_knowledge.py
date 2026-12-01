"""배포할 캠퍼스 자료를 실제 검색 API와 대화 출처 카드로 확인한다."""
import json
from datetime import date
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from assistant import agent, api, config


@pytest.fixture
def public_client(isolated, monkeypatch):
    monkeypatch.setattr(config, "KNOWLEDGE_DIRS", (config.ROOT / "knowledge",))
    with TestClient(api.app, base_url="http://127.0.0.1:8765") as client:
        yield client


# 화면에 보이는 출처 카드는 최대 세 장이다. 등록한 FAQ 문구 외의 질문으로도
# 해당 답이 이 범위에 드는지 확인한다.
@pytest.mark.parametrize(("question", "expected"), json.loads(
    (config.ROOT / "tests/eval/paraphrases.json").read_text(encoding="utf-8")))
def test_public_question_returns_citable_faq(public_client, question, expected):
    response = public_client.get("/v1/kb/search", params={"q": question, "campus": "gwangju"})
    assert response.status_code == 200
    visible = {hit["id"]: hit for hit in response.json()["results"][:3]}
    assert expected in visible, list(visible)
    hit = visible[expected]
    url = urlsplit(hit["sourceUrl"])
    assert url.scheme == "https" and url.hostname.endswith(".jnu.ac.kr")
    assert hit["kind"] == "faq" and hit["text"] and hit["dept"]
    date.fromisoformat(hit["verifiedAt"])


def test_bundled_documents_and_faqs_have_citations_and_unique_ids():
    ids = set()
    for path in (config.ROOT / "knowledge").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for record in [*data["docs"], *data["faq"]]:
            assert record["id"] and record["id"] not in ids, (path.name, record["id"])
            ids.add(record["id"])
            assert record["dept"] and record["category"] and record["campus"], record["id"]
            url = urlsplit(record["sourceUrl"])
            assert url.scheme == "https" and url.hostname, record["id"]
            date.fromisoformat(record["verifiedAt"])
        for doc in data["docs"]:
            assert doc["title"] and doc["sections"], doc["id"]
            assert all(section["section"] and section["text"] for section in doc["sections"]), doc["id"]
        for faq in data["faq"]:
            assert faq["answer"] and faq["questions"] and all(faq["questions"]), faq["id"]
    assert ids


def test_shared_wifi_and_campus_specific_clinic(public_client):
    for campus in ("yeosu", "hwasun"):
        params = {"q": "에듀롬 아이디 형식", "campus": campus}
        results = public_client.get("/v1/kb/search", params=params).json()["results"]
        assert "eduroam-username" in [hit["id"] for hit in results[:3]]
        params["q"] = "보건진료소 위치"
        results = public_client.get("/v1/kb/search", params=params).json()["results"]
        assert all(hit["campus"] in {campus, "common"} for hit in results)


def test_question_words_alone_do_not_supply_campus_evidence(public_client):
    path = "/v1/kb/search"
    assert public_client.get(path, params={"q": "어디서 봐?"}).json()["results"] == []
    hits = public_client.get(path, params={"q": "오늘 학식 메뉴는 어디서 봐?"}).json()["results"]
    assert hits[0]["id"] == "cafeteria-weekly-menu"
    assert all(hit["category"] == "학생식당" for hit in hits[:3])


@pytest.mark.parametrize("name", ["review_queries.json", "transfer_queries.json"])
def test_public_search_distinguishes_answerable_and_unsupported_queries(public_client, name):
    cases = json.loads((config.ROOT / "tests/eval" / name).read_text(encoding="utf-8"))
    for question, expected in cases["answerable"]:
        hits = public_client.get("/v1/kb/search", params={"q": question}).json()["results"]
        assert expected in [hit["id"] for hit in hits[:3]], question
    for question in cases["outOfScope"]:
        assert not public_client.get("/v1/kb/search", params={"q": question}).json()["results"], question


def test_all_registered_alternatives_find_their_faq(monkeypatch):
    from assistant import kb, search
    monkeypatch.setattr(config, "KNOWLEDGE_DIRS", (config.ROOT / "knowledge",))
    chunks = kb.chunks()
    for faq in (hit for hit in chunks if hit["kind"] == "faq"):
        for question in faq["questions"]:
            assert search.search(question, chunks=chunks)[0]["id"] == faq["id"], question


def test_campus_and_repost_metadata_follow_the_actual_source(public_client):
    def hits(query):
        return public_client.get("/v1/kb/search", params={"q": query, "campus": "gwangju"}).json()["results"]
    assert hits("여수 보건진료소 점심시간") == []
    assert hits("여수 캠퍼스의 에듀롬 계정 형식은?")[0]["campus"] == "common"
    assert hits("광주에서 여수행 셔틀버스 예약 사이트")[0]["category"] == "교통"
    clinic = hits("보건진료소 점심시간")[0]
    assert clinic["publisher"] != clinic["dept"] and "소프트웨어" in clinic["publisher"]
    assert urlsplit(clinic["sourceUrl"]).hostname == "sw.jnu.ac.kr"


@pytest.mark.parametrize(("question", "answer_fragment", "source_url"), [
    ("백도에서 노트북 써도 되는 열람실 알려줘", "백야", "https://lib.jnu.ac.kr/webcontent/info/83"),
    ("오늘 학식 메뉴 어디서 봐?", "주간식단", "https://cnutoday.jnu.ac.kr/Program/MealPlan.aspx"),
    ("야외 풋살장 사용일 며칠 전부터 예약할 수 있어?", "1주일", "https://sports.jnu.ac.kr/sports/19358/subview.do"),
])
def test_public_evidence_reaches_chat_cards_without_a_key(public_client, question, answer_fragment, source_url):
    assert any(t["function"]["name"] == "search_campus_info" for t in agent.specs())
    response = public_client.post("/v1/agent/chat", json={
        "messages": [{"role": "user", "content": question}],
    })
    assert response.status_code == 200
    assert 'event: mode\ndata: "simple"' in response.text
    cards = [part for part in response.text.split("\n\n") if part.startswith("event: card\n")]
    assert any(answer_fragment in card and source_url in card for card in cards)
