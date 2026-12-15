"""2026-12-14 쪽문 조사가 의도적으로 바꾼 등록 기록을 과거 스냅샷 비교에서 구분한다.

과거 조사 스냅샷은 그 시점 값을 그대로 보존해야 한다. 이후 쪽문 조사에서
review.json에 적은 식당만, 적힌 방식대로만 바뀌었는지 검사한다.
과거 조사 재적용 스크립트와 테스트가 같은 규칙을 쓴다.
"""
import json

from meal.availability import USER_EXCLUDED_KAKAO_IDS, USER_EXCLUDED_NAVER_IDS
from meal.places import DATA_DIR

GATE_SURVEY = DATA_DIR / "survey" / "kakao_gates_2026-12-14"
_REVIEW = json.loads((GATE_SURVEY / "review.json").read_text(encoding="utf-8"))
MOVED = {r["placeId"] for r in _REVIEW["movedToEngSideGate"]}
REUSED = {r["existingPlaceId"]: r["kakaoPlaceId"] for r in _REVIEW["reusedExisting"]}
USER_EXCLUDED = {r["placeId"] for r in _REVIEW["userExcluded"]}
CHANGED = MOVED | set(REUSED) | USER_EXCLUDED


def assert_availability_preserved(current: dict, old: dict) -> None:
    pid, now, before = old["id"], current.get("availability"), old.get("availability")
    if pid in MOVED:
        # 같은 네이버 지점 확인값을 유지하고 식당가만 공대쪽문으로 옮긴다.
        assert before["district"] == "후문" and now["district"] == "공대쪽문"
        same = {k: v for k, v in now.items() if k not in {"district", "reason"}}
        assert same == {k: v for k, v in before.items() if k not in {"district", "reason"}}
    elif pid in REUSED:
        # 네이버 명단에서 빠졌던 공공 후보만 같은 주소의 카카오 지점으로 되살린다.
        assert before["status"] != "listed" and before.get("naverPlaceId") is None
        status = "excluded" if REUSED[pid] in USER_EXCLUDED_KAKAO_IDS else "listed"
        assert now["provider"] == "kakao" and now["kakaoPlaceId"] == REUSED[pid] and now["status"] == status
        if status == "excluded":  # 다시 켠 뒤 사용자가 가격 미확인으로 제외한 곳.
            assert now["reason"] == USER_EXCLUDED_KAKAO_IDS[REUSED[pid]]
    elif pid in USER_EXCLUDED:
        assert now["status"] == "excluded" and now["naverPlaceId"] == before["naverPlaceId"]
        assert now["reason"] == USER_EXCLUDED_NAVER_IDS[before["naverPlaceId"]]
    else:
        assert now == before


def keeps_readiness(pid: str) -> bool:
    """사용자 지정 제외는 과거에 추천 가능했더라도 더는 추천하지 않는다."""
    return pid not in USER_EXCLUDED
