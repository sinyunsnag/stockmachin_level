"""바닥권 종목의 '크게 움직일 가능성' 점수와 시장 국면별 과거 확률.

근거: research/winners.py, research/reversal.py (2005~2025, 바닥권 필터 통과 50,086건, 가격 상한 없음).
  * 요인은 2005~2015 자료로만 골랐고 2016~2025 에서 처음 검증했다.
    상위 10% 의 '1년 안 +50% 도달' 확률이 10개 연도 모두 더 높았다. 대신 '-50% 경험' 확률도 10개 연도 모두 더 높았다
    → '오를 종목'이 아니라 '크게 출렁일 종목' 점수다.
  * 시장 국면이 더 중요했다: 하락 추세이거나 막 상승으로 돌아선 때 산 바닥권 종목은 1년 중앙값이 SPY 를 6~11%p 앞섰고,
    상승 추세가 이어지는 중에 산 종목은 SPY 보다 9%p 뒤졌다.
  * 매도: '+50% 도달 시 매도, 아니면 1년 뒤' 가 보통의 결과(중앙값)가 가장 좋았다. 손절은 평균 수익을 낮췄다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# 요인: +1 = 클수록 점수↑
FACTORS = {"s_disc": 1, "drawdown": 1, "above_low": 1, "ret20": -1, "ret60": -1, "rs60": -1, "mom_12_1": -1,
           "vol": 1, "rsi": -1, "dollar_vol": -1, "total": 1, "whale": -1}
TARGET = 0.50
MAX_HOLD_DAYS = 365

# 시장 국면 × 점수 구간별 과거 1년 성과 (n, +50% 도달, -50% 경험, 1년 중앙값, 같은 기간 SPY 중앙값)
RATES = {
    "하락 추세": {"하위 50%": (8060, .41, .16, .235, .225), "50~80%": (4836, .54, .20, .297, .225),
                "80~90%": (1611, .64, .23, .394, .225), "상위 10%": (1645, .67, .28, .462, .225)},
    "상승 전환 직후": {"하위 50%": (3811, .50, .07, .308, .237), "50~80%": (2288, .59, .11, .324, .237),
                  "80~90%": (761, .63, .13, .367, .237), "상위 10%": (781, .69, .17, .457, .237)},
    "상승 지속": {"하위 50%": (13047, .34, .17, .063, .165), "50~80%": (7814, .43, .21, .062, .165),
               "80~90%": (2606, .48, .26, .074, .165), "상위 10%": (2826, .56, .28, .088, .164)},
}
ADVICE = {
    "하락 추세": "바닥권 종목에 들어갈 만한 때. 과거 1년 중앙값이 SPY 보다 약 5%p 높았음",
    "상승 전환 직후": "바닥권 종목에 가장 유리했던 때. 1년 중앙값이 SPY 보다 약 9%p 높고 반토막 확률은 가장 낮았음",
    "상승 지속": "바닥권 종목에 불리한 때. 1년 중앙값이 SPY 보다 약 10%p 낮았음 → 비중을 줄이고 지수 위주",
}


def features(f: pd.DataFrame, i: int, m: dict, parts: dict, total: float, whale: float, spy: pd.Series) -> dict:
    """score_at 결과와 지표 시계열로 요인 값을 만든다 (i 시점까지의 정보만)."""
    c = f["close"].to_numpy()
    b = spy.reindex(f.index).ffill().to_numpy()
    ret60 = m["ret60"]
    return dict(s_disc=parts["disc"], drawdown=m["drawdown"], above_low=m["above_low"],
                ret20=c[i] / c[i - 20] - 1, ret60=ret60, rs60=ret60 - (b[i] / b[i - 60] - 1),
                mom_12_1=c[i - 21] / c[i - 252] - 1 if i >= 252 else np.nan, vol=m["atr14"] / m["price"],
                rsi=m["rsi"], dollar_vol=m["dollar_vol50"], total=total, whale=whale)


def move_percentile(rows: list[dict]) -> np.ndarray:
    """같은 날 바닥권 필터를 통과한 종목들 안에서 요인 순위의 평균을 다시 순위(0~1)로 바꾼다."""
    if not rows:
        return np.array([])
    df = pd.DataFrame(rows)
    ranks = [df[c].rank(pct=True) if s > 0 else 1 - df[c].rank(pct=True) for c, s in FACTORS.items()]
    return pd.concat(ranks, axis=1).mean(axis=1).rank(pct=True).to_numpy()


def band(q: float) -> str:
    return "상위 10%" if q > 0.9 else "80~90%" if q > 0.8 else "50~80%" if q > 0.5 else "하위 50%"


def news_jump(df: pd.DataFrame, spy: pd.Series, days: int = 20) -> dict | None:
    """최근 days 거래일 안에 SPY 대비 +8% 이상 · 거래량 50일 평균 3배 이상인 날 (가장 큰 날)."""
    r = df["Close"].pct_change() - spy.reindex(df.index).pct_change().fillna(0)
    vx = df["Volume"] / df["Volume"].rolling(50, min_periods=30).mean().shift(1)
    hit = ((r >= 0.08) & (vx >= 3)).iloc[-days:]
    if not hit.any():
        return None
    d = r.iloc[-days:][hit].idxmax()
    return dict(date=str(d.date()), ret=float(r[d]), volx=float(vx[d]))


def analyst_flow(ticker: str, days: int = 90) -> dict | None:
    """최근 days 일 증권사 등급·목표가 변경 집계 (Yahoo).

    검증(research/analyst.py, 바닥권 종목): 목표가 상향이 하향보다 많은 종목의 1년 중앙값이
    학습(2012~2017) +19.3% vs +12.6%, 검증(2018~2025) +24.5% vs +16.4%. 같은 날 비교 평균 +5.1%p 이지만
    8년 중 4년만 앞서 연도별로 엇갈림 → 참고 표시. 의견 변경 0건(관심 없음) 종목이 가장 나빴다(+8.7%, 반토막 23%).
    """
    import yfinance as yf
    try:
        u = yf.Ticker(ticker).upgrades_downgrades
    except Exception:  # noqa: BLE001
        return None
    if u is None or u.empty:
        return dict(pt_up=0, pt_down=0, up=0, down=0, n=0)
    idx = pd.to_datetime(u.index)
    idx = idx.tz_localize(None) if idx.tz is not None else idx
    w = u[idx >= pd.Timestamp.now() - pd.Timedelta(days=days)]
    return dict(pt_up=int((w.priceTargetAction == "Raises").sum()), pt_down=int((w.priceTargetAction == "Lowers").sum()),
                up=int((w.Action == "up").sum()), down=int((w.Action == "down").sum()), n=len(w))


def analyst_label(a: dict | None) -> str:
    if not a:
        return "-"
    if a["n"] == 0:
        return "관심 없음"
    return f"↑{a['pt_up']} ↓{a['pt_down']}"
