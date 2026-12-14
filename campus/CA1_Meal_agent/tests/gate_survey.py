"""테스트용 재노출: 규칙 본체는 meal.gate_changes에 있다."""
from meal.gate_changes import (  # noqa: F401
    CHANGED, GATE_SURVEY, MOVED, REUSED, USER_EXCLUDED, assert_availability_preserved, keeps_readiness,
)
