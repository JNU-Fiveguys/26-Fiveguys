"""카카오맵으로 확인한 쪽문 식당을 기존 명단에 더한다(추가 전용).

python -m meal.kakao_catalog data/survey/kakao_gates_2026-12-14/manifest.json --dry-run

네이버 지도 접근이 막힌 환경에서 공대쪽문·인문대 쪽문 식당가를 보완하려고 만들었다.
네이버 명단(meal.naver_catalog)과 달리 manifest에 없는 식당을 제외하지 않는다.
네이버로 이미 확인된 식당은 덮어쓰지 않으며, 기존 공공 후보(existingPlaceId)는
도로명·건물번호가 같을 때만 다시 살린다. 과거 research·attrs 값은 보존한다.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .availability import DISTRICTS, USER_EXCLUDED_KAKAO_IDS, candidate_active
from .import_places import (
    DEFAULT_REGISTRY as LEGACY_REGISTRY, ImportPlacesError, _assert_unchanged,
    _atomic_write, _check_kakao_pending, _check_place, _encoded, _json, _kakao_pending,
    _lock, _read_optional, _registry,
)
from .naver_catalog import DEFAULT_REGISTRY as NAVER_REGISTRY, MAX_CAMPUS_DISTANCE_M, _address_key, _naver_registry
from .places import CAMPUS_CENTER, DATA_DIR, PLACES_DIR, SCHEMA_PATH, _hours_errors, _validator, distance_m, recommendation_ready

DEFAULT_REGISTRY = DATA_DIR / "kakao_place_ids.json"
KAKAO_URL = "https://place.map.kakao.com/{}"


def _manifest(raw: bytes, path: Path, today: date) -> dict:
    value = _json(raw, path)
    place_schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    fields = {
        "kakaoPlaceId": {"type": "string", "pattern": "^[1-9][0-9]*$"},
        "existingPlaceId": {"type": "string", "pattern": r"^p_[0-9]{3,4}$"},
        "name": place_schema["properties"]["name"], "address": place_schema["properties"]["address"],
        "category": {"enum": [c for c in place_schema["properties"]["category"]["enum"] if c not in {"카페·베이커리", "학식"}]},
        "district": {"enum": sorted(DISTRICTS)},
        "lat": place_schema["properties"]["lat"], "lng": place_schema["properties"]["lng"],
        "coordinateSource": {"type": "object", "minProperties": 1},
        "priceContext": {"enum": ["in_store", "delivery", "unknown"]},
        "menuStatus": {"enum": ["confirmed", "unconfirmed", "empty"]},
        "menus": place_schema["$defs"]["menuObservation"]["properties"]["menus"],
        "hours": {"type": "array", "items": place_schema["$defs"]["attrs"]["properties"]["hours"]["items"]},
        "checkedAt": {"type": "string", "format": "date"},
        "notes": {"type": "array", "items": {"type": "string", "maxLength": 2000}},
    }
    schema = {
        "type": "object", "additionalProperties": False,
        "required": ["version", "checkedAt", "places"],
        "properties": {
            "version": {"const": 1}, "checkedAt": {"type": "string", "format": "date"},
            "description": {"type": "string"},
            "places": {"type": "array", "minItems": 1, "maxItems": 500, "items": {
                "type": "object", "additionalProperties": False,
                "required": [k for k in fields if k not in {"existingPlaceId", "menuStatus", "checkedAt"}],
                "properties": fields,
            }},
        }, "$defs": place_schema["$defs"],
    }
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value), key=lambda e: str(e.path))
    if errors:
        raise ImportPlacesError(f"카카오 명단 {errors[0].json_path}: {errors[0].message}")
    if date.fromisoformat(value["checkedAt"]) > today:
        raise ImportPlacesError("카카오 명단 checkedAt이 미래입니다.")
    ids, old_ids = set(), set()
    for row in value["places"]:
        if date.fromisoformat(row.get("checkedAt", value["checkedAt"])) > today:
            raise ImportPlacesError("카카오 식당 행 checkedAt이 미래입니다.")
        kid, old_id = row["kakaoPlaceId"], row.get("existingPlaceId")
        if kid in ids or (old_id and old_id in old_ids):
            raise ImportPlacesError("카카오 명단의 kakaoPlaceId 또는 existingPlaceId가 중복되었습니다.")
        ids.add(kid)
        if old_id:
            old_ids.add(old_id)
        if not row["name"].strip() or not row["address"].strip():
            raise ImportPlacesError("카카오 명단의 식당 이름·주소는 비어 있으면 안 됩니다.")
        if distance_m(row["lat"], row["lng"], *CAMPUS_CENTER) > MAX_CAMPUS_DISTANCE_M:
            raise ImportPlacesError(f"{row['name']}: 전남대 주변 2km 밖 좌표입니다. 주소·좌표를 재확인하세요.")
        hour_errors = _hours_errors(row["hours"])
        if hour_errors:
            raise ImportPlacesError(f"{row['name']}: " + "; ".join(hour_errors))
    return value


def _kakao_registry(raw: bytes | None, path: Path) -> dict:
    if raw is None:
        return {"version": 1, "nextId": 1, "kakaoPlaceIds": {}, "reservedIds": []}
    value = _json(raw, path)
    if not isinstance(value, dict) or set(value) != {"version", "nextId", "kakaoPlaceIds", "reservedIds"}:
        raise ImportPlacesError("카카오 ID registry 형식이 잘못되었습니다.")
    _registry(_encoded({"version": value["version"], "nextId": value["nextId"],
                        "sourceIds": value["kakaoPlaceIds"], "reservedIds": value["reservedIds"]}), path)
    return value


def _merge(row: dict, old: dict | None, pid: str, checked_at: str) -> dict:
    kid = row["kakaoPlaceId"]
    url = KAKAO_URL.format(kid)
    value = copy.deepcopy(old) if old else {"version": 1, "id": pid, "source": "team", "sourceId": "kakao:" + kid}
    value.update({key: row[key] for key in ("name", "address", "category", "lat", "lng")})
    value["sourceStatus"] = "active"
    value["availability"] = {
        "status": "listed", "provider": "kakao", "checkedAt": checked_at, "sourceUrl": url,
        "naverPlaceId": None, "kakaoPlaceId": kid,
        "observedName": row["name"], "observedAddress": row["address"], "district": row["district"],
        "addressVerified": True, "nearby": True,
        "reason": f"공개 카카오맵에서 동일 주소의 전남대 {row['district']} 식당으로 확인(네이버 지도 접근 불가 환경)",
    }
    if kid in USER_EXCLUDED_KAKAO_IDS:
        # 조사 기록은 남기되 사용자 지정 제외는 명단을 다시 적용해도 되살리지 않는다.
        value["availability"].update(status="excluded", reason=USER_EXCLUDED_KAKAO_IDS[kid])
    priced = [{k: copy.deepcopy(m[k]) for k in ("name", "price", "main", "orderWindow") if k in m} for m in row["menus"]
              if type(m.get("price")) is int and m["price"] > 0 and type(m.get("main")) is bool
              and m.get("priceContext", row["priceContext"]) == "in_store"]
    menu_status = row.get("menuStatus", "confirmed" if row["menus"] else "empty")
    menu_confirmed = row["priceContext"] == "in_store" and menu_status == "confirmed" and bool(priced)
    value["menuObservation"] = {
        "sourceUrl": url, "checkedAt": checked_at, "priceContext": row["priceContext"],
        "menus": copy.deepcopy(row["menus"]), "status": "confirmed" if menu_confirmed else "unconfirmed",
        "note": f"카카오맵 장소 화면의 매장 '메뉴' 탭(배달 탭 아님) 관찰. 메뉴 상태: {menu_status}. 원본 관찰·좌표 출처는 적용 manifest에 보관합니다.",
    }
    hours_confirmed = bool(row["hours"])
    value["hoursObservation"] = {
        "sourceUrl": url, "checkedAt": checked_at, "status": "confirmed" if hours_confirmed else "unconfirmed",
        "hours": copy.deepcopy(row["hours"]), "hoursContext": "in_store",
        "note": "카카오맵 장소 화면의 영업시간 관찰. 기존 attrs/research를 덮어쓰지 않습니다.",
    }
    if old:  # 더 최근 확인값은 과거 명단 재적용으로 되돌리지 않는다.
        for field in ("menuObservation", "hoursObservation"):
            previous = old.get(field, {})
            if previous.get("checkedAt", "") > checked_at:
                value[field] = copy.deepcopy(previous)
    attrs = value.setdefault("attrs", {"status": "partial"})
    main_confirmed = menu_confirmed and any(m["main"] for m in priced)
    for key, confirmed, observed in (("menus", main_confirmed, priced), ("hours", hours_confirmed, row["hours"])):
        if key not in attrs and confirmed:
            attrs[key] = copy.deepcopy(observed)
    if "research" not in value:
        sources = [{"id": "kakao-place", "url": url, "title": row["name"] + " 카카오맵", "type": "directory",
                    "observedAt": checked_at, "addressMatch": True,
                    "note": "같은 주소의 지점 확인. 지도 등록 확인은 실시간 영업 중 보증이 아님"}]
        facts = {}
        for key, confirmed, observed in (("menus", main_confirmed, priced), ("hours", hours_confirmed, row["hours"])):
            fact = {"status": "confirmed" if confirmed else "unconfirmed", "sourceIds": ["kakao-place"] if confirmed else [],
                    "note": "카카오맵 매장 게시값을 확인했습니다." if confirmed else "매장 기준 정보 미확인. 추정하지 않습니다."}
            if confirmed:
                fact["value"] = copy.deepcopy(observed)
            facts[key] = fact
        unknown = [k for k in ("menus", "hours", "mealType", "takeout", "verifiedAt", "verifiedBy") if k not in attrs]
        unknown += [k for k in ("break", "lastOrder") if not attrs.get("hours") or not all(k in h for h in attrs["hours"])]
        value["research"] = {"checkedAt": checked_at, "method": "web", "identityStatus": "matched",
                             "queries": [row["name"] + " " + row["address"]], "sources": sources, "facts": facts,
                             "unknownFields": unknown,
                             "notes": list(row["notes"]) + ["공개 카카오맵 화면 관찰이며 현장 검증이 아닙니다."]}
    return value


def apply_kakao_catalog(manifest_path: str | Path, *, places_dir: str | Path = PLACES_DIR,
                        registry_path: str | Path = DEFAULT_REGISTRY, naver_registry_path: str | Path = NAVER_REGISTRY,
                        legacy_registry_path: str | Path = LEGACY_REGISTRY,
                        dry_run: bool = False, today: date | None = None) -> dict:
    """명단을 검증한 뒤 ID 예약 → places 순서로 저장한다. 명단 밖 식당은 그대로 둔다."""
    source, places, registry, naver_registry, legacy_registry = (
        Path(p).resolve() for p in (manifest_path, places_dir, registry_path, naver_registry_path, legacy_registry_path))
    others = (source, registry, naver_registry, legacy_registry)
    pending = _kakao_pending(legacy_registry)
    if pending in others or len(set(others)) != 4 or any(p.is_relative_to(places) for p in others):
        raise ImportPlacesError("manifest와 세 ID registry는 places 밖의 서로 다른 파일이어야 합니다.")
    if places.name == "samples":
        raise ImportPlacesError("실제 식당은 samples 폴더에 반영할 수 없습니다.")
    today = today or datetime.now(timezone(timedelta(hours=9))).date()
    source_raw = source.read_bytes()
    manifest = _manifest(source_raw, source, today)
    job = _encoded({"manifest": hashlib.sha256(source_raw).hexdigest(),
                    "targets": [str(places), str(registry), str(naver_registry)]})
    _check_kakao_pending(legacy_registry, job)
    raws = {p: _read_optional(p) for p in (registry, naver_registry, legacy_registry)}
    saved = _kakao_registry(raws[registry], registry)
    naver = _naver_registry(raws[naver_registry], naver_registry)
    legacy = _registry(raws[legacy_registry], legacy_registry)
    snapshots = {source: source_raw, **raws}
    existing_paths = set(places.glob("*.json"))
    existing, paths = {}, {}
    validator = _validator()
    for path in sorted(existing_paths):
        raw = path.read_bytes()
        snapshots[path] = raw
        record = _json(raw, path)
        _check_place(record, path, validator, today)
        if record["id"] in existing:
            raise ImportPlacesError("기존 식당 ID가 중복되었습니다.")
        existing[record["id"]], paths[record["id"]] = record, path
    mapping = dict(saved["kakaoPlaceIds"])
    owners = {pid: kid for kid, pid in mapping.items()}
    reserved = set(saved["reservedIds"]) | set(naver["reservedIds"]) | set(legacy["reservedIds"]) | set(existing)
    next_id = max(saved["nextId"], naver["nextId"], legacy["nextId"], max((int(p[2:]) for p in reserved), default=0) + 1)
    output, selected, rows = copy.deepcopy(existing), set(), []
    for row in sorted(manifest["places"], key=lambda r: int(r["kakaoPlaceId"])):
        kid, requested = row["kakaoPlaceId"], row.get("existingPlaceId")
        if requested and requested not in existing:
            raise ImportPlacesError(f"existingPlaceId {requested} 파일이 없습니다.")
        if requested and kid in mapping and mapping[kid] != requested:
            raise ImportPlacesError("existingPlaceId와 카카오 ID registry가 충돌합니다.")
        pid = mapping.get(kid) or requested
        if pid and pid in owners and owners[pid] != kid:
            raise ImportPlacesError("여러 카카오 ID를 같은 식당 ID로 병합할 수 없습니다.")
        if pid is None:
            if next_id > 9999:
                raise ImportPlacesError("식당 ID가 9999개를 초과했습니다.")
            pid, next_id = f"p_{next_id:04d}", next_id + 1
        old = existing.get(pid)
        if old:
            evidence = old.get("availability", {})
            if evidence.get("provider") == "naver" and evidence.get("status") == "listed":
                raise ImportPlacesError(f"{pid}는 네이버로 확인된 식당입니다. 카카오 명단으로 덮어쓰지 않습니다.")
            if evidence.get("naverPlaceId") is not None:
                raise ImportPlacesError(f"{pid}는 다른 네이버 지점으로 기록되어 있습니다. 자동 병합하지 않습니다.")
            if evidence.get("provider") == "kakao" and evidence.get("kakaoPlaceId") != kid:
                raise ImportPlacesError(f"{pid}는 다른 카카오 지점으로 기록되어 있습니다.")
            if _address_key(old.get("address", "")) != _address_key(row["address"]):
                raise ImportPlacesError(f"{pid}의 기존 주소와 카카오 확인 주소가 다릅니다. 자동 병합하지 않습니다.")
        # registry에만 있고 파일이 없는 ID는 저장 도중 중단된 흔적이다. 같은 카카오 지점에
        # 예약된 ID이므로 새 ID를 다시 뽑지 않고 그 ID로 파일을 다시 만든다.
        if pid in selected:
            raise ImportPlacesError("같은 식당 ID를 여러 명단 행에 사용할 수 없습니다.")
        mapping[kid], owners[pid] = pid, kid
        reserved.add(pid)
        selected.add(pid)
        output[pid] = _merge(row, old, pid, row.get("checkedAt", manifest["checkedAt"]))
        rows.append({"kakaoPlaceId": kid, "placeId": pid, "created": old is None,
                     **({"recovered": True} if old is None and kid in saved["kakaoPlaceIds"] else {})})
    writes = {}
    for pid, value in sorted(output.items()):
        path = paths.get(pid, places / f"{pid}.json")
        _check_place(value, path, validator, today)
        snapshots.setdefault(path, None)
        if value != existing.get(pid):
            writes[path] = _encoded(value)
    reserve_list = sorted(reserved, key=lambda p: (int(p[2:]), p))
    next_id = max(next_id, max((int(p[2:]) for p in reserved), default=0) + 1)
    new = {registry: {"version": 1, "nextId": next_id, "kakaoPlaceIds": dict(sorted(mapping.items())), "reservedIds": reserve_list},
           naver_registry: {**naver, "nextId": next_id, "reservedIds": reserve_list},
           legacy_registry: {**legacy, "nextId": next_id, "reservedIds": reserve_list}}
    before = {registry: saved, naver_registry: naver, legacy_registry: legacy}
    registry_writes = {p: _encoded(v) for p, v in new.items() if v != before[p] or raws[p] is None}
    report = {"selectedCount": len(selected), "totalPlaces": len(output),
              "created": sum(r["created"] for r in rows),
              "recovered": sum(r.get("recovered", False) for r in rows),
              "updated": sum(path in existing_paths for path in writes),
              "unchanged": len(output) - len(writes),
              "active": sum(candidate_active(p) for p in output.values()),
              "ready": sum(recommendation_ready(p) for p in output.values()),
              "registriesChanged": sorted(p.name for p in registry_writes), "dryRun": dry_run, "places": rows}
    if dry_run:
        return report
    for directory in {places, *(p.parent for p in new)}:
        directory.mkdir(parents=True, exist_ok=True)
    lock_paths = {places.parent / f".{places.name}.import.lock"} | {p.parent / f".{p.name}.import.lock" for p in new}
    with ExitStack() as stack:
        for lock_path in sorted(lock_paths):
            stack.enter_context(_lock(lock_path))
        if set(places.glob("*.json")) != existing_paths:
            raise ImportPlacesError("작업 중 places 파일 목록이 바뀌었습니다.")
        for path, expected in snapshots.items():
            _assert_unchanged(path, expected)
        # 지점→ID를 먼저 남겨야 재시도할 때 같은 번호를 쓴다. 공공 등록부에
        # 예약이 반영되기 전까지는 다른 가져오기가 그 번호를 쓰지 못하게 한다.
        _check_kakao_pending(legacy_registry, job)
        if registry in registry_writes and legacy_registry in registry_writes and not pending.exists():
            _atomic_write(pending, job)
        for path in (registry, legacy_registry, naver_registry):
            if path in registry_writes:
                _atomic_write(path, registry_writes[path])
        pending.unlink(missing_ok=True)
        for path, raw in writes.items():
            _atomic_write(path, raw)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--places-dir", type=Path, default=PLACES_DIR)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--naver-registry", type=Path, default=NAVER_REGISTRY)
    parser.add_argument("--legacy-registry", type=Path, default=LEGACY_REGISTRY)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    report = apply_kakao_catalog(args.manifest, places_dir=args.places_dir, registry_path=args.registry,
                                 naver_registry_path=args.naver_registry, legacy_registry_path=args.legacy_registry,
                                 dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
