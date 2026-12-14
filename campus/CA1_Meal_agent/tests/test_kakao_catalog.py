"""카카오 쪽문 명단: 추가 전용 반영·네이버 기록 보호·재실행·출처 연결 경계."""
import json
from datetime import date

import pytest

from meal import kakao_catalog, naver_catalog
from meal.availability import (
    USER_EXCLUDED_NAVER_IDS, availability_verified, fresh_hours_observation,
    fresh_store_menu_observation, map_url, place_identity,
)
from meal.import_places import ImportPlacesError
from meal.places import SAMPLES_DIR, check_dirs, recommendation_ready

TODAY = date(2026, 12, 14)


def krow(kid="777", **changes):
    return {"kakaoPlaceId": kid, "name": "쪽문 밥집 " + kid, "address": "전남광주통합특별시 북구 우치로126번길 7 1층",
            "category": "한식", "district": "공대쪽문", "lat": 35.1788, "lng": 126.9126,
            "coordinateSource": {"provider": "semas", "match": "exact_road_building"},
            "priceContext": "in_store", "menus": [{"name": "제육덮밥", "price": 6000, "main": True},
                                                  {"name": "김치전골", "price": 16000, "main": False}],
            "hours": [{"days": list("월화수목금토일"), "open": "10:30", "close": "21:00"}],
            "notes": ["카카오 매장 메뉴 탭 확인"], **changes}


def nrow(nid="12345", **changes):
    return {"naverPlaceId": nid, "name": "네이버 밥집 " + nid, "address": "광주 북구 우치로 94 1층",
            "category": "한식", "district": "후문", "lat": 35.177, "lng": 126.914,
            "coordinateSource": {"file": "data/raw/semas_radius.json"},
            "menus": [{"name": "정식", "price": 8500, "main": True}],
            "hours": [{"days": list("월화수목금토일"), "open": "10:00", "close": "20:00"}],
            "priceContext": "in_store", "sourceUrl": f"https://pcmap.place.naver.com/restaurant/{nid}/home",
            "menuSourceUrl": f"https://pcmap.place.naver.com/restaurant/{nid}/menu/list",
            "notes": ["공개 메뉴·영업시간 확인"], **changes}


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def paths(tmp_path):
    return {"places_dir": tmp_path / "places", "registry_path": tmp_path / "kakao_place_ids.json",
            "naver_registry_path": tmp_path / "naver_place_ids.json", "legacy_registry_path": tmp_path / "place_ids.json"}


def run_kakao(paths, rows, **kwargs):
    manifest = paths["places_dir"].parent / "kakao_manifest.json"
    dump(manifest, {"version": 1, "checkedAt": "2026-12-14", "places": rows})
    return kakao_catalog.apply_kakao_catalog(manifest, **paths, today=TODAY, **kwargs)


def run_naver(paths, rows):
    manifest = paths["places_dir"].parent / "naver_manifest.json"
    dump(manifest, {"version": 1, "checkedAt": "2026-11-11", "places": rows})
    return naver_catalog.apply_naver_catalog(manifest, places_dir=paths["places_dir"], registry_path=paths["naver_registry_path"],
                                             legacy_registry_path=paths["legacy_registry_path"], today=TODAY)


def semas_place(paths, pid, address, **changes):
    value = read(SAMPLES_DIR / "s_01.json")
    value.update(id=pid, source="semas", sourceId="OLD-" + pid, sourceStatus="active", address=address, **changes)
    dump(paths["places_dir"] / (pid + ".json"), value)
    return value


def test_kakao_places_are_added_without_excluding_others_and_reapply_is_a_no_op(paths):
    run_naver(paths, [nrow("100")])
    naver_place = read(paths["places_dir"] / "p_0101.json")
    report = run_kakao(paths, [krow("900"), krow("800", district="상대", address="전남광주통합특별시 북구 반룡로 56 2층")])
    assert report["created"] == 2 and report["active"] == 3 and report["ready"] == 3
    assert read(paths["places_dir"] / "p_0101.json") == naver_place  # 명단 밖 네이버 식당은 그대로
    assert read(paths["registry_path"])["kakaoPlaceIds"] == {"800": "p_0102", "900": "p_0103"}
    # 다른 생성기도 새 ID를 보도록 네이버·공공 registry 예약을 함께 올린다.
    for name in ("naver_registry_path", "legacy_registry_path"):
        assert {"p_0102", "p_0103"} <= set(read(paths[name])["reservedIds"]) and read(paths[name])["nextId"] == 104
    place = read(paths["places_dir"] / "p_0103.json")
    assert place["sourceId"] == "kakao:900" and place_identity(place["availability"]) == ("kakao", "900")
    assert place["availability"]["naverPlaceId"] is None and place["availability"]["district"] == "공대쪽문"
    assert place["menuObservation"]["sourceUrl"] == "https://place.map.kakao.com/900"
    assert recommendation_ready(place) and fresh_store_menu_observation(place) and fresh_hours_observation(place)
    assert map_url(place["availability"]) == "https://place.map.kakao.com/900"
    before = {p.name: p.read_bytes() for p in paths["places_dir"].glob("*.json")}
    again = run_kakao(paths, [krow("900"), krow("800", district="상대", address="전남광주통합특별시 북구 반룡로 56 2층")])
    assert again["created"] == again["updated"] == 0 and not again["registriesChanged"]
    assert {p.name: p.read_bytes() for p in paths["places_dir"].glob("*.json")} == before
    assert not check_dirs([paths["places_dir"]], today=TODAY).errors


def test_naver_reapply_keeps_kakao_places_and_user_exclusion(paths):
    run_kakao(paths, [krow("900")])
    subway = next(iter(set(USER_EXCLUDED_NAVER_IDS) - {"2097663323"}))
    run_naver(paths, [nrow("100"), nrow(subway, address="광주 북구 우치로 124 1층")])
    kakao_place = read(paths["places_dir"] / "p_0101.json")
    assert kakao_place["availability"]["provider"] == "kakao" and kakao_place["availability"]["status"] == "listed"
    created = {read(p)["availability"].get("naverPlaceId") for p in paths["places_dir"].glob("*.json")}
    assert subway not in created  # 사용자 제외 행은 명단에 있어도 새로 만들지 않는다


def test_existing_semas_candidate_is_reused_only_at_the_same_address(paths):
    old = semas_place(paths, "p_0036", "전남광주통합특별시 북구 우치로 126",
                      availability={"status": "excluded", "provider": "naver", "checkedAt": "2026-11-11",
                                    "sourceUrl": "https://map.naver.com/p/search/x", "naverPlaceId": None,
                                    "observedName": "", "observedAddress": "", "district": None,
                                    "addressVerified": False, "nearby": False, "reason": "명단 밖"})
    report = run_kakao(paths, [krow("9213899", existingPlaceId="p_0036", address="전남광주통합특별시 북구 우치로 126")])
    place = read(paths["places_dir"] / "p_0036.json")
    assert report["created"] == 0 and report["updated"] == 1
    assert place["source"] == "semas" and place["sourceId"] == old["sourceId"]
    assert place["availability"]["provider"] == "kakao" and place["availability"]["kakaoPlaceId"] == "9213899"
    assert all(place["attrs"][k] == v for k, v in old["attrs"].items())
    with pytest.raises(ImportPlacesError, match="주소"):
        run_kakao(paths, [krow("9213899", existingPlaceId="p_0036", address="전남광주통합특별시 북구 우치로 128")])


def test_kakao_manifest_never_overwrites_a_naver_verified_place(paths):
    run_naver(paths, [nrow("100")])
    with pytest.raises(ImportPlacesError, match="네이버로 확인된"):
        run_kakao(paths, [krow("900", existingPlaceId="p_0101", address="광주 북구 우치로 94 1층")])


def test_kakao_identity_requires_its_own_place_source():
    place = {"id": "p_0200", "availability": {
        "status": "listed", "provider": "kakao", "checkedAt": "2026-12-14", "sourceUrl": "https://place.map.kakao.com/900",
        "naverPlaceId": None, "kakaoPlaceId": "900", "observedName": "밥집", "observedAddress": "광주 북구 우치로 1",
        "district": "공대쪽문", "addressVerified": True, "nearby": True, "reason": "확인"},
        "menuObservation": {"sourceUrl": "https://place.map.kakao.com/900", "checkedAt": "2026-12-14", "status": "confirmed",
                            "priceContext": "in_store", "menus": [{"name": "덮밥", "price": 6000, "main": True}]}}
    assert availability_verified(place) and fresh_store_menu_observation(place)
    place["menuObservation"]["sourceUrl"] = "https://place.map.kakao.com/901"  # 다른 카카오 장소
    assert not fresh_store_menu_observation(place)
    place["menuObservation"]["sourceUrl"] = "https://pcmap.place.naver.com/restaurant/900/menu"
    assert not fresh_store_menu_observation(place)
    place["availability"]["kakaoPlaceId"] = "0900"
    assert not availability_verified(place)
