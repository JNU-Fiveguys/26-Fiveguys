"""배포할 캠퍼스 자료를 실제 검색 API와 대화 출처 카드로 확인한다."""
import json
import re
from datetime import date
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from assistant import agent, api, config, kb, search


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
    assert url.scheme == "https" and (url.hostname.endswith(".jnu.ac.kr")
                                      or (hit["id"] == "student-card-international"
                                          and hit["sourceUrl"] == "https://www.isic.co.kr/chunnam/chunnamIndex.jsp"))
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


def test_evidence_ledger_matches_every_bundled_section_and_faq(monkeypatch):
    folder = config.ROOT / "knowledge"
    monkeypatch.setattr(config, "KNOWLEDGE_DIRS", (folder,))
    ledger = (folder / "출처검토.md").read_text(encoding="utf-8")
    refs = dict(re.findall(r"^\[(s\d+)\]: (https://\S+)$", ledger, re.M))
    rows = re.findall(r"^\| `([^`]+)` \| [^|]+ \| \[[^\]]+\]\[(s\d+)\] \|$", ledger, re.M)
    assert rows and len(dict(rows)) == len(rows)
    expected = {(hit["docId"] + "#" + hit["section"] if hit["kind"] == "doc" else hit["id"]): hit["sourceUrl"]
                for hit in kb.chunks()}
    assert {key: refs[ref] for key, ref in rows} == expected


@pytest.mark.parametrize(("question", "fragments", "url_part"), [
    ("예향관 9C동 세탁기가 몇 층에 있어?", ("1층과 4층",), "/Facility/Status/9"),
    ("기숙사 9호관 택배 받는 곳이 몇 층이야?", ("상가 1층", "06:00~24:00"), "/Facility/Status/9"),
    ("예향관 독서실 몇 층이야?", ("상가 2층", "9B동 4층", "24시간"), "/Facility/Status/9"),
    ("예향관 시설 고장 수리 문의 전화번호", ("062-460-5114",), "/Organization"),
    ("정보마루 2층 멀티미디어존 토요일에 써도 돼?", ("멀티미디어존", "토요일에 운영하지"), "/info/83"),
    ("훼손된 일반 학생증 반납하면 재발급 비용이 들어?", ("현금 2,000원", "반납", "면제"), "/studentID"),
    ("체크카드 겸용 학생증은 어디에서 방문 신청해?", ("방문 수령", "광주은행", "학기의 발급 공지"), "/studentID"),
    ("국제학생증은 어디에서 신청해?", ("학적 승인", "발급비"), "/chunnam/chunnamIndex.jsp"),
])
def test_corrected_facts_link_to_the_page_that_supports_them(public_client, question, fragments, url_part):
    hits = public_client.get("/v1/kb/search", params={"q": question}).json()["results"]
    assert hits and url_part in hits[0]["sourceUrl"]
    assert all(fragment in hits[0]["text"] for fragment in fragments)


@pytest.mark.parametrize("question", [
    "백도에서 노트북 빌릴 수 있어?", "예향관에서 세탁기를 대여할 수 있어?", "백도에서 노트북을 충전할 수 있어?",
    "예향관 무인 프린터 가격 알려줘", "제1학생마루에서 기념품은 얼마야?", "교내 서점에서 교재를 대여해?",
    "학식 식권 환불 기준은 어떻게 돼?", "보건진료소에서 진료비를 카드로 결제할 수 있어?",
])
def test_knowledge_of_an_item_does_not_imply_an_unlisted_service(public_client, question):
    assert public_client.get("/v1/kb/search", params={"q": question}).json()["results"] == []


def test_broken_local_records_leave_valid_local_and_bundled_facts_readable(monkeypatch, tmp_path):
    data = {"docs": [{"id":"bad-section","sections":[{"text":42},False]}, None],
            "faq": [[], {"questions":["누락"]}, {"id":"bad","campus":[],"questions":["오류"],"answer":"오류"},
                    {"id":"local-valid","questions":[None, "임시 시설 안내"],"answer":"임시 시설 운영 안내"}]}
    (tmp_path / "mixed.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "bad.json").write_text("[", encoding="utf-8")
    monkeypatch.setattr(config, "KNOWLEDGE_DIRS", (config.ROOT / "knowledge", tmp_path))
    chunks = kb.chunks()
    local = next(c for c in chunks if c["id"] == "local-valid")
    assert local["questions"] == ["임시 시설 안내"] and local["campus"] == "common"
    assert search.search("예향관 택배보관실 위치", chunks=chunks)[0]["id"] == "dorm9-parcels"
