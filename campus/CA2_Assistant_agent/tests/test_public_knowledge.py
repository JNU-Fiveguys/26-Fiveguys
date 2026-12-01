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
@pytest.mark.parametrize(("question", "expected"), [
    # 도서관
    ("도서관 백도에 노트북 가져가면 어디 앉아?", "baekdo-laptop-rooms"),
    ("백도 좌석 잡으려면 무슨 앱을 깔아?", "baekdo-seat-booking"),
    ("시험 때 말고도 백도에 밤샘할 자리가 있나?", "baekdo-overnight"),
    ("여름방학 평일에 정보마루 몇 시에 닫지?", "infomaru-weekday"),
    ("정보마루 토요일 오후 두 시까지 열려 있어?", "infomaru-saturday"),
    ("백도 건물 안에 복사기 있어?", "baekdo-copy-room"),
    ("부록 CD 들어 있는 책도 자동반납기로 돌려줄 수 있어?", "library-return-exceptions"),
    ("빌려 본 전자책은 몇 회까지 대출 연장 가능해?", "library-loan-renewals"),
    # 보건진료소
    ("보건실 가려는데 용봉 어느 건물이야?", "clinic-location"),
    ("학교 보건소 12시 반에 문 열어?", "clinic-office-hours"),
    ("대학원 다니는 사람도 교내 보건진료소에서 전문의 볼 수 있어?", "clinic-eligibility"),
    ("학교에서 가정의학과 의사 만날 수 있는 요일은?", "clinic-family-medicine"),
    ("보건소 정신과에 전화 예약하려고 해", "clinic-mental-health-booking"),
    ("용봉 보건진료소에 전화로 물어보고 싶어", "clinic-contact"),
    # 학생증
    ("학생증 분실했어. 용봉에서 다시 발급하는 곳이 어디지?", "student-card-reissue-office"),
    ("종합서비스센터에서 일반 학생증 만들 때 가져갈 서류는?", "student-card-visit-items"),
    ("일반 학생증 잃어버렸는데 재발급 돈 내야 돼?", "student-card-reissue-fee"),
    ("은행에 직접 가서 학생증 체크카드 만들려면 어디 지점이야?", "student-card-bank-visit"),
    ("체크카드형 학생증 휴대폰으로 신청할 QR은 어디 있어?", "student-card-online"),
    ("전남대 포털로 국제학생증 만드는 순서 알려줘", "student-card-international"),
    # 생활관
    ("예향관에 택배 왔는데 몇 층에 가?", "dorm9-parcels"),
    ("예향관 C동에서 빨래하려면 어디로 가?", "dorm9-laundry"),
    ("기숙사 9호관에 프린트할 데 있나?", "dorm9-printing"),
    ("반디라운지에서 공부하려는데 9동 몇 층이지?", "dorm9-study-lounge"),
    ("예향관 방 시설이 망가졌어. 어디에 수리 요청해?", "dorm9-repairs"),
    # 교내 와이파이
    ("와이파이 목록에서 학교 에듀롬 이름이 어떻게 떠?", "eduroam-network"),
    ("eduroam에 로그인할 때 계정 뒤에 붙는 주소가 뭐지?", "eduroam-username"),
    ("와이파이 연결할 때마다 에듀롬 인증을 해야 하나?", "eduroam-reconnect"),
    ("전남대생도 다른 학교에서 eduroam을 쓸 수 있을까?", "eduroam-roaming"),
    ("eduroam이 안 잡히는데 문의할 전화 좀 알려줘", "eduroam-help"),
    # 학생식당
    ("이번 주 제1학생마루 밥 뭐 나오는지 어디서 봐?", "cafeteria-weekly-menu"),
    ("햇들마루에 전화하려는데 식당 번호 좀", "cafeteria-phone"),
    ("폰으로 학식 미리 주문하는 법 알려줘", "cafeteria-mobile-order"),
    ("결제는 했어. 식당 들어갈 때 어떤 화면을 찍으면 돼?", "cafeteria-ticket-scan"),
    ("학식 앱 안 깔았는데 식당에서 직접 계산해도 돼?", "cafeteria-counter-payment"),
    # 생협 매장
    ("전공 교재 학교에서 사려면 서점 몇 층으로 가?", "coop-bookshop"),
    ("캠퍼스에서 필기구나 기념품 파는 데 있어?", "coop-stationery"),
    ("도서관 백도에서 간식 사려면 어디로 가야 해?", "coop-library-store"),
    ("공대 건물 중에 쿱스켓 있는 데가 몇 호관이지?", "coop-engineering-store"),
    ("학생회관에 밤늦게 문 연 편의점 있어?", "coop-student-hall-night"),
    # 교통
    ("용봉캠 주소랑 우편번호가 어떻게 돼?", "transport-campus-address"),
    ("버스 타고 전대 정문 갈 건데 정류장 이름이 전남대후문이야?", "transport-gate-stops"),
    ("학교에서 차로 고속도로 올라갈 때도 용봉 나들목 쓰면 돼?", "transport-expressway"),
    ("폰으로 광주에서 여수 가는 셔틀 어디서 신청하지?", "shuttle-booking-channel"),
    ("여수행 셔틀 갔다 올 건데 돌아올 편은 따로 잡아?", "shuttle-return-booking"),
    # 체육시설
    ("수요일 낮 한 시 반에도 학교 헬스장 써?", "sports-gym-hours"),
    ("이번 일요일 스포츠센터 헬스장 운영하나?", "sports-gym-closures"),
    ("동아리에서 테니스장 잡으려면 며칠 전부터 신청해?", "sports-reservation-window"),
    ("공대 말고 학교 안 풋살장 또 어디에 있어?", "sports-futsal-locations"),
    ("풋살 모임에 타대생 한 명 있으면 일반 요금으로 내?", "sports-external-guest"),
    # 학생생활상담
    ("광주 학생상담센터 몇 층인지 연락처랑 알려줘", "counsel-office"),
    ("개인 심리상담 받으면 회당 얼마고 시간은 얼마나 걸려?", "counsel-cost-duration"),
    ("학생상담 신청할 때 동의서도 같이 보내야 하나?", "counsel-application"),
    ("대학원 다니는데 학교 개인상담 신청 대상 맞아?", "counsel-eligibility"),
    ("상담사 만나기 전에 심리검사만 온라인으로 해 보고 싶어", "counsel-psych-test"),
    # 장애학생 지원
    ("광주 장애학생지원센터 대표 번호 좀 알려줘", "accessibility-center-contact"),
    ("작은 글자를 키워 보려고 휴대용 확대기를 찾고 있어", "accessibility-reading-aids"),
    ("휠체어로 쓸 수 있는 높낮이 테이블은 어디에 있지?", "accessibility-adjustable-desks"),
    ("장애학생 기숙사 우선 입주하려면 신청서를 어디로 내?", "accessibility-housing"),
    ("장애학생 지도교수님은 진로도 같이 봐 주셔?", "accessibility-advisor"),
])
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
