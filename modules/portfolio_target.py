# ============================================================
# modules/portfolio_target.py
# 레이어 1(생애주기) + 레이어 2(장세) + 레이어 3(환율) 통합
# ============================================================

from datetime import datetime
import copy
from config import (
    BASE_TARGETS, REGIME_OVERLAY, LIFECYCLE_STAGES,
    FX_BRACKETS, FX_APPLICABLE_ASSETS,
)
from modules.market_regime import get_market_regime


# ── 레이어 1: 생애주기 ────────────────────────────────────────
def get_lifecycle(retirement_year: int) -> dict:
    years_left = max(retirement_year - datetime.now().year, 0)
    for stage_name, stage in LIFECYCLE_STAGES.items():
        if years_left >= stage["min_years"]:
            return {"stage": stage_name, "years_left": years_left,
                    "overlay": stage["overlay"]}
    return {"stage": "방어기", "years_left": years_left,
            "overlay": LIFECYCLE_STAGES["방어기"]["overlay"]}


def _apply_overlay(targets: dict, overlay: dict) -> dict:
    result = copy.deepcopy(targets)
    for asset, delta in overlay.items():
        if asset in result:
            result[asset] = max(0.0, result[asset] + delta)
    total = sum(result.values())
    if total > 0:
        result = {k: round(v / total, 4) for k, v in result.items()}
    return result


# ── 레이어 3: 환율 ────────────────────────────────────────────
def get_fx_info(usdkrw: float) -> dict:
    for bracket in FX_BRACKETS:
        if usdkrw >= bracket["min"]:
            return {**bracket, "rate": usdkrw}
    return {**FX_BRACKETS[-1], "rate": usdkrw}


def split_by_fx(targets: dict, fx_info: dict) -> dict:
    """자산군 비중을 환헤지/환노출로 분리"""
    result = {}
    for asset, weight in targets.items():
        if asset in FX_APPLICABLE_ASSETS:
            result[f"{asset}(H)"] = round(weight * fx_info["헤지"], 4)
            result[asset]         = round(weight * fx_info["노출"], 4)
        else:
            result[asset] = weight
    return result


# ── 통합: 최종 목표 비중 ─────────────────────────────────────
def get_final_targets(
    retirement_year: int,
    usdkrw: float,
    regime_override: str = None,
) -> dict:
    """
    3개 레이어를 종합한 최종 목표 비중 반환

    Args:
        retirement_year:  은퇴 예정 연도
        usdkrw:          현재 환율
        regime_override: 수동 장세 설정 (None이면 자동 판단)

    Returns:
        lifecycle, regime, fx, targets(자산군), targets_fx(헤지/노출 분리)
    """
    # 레이어 1: 생애주기
    lifecycle = get_lifecycle(retirement_year)

    # 레이어 2: 장세
    if regime_override:
        regime = {"regime": regime_override, "confidence": 1.0,
                  "signals": {}, "error": False}
    else:
        regime = get_market_regime()

    # 레이어 3: 환율
    fx_info = get_fx_info(usdkrw)

    # 비중 계산
    targets    = {}
    targets_fx = {}

    for cat, base in BASE_TARGETS.items():
        t = copy.deepcopy(base)

        # 생애주기 오버레이 (ISA 제외)
        if cat != "ISA":
            t = _apply_overlay(t, lifecycle["overlay"])

        # 장세 오버레이 (ISA 제외)
        if cat != "ISA":
            overlay = REGIME_OVERLAY.get(regime["regime"], REGIME_OVERLAY["보합장"])
            t = _apply_overlay(t, overlay)

        targets[cat]    = t
        targets_fx[cat] = split_by_fx(t, fx_info)

    return {
        "lifecycle":  lifecycle,
        "regime":     regime,
        "fx":         fx_info,
        "targets":    targets,
        "targets_fx": targets_fx,
    }
