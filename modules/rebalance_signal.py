# ============================================================
# modules/rebalance_signal.py - 리밸런싱 신호 계산
# - 최소 주문금액/현금 버퍼/수수료 반영
# - 목표 대비 괴리율과 우선순위 제공
# ============================================================

import math
import pandas as pd
from config import CODE_MAP, IRP_SAFE_ASSETS, IRP_SAFE_RATIO


def _to_float(v, default=0.0):
    try:
        if pd.isna(v):
            return default
        return float(v)
    except Exception:
        return default


def _order_qty(diff_amt: float, price: float, min_trade_amt: float) -> int:
    """차액과 현재가를 주문 수량으로 변환. 최소 주문금액 미만은 0 처리."""
    if price <= 0:
        return 0
    if abs(diff_amt) < min_trade_amt:
        return 0
    if diff_amt > 0:
        return int(math.floor(diff_amt / price))
    return -int(math.floor(abs(diff_amt) / price))


def _get_meta_asset(asset_label: str):
    is_hedged = "(H)" in str(asset_label)
    base_asset = str(asset_label).replace("(H)", "").strip()
    meta = CODE_MAP.get(base_asset, {})
    side = "헤지" if is_hedged else ("기본" if "기본" in meta else "노출")
    code = meta.get(side, "")
    name = meta.get("label", base_asset) + ("(H)" if is_hedged else "")
    return base_asset, is_hedged, code, name


def calc_rebalance(
    asset_df: pd.DataFrame,
    category: str,
    targets_fx: dict,
    min_trade_amt: float = 50_000,
    cash_buffer_ratio: float = 0.005,
    fee_rate: float = 0.00015,
) -> tuple:
    """
    카테고리별 리밸런싱 계획 계산.

    반영 사항
    - 최소 주문금액 미만은 실행 제외
    - 현금 버퍼와 예상 수수료를 별도 컬럼으로 표시
    - 목표 대비 괴리율/우선순위 제공
    - IRP 안전자산 30% 점검

    Returns:
        plan_rows:  종목별 매수/매도 수량 및 실행 메타
        rule_rows:  IRP 안전자산 규정 점검
        warnings:   경고 메시지
    """
    if asset_df.empty:
        return [], [], []

    cat_df = asset_df[asset_df["계좌카테고리"] == category].copy()
    cat_total = _to_float(cat_df["평가금액"].sum()) if not cat_df.empty else 0.0

    if cat_total <= 0 or not targets_fx:
        return [], [], []

    warnings = []
    plan_rows = []
    rule_rows = []

    cash_amt = _to_float(cat_df[cat_df["자산군"].eq("현금")]["평가금액"].sum())
    cash_buffer_amt = round(cat_total * cash_buffer_ratio)

    # IRP 안전자산 30% 점검
    for acc in cat_df["계좌명"].dropna().unique():
        if "IRP" not in str(acc).upper():
            continue
        acc_df = cat_df[cat_df["계좌명"] == acc]
        acc_total = _to_float(acc_df["평가금액"].sum())
        if acc_total <= 0:
            continue
        safe_amt = _to_float(acc_df[acc_df["자산군"].isin(IRP_SAFE_ASSETS)]["평가금액"].sum())
        safe_ratio = safe_amt / acc_total
        lack_amt = max(IRP_SAFE_RATIO - safe_ratio, 0) * acc_total
        rule_rows.append({
            "계좌명": acc,
            "현재 안전자산 비중": round(safe_ratio * 100, 1),
            "목표 안전자산 비중": IRP_SAFE_RATIO * 100,
            "부족 안전자산": round(max(IRP_SAFE_RATIO - safe_ratio, 0) * 100, 1),
            "부족 안전자산 금액": round(lack_amt),
        })
        if safe_ratio < IRP_SAFE_RATIO - 0.01:
            warnings.append(
                f"⚠️ {acc}: 안전자산 {safe_ratio*100:.1f}% "
                f"(30% 미달, 부족 {lack_amt:,.0f}원)"
            )

    # 종목별 목표/현재/주문 계산
    for asset_label, target_ratio in targets_fx.items():
        target_ratio = _to_float(target_ratio)
        if target_ratio <= 0:
            continue

        target_amt = cat_total * target_ratio
        base_asset, is_hedged, default_code, default_name = _get_meta_asset(asset_label)

        mask = cat_df["자산군"] == base_asset
        if is_hedged:
            mask &= cat_df["약식종목명"].astype(str).str.contains(r"\(H\)", na=False)
        else:
            mask &= ~cat_df["약식종목명"].astype(str).str.contains(r"\(H\)", na=False)

        matched = cat_df[mask]
        cur_amt = _to_float(matched["평가금액"].sum()) if not matched.empty else 0.0

        if not matched.empty:
            rep = matched.sort_values("평가금액", ascending=False).iloc[0]
            price = _to_float(rep.get("현재가", 0))
            name = str(rep.get("약식종목명", default_name))
            code = str(rep.get("종목코드", default_code))
        else:
            price = 0.0
            name = default_name
            code = default_code

        diff = target_amt - cur_amt
        qty = _order_qty(diff, price, min_trade_amt)
        order_amt = abs(qty) * price
        fee_est = order_amt * fee_rate
        current_ratio = cur_amt / cat_total if cat_total > 0 else 0.0
        drift_pct = current_ratio - target_ratio

        if qty > 0:
            action = "매수"
        elif qty < 0:
            action = "매도"
        else:
            action = "보류"

        reason = ""
        if price <= 0:
            reason = "현재가 없음"
        elif abs(diff) < min_trade_amt:
            reason = "최소 주문금액 미만"
        elif qty == 0:
            reason = "1주 미만"

        plan_rows.append({
            "계좌카테고리": category,
            "자산군": asset_label,
            "약식종목명": name,
            "종목코드": code,
            "현재금액": round(cur_amt),
            "목표금액": round(target_amt),
            "차액": round(diff),
            "현재비중": round(current_ratio * 100, 2),
            "목표비중": round(target_ratio * 100, 2),
            "괴리율": round(drift_pct * 100, 2),
            "현재가": round(price),
            "조정수량": int(qty),
            "구분": action,
            "예상주문금액": round(order_amt),
            "예상수수료": round(fee_est),
            "우선순위": round(abs(diff)),
            "실행여부": "실행" if qty != 0 else "보류",
            "보류사유": reason,
        })

    buy_need = sum(r["예상주문금액"] + r["예상수수료"] for r in plan_rows if r["조정수량"] > 0)
    sell_cash = sum(r["예상주문금액"] - r["예상수수료"] for r in plan_rows if r["조정수량"] < 0)
    available_cash = cash_amt + sell_cash - cash_buffer_amt
    if buy_need > max(available_cash, 0):
        warnings.append(
            f"⚠️ {category}: 예상 매수액 {buy_need:,.0f}원이 가용 현금 "
            f"{max(available_cash, 0):,.0f}원을 초과합니다. 매도 체결 후 매수하거나 최소 주문금액을 높이세요."
        )

    plan_rows = sorted(plan_rows, key=lambda r: r["우선순위"], reverse=True)
    return plan_rows, rule_rows, warnings
