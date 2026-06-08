# ============================================================
# modules/market_regime.py - 장세 판단 모듈
#
# ★ 이 파일만 수정해서 새 지표 추가/변경 가능
# ★ get_market_regime() 반환 형식은 고정 유지
#
# 추후 추가 예정 지표:
#   - CNN Fear & Greed Index
#   - Breadth (상승종목 비율)
#   - Yield Curve (장단기 금리차)
#   - AAII Sentiment Survey
# ============================================================

import streamlit as st
import pandas as pd
from datetime import datetime

try:
    import yfinance as yf
except Exception:
    yf = None

# ── 지표 설정 ─────────────────────────────────────────────────
SP500_SYMBOL    = "^GSPC"
VIX_SYMBOL      = "^VIX"
MA_PERIOD       = 200
MOMENTUM_DAYS   = 63    # 약 3개월
MOMENTUM_UP     = 5.0
MOMENTUM_DOWN   = -5.0
VIX_CAUTION     = 20
VIX_FEAR        = 30


@st.cache_data(ttl=3600, show_spinner=False)
def _fetch(symbol: str, period: str = "14mo") -> pd.DataFrame:
    if yf is None:
        return pd.DataFrame()
    try:
        df = yf.download(symbol, period=period, interval="1d",
                         auto_adjust=False, progress=False)
        if df is not None and not df.empty:
            df.index = pd.to_datetime(df.index)
        return df if df is not None else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


def _get_close(symbol: str, period: str = "14mo") -> pd.Series:
    """yfinance 버전 무관하게 Close 시리즈 반환"""
    df = _fetch(symbol, period)
    if df.empty:
        return pd.Series(dtype=float)
    # 컬럼이 멀티인덱스인 경우 평탄화
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if "Close" not in df.columns:
        return pd.Series(dtype=float)
    return df["Close"].dropna().astype(float)


def _trend_signal() -> dict:
    """S&P500 현재가 vs 200일 이동평균"""
    close = _get_close(SP500_SYMBOL)
    if close.empty or len(close) < MA_PERIOD:
        return {"value": None, "ma200": None, "signal": "중립", "error": True}
    cur = float(close.iloc[-1])
    ma  = float(close.rolling(MA_PERIOD).mean().iloc[-1])
    return {
        "value":   round(cur, 2),
        "ma200":   round(ma, 2),
        "gap_pct": round((cur - ma) / ma * 100, 2),
        "signal":  "상승" if cur > ma else "하락",
        "error":   False,
    }


def _momentum_signal() -> dict:
    """S&P500 3개월 수익률"""
    close = _get_close(SP500_SYMBOL)
    if close.empty or len(close) < MOMENTUM_DAYS + 1:
        return {"value": None, "signal": "중립", "error": True}
    ret = (float(close.iloc[-1]) - float(close.iloc[-MOMENTUM_DAYS])) \
          / float(close.iloc[-MOMENTUM_DAYS]) * 100
    signal = "상승" if ret >= MOMENTUM_UP else "하락" if ret <= MOMENTUM_DOWN else "보합"
    return {"value": round(ret, 2), "signal": signal, "error": False}


def _vix_signal() -> dict:
    """VIX 공포지수"""
    close = _get_close(VIX_SYMBOL, period="1mo")
    if close.empty:
        return {"value": None, "signal": "중립", "error": True}
    vix    = float(close.iloc[-1])
    signal = "공포" if vix >= VIX_FEAR else "주의" if vix >= VIX_CAUTION else "안정"
    return {"value": round(vix, 2), "signal": signal, "error": False}


def _aggregate(signals: dict) -> tuple:
    """
    ★ 장세 판단 로직 - 이 함수만 수정해서 가중치/기준 변경 가능
    현재: 단순 다수결 (3개 중 2개 이상)
    """
    bull, bear = 0, 0

    if signals["trend"]["signal"] == "상승":    bull += 1
    elif signals["trend"]["signal"] == "하락":  bear += 1

    if signals["momentum"]["signal"] == "상승": bull += 1
    elif signals["momentum"]["signal"] == "하락": bear += 1

    if signals["vix"]["signal"] == "안정":      bull += 1
    elif signals["vix"]["signal"] == "공포":    bear += 1

    if bull >= 2:   return "상승장", round(bull / 3, 2)
    if bear >= 2:   return "하락장", round(bear / 3, 2)
    return "보합장", 0.5


def get_market_regime() -> dict:
    """
    ============================================================
    외부에서 호출하는 메인 함수
    반환 형식 고정 - 내부 로직만 수정할 것
    ============================================================
    Returns:
        regime:     "상승장" | "보합장" | "하락장"
        confidence: 0.0 ~ 1.0
        signals:    각 지표별 상세 결과
        updated_at: datetime
        error:      bool
    """
    signals = {
        "trend":    _trend_signal(),
        "momentum": _momentum_signal(),
        "vix":      _vix_signal(),
    }
    has_error = any(s.get("error", False) for s in signals.values())
    regime, confidence = ("보합장", 0.5) if has_error else _aggregate(signals)

    return {
        "regime":     regime,
        "confidence": confidence,
        "signals":    signals,
        "updated_at": datetime.now(),
        "error":      has_error,
    }
