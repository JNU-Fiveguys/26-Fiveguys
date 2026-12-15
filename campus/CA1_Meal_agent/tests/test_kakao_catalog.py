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
from meal.places import DATA_DIR, SAMPLES_DIR, check_dirs, recommendation_ready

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


@pytest.mark.parametrize("failed", ["registry_path", "legacy_registry_path", "naver_registry_path"])
def test_registry_failure_retry_matches_clean_import(paths, monkeypatch, failed):
    rows = [krow("701"), krow("702")]
    clean = {k: p.parent / "clean" / p.name for k, p in paths.items()}
    for target in (paths, clean):
        run_naver(target, [nrow("100")])
        run_kakao(target, [krow("700")])
    run_kakao(clean, rows)
    write = kakao_catalog._atomic_write

    def fail(path, raw):
        if path == paths[failed]:
            raise OSError("disk full")
        write(path, raw)

    with monkeypatch.context() as patch:
        patch.setattr(kakao_catalog, "_atomic_write", fail)
        with pytest.raises(OSError, match="disk full"):
            run_kakao(paths, rows)

    def snapshot(target):
        return {p.name: p.read_bytes() for p in [*target.values(), *target["places_dir"].iterdir()] if p.is_file()}

    before = snapshot(paths)
    run_kakao(paths, rows, dry_run=True)
    assert snapshot(paths) == before
    run_kakao(paths, rows)
    assert snapshot(paths) == snapshot(clean)
    assert not run_kakao(paths, rows)["registriesChanged"]
    run_naver(paths, [nrow("100"), nrow("101")])  # 복구 후 다른 가져오기도 다시 가능하다.


def test_incomplete_kakao_reservation_cannot_be_reused(paths, monkeypatch):
    from meal.import_places import import_places

    write = kakao_catalog._atomic_write

    def fail(path, raw):
        if path == paths["legacy_registry_path"]:
            raise OSError("disk full")
        write(path, raw)

    with monkeypatch.context() as patch:
        patch.setattr(kakao_catalog, "_atomic_write", fail)
        with pytest.raises(OSError):
            run_kakao(paths, [krow("701")])
    csv = paths["places_dir"].parent / "places.csv"
    csv.write_text("sourceId,name,category,address,lat,lng\n"
                   "A,밥집,한식,광주 북구 용봉로 77,35.1765,126.9095\n", encoding="utf-8")
    with pytest.raises(ImportPlacesError, match="카카오"):
        import_places(csv, paths["places_dir"], paths["legacy_registry_path"], today=TODAY)
    with pytest.raises(ImportPlacesError, match="카카오"):
        run_naver(paths, [nrow("100")])
    with pytest.raises(ImportPlacesError, match="카카오"):
        run_kakao({**paths, "registry_path": csv.with_name("other.json")}, [krow("701")])
    with pytest.raises(ImportPlacesError, match="카카오"):
        run_kakao(paths, [krow("702")])
    assert not list(paths["places_dir"].glob("*.json"))
    run_kakao(paths, [krow("701")])
    assert read(paths["registry_path"])["kakaoPlaceIds"] == {"701": "p_0101"}
    import_places(csv, paths["places_dir"], paths["legacy_registry_path"], today=TODAY)
    assert read(paths["legacy_registry_path"])["sourceIds"]["A"] == "p_0102"


@pytest.mark.parametrize("fail_at", [1, 2])
def test_interrupted_kakao_import_can_be_rerun_with_the_reserved_ids(paths, monkeypatch, fail_at):
    rows = [krow("701"), krow("702", address="전남광주통합특별시 북구 우치로126번길 9 1층")]
    real_write, calls = kakao_catalog._atomic_write, {"places": 0}

    def flaky_write(path, raw):
        if path.parent == paths["places_dir"].resolve():
            calls["places"] += 1
            if calls["places"] == fail_at:
                raise OSError("disk full")
        real_write(path, raw)

    monkeypatch.setattr(kakao_catalog, "_atomic_write", flaky_write)
    with pytest.raises(OSError):
        run_kakao(paths, rows)
    reserved = read(paths["registry_path"])["kakaoPlaceIds"]
    assert set(reserved) == {"701", "702"} and len(set(reserved.values())) == 2
    monkeypatch.setattr(kakao_catalog, "_atomic_write", real_write)
    report = run_kakao(paths, rows)
    # 새 ID를 다시 뽑지 않고, 저장되지 못한 파일만 예약된 ID로 다시 만든다.
    assert read(paths["registry_path"])["kakaoPlaceIds"] == reserved
    assert report["recovered"] == 2 - (fail_at - 1)
    assert sorted(p.name for p in paths["places_dir"].glob("*.json")) == sorted(pid + ".json" for pid in reserved.values())
    assert run_kakao(paths, rows)["recovered"] == 0 and run_kakao(paths, rows)["unchanged"] == 2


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


def test_every_recorded_kakao_menu_has_raw_evidence():
    """manifest의 메뉴·가격은 모두 조사 원문(raw_observations.txt 또는 menu_recheck.json)에 있어야 한다."""
    folder = DATA_DIR / "survey" / "kakao_gates_2026-12-14"
    lines = {line.split(" | ")[0].strip(): line
             for line in (folder / "raw_observations.txt").read_text(encoding="utf-8").splitlines() if " | " in line}
    recheck = {p["kakaoPlaceId"]: {(m["name"], m["price"]) for m in p["menus"]}
               for p in read(folder / "menu_recheck.json")["places"]}
    missing = []
    for row in read(folder / "manifest.json")["places"]:
        line, kid = lines[row["kakaoPlaceId"]], row["kakaoPlaceId"]
        for menu in row["menus"]:
            listed = (f"{menu['name']}={menu['price']}" in line if menu["price"] is not None
                      else menu["name"] in line)
            if not listed and (menu["name"], menu["price"]) not in recheck.get(kid, set()):
                missing.append((row["name"], menu["name"], menu["price"]))
    assert missing == []


def test_both_naver_catalogs_keep_the_eng_side_gate_moves():
    """README의 selected_catalog와 all_candidates 어느 쪽을 재적용해도 공대쪽문 이동이 유지된다."""
    from scripts.gate_changes import MOVED
    folder = DATA_DIR / "survey" / "naver_2026-11-11"
    moved_naver = {read(DATA_DIR / "places" / f"{pid}.json")["availability"]["naverPlaceId"] for pid in MOVED}
    for name in ("selected_catalog.json", "all_candidates.json"):
        rows = {r["naverPlaceId"]: r for r in read(folder / name)["places"]}
        assert {rows[nid]["district"] for nid in moved_naver} == {"공대쪽문"}, name
    for pid in MOVED:
        assert read(DATA_DIR / "places" / f"{pid}.json")["availability"]["district"] == "공대쪽문"


def test_user_excluded_kakao_place_stays_excluded_on_reapply(paths, monkeypatch):
    monkeypatch.setitem(kakao_catalog.USER_EXCLUDED_KAKAO_IDS, "703", "사용자 지정 제외")
    run_kakao(paths, [krow("703")])
    place = next(read(p) for p in paths["places_dir"].glob("*.json"))
    assert place["availability"]["status"] == "excluded" and place["availability"]["reason"] == "사용자 지정 제외"
    assert not availability_verified(place)
    assert run_kakao(paths, [krow("703")])["unchanged"] == 1
