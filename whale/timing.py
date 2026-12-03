"""시장 타이밍 신호: 지수 ETF 를 들고 있다가 하락 추세가 확인되면 현금성 자산으로 빠진다.

검증 (1927~2026 월간, Ken French 시장 수익 + SPY, 교체당 0.1% 비용; research 없이 이 모듈의 backtest() 로 재현)
  규칙 A  10개월선      : 월말 지수가 10개월 평균 아래면 현금
  규칙 B  12개월 모멘텀 : 최근 12개월 수익이 단기금리보다 낮으면 현금
  규칙 C  둘 다 하락    : A 와 B 가 모두 '하락'일 때만 현금  ← 기본 규칙 (교체가 가장 적고 수익 손실이 가장 작음)
세 규칙 모두 1927-1975 / 1976-2004 / 2005-2026 세 구간에서 최대 낙폭을 절반 안팎으로 줄였다.
대신 수익은 '그냥 보유'와 비슷하거나 연 0.5~2%p 낮다. 하락을 미리 맞히는 게 아니라, 하락이 시작된 뒤
추세가 꺾인 것을 확인하고 빠지는 방식이라 '깊은 하락'을 피하는 효과다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yfinance as yf

from .longdata import french

SMA_MONTHS = 10
MOM_MONTHS = 12
SWITCH_COST = 0.001
PERIODS = [("1927-1975", "1927", "1975"), ("1976-2004", "1976", "2004"), ("2005-현재", "2005", "2100")]
CRASHES = [("대공황", "1929-09", "1932-06"), ("1973 오일쇼크", "1973-01", "1974-09"), ("닷컴 버블", "2000-09", "2002-09"),
           ("금융위기", "2007-10", "2009-02"), ("코로나", "2020-02", "2020-03"), ("2022 금리 인상", "2022-01", "2022-09")]


def _spy_daily() -> pd.DataFrame:
    import time
    for attempt in range(4):                     # Yahoo 가 간헐적으로 빈 결과를 준다
        d = yf.download("SPY", period="2y", auto_adjust=True, progress=False)
        if d is not None and len(d) > 300:
            d.columns = d.columns.get_level_values(0) if isinstance(d.columns, pd.MultiIndex) else d.columns
            d.index = pd.DatetimeIndex(d.index).tz_localize(None)
            return d
        time.sleep(3 * (attempt + 1))
    raise RuntimeError("SPY 시세를 받지 못했습니다 (Yahoo 일시 제한). 잠시 후 다시 실행하세요.")


def monthly() -> tuple[pd.Series, pd.Series]:
    """(시장 월간 총수익, 단기금리 월간) 1926~ . Ken French 이후 최근 달은 SPY 로 잇는다."""
    ff = french("F-F_Research_Data_Factors")
    mkt, rf = ff["Mkt-RF"] + ff["RF"], ff["RF"]
    spy = _spy_daily()["Close"].dropna().resample("ME").last()
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    spy = spy[spy.index < now.replace(day=1).normalize()].pct_change(fill_method=None)   # 끝난 달만
    mkt = pd.concat([mkt, spy[spy.index > mkt.index[-1]]])
    expected = (now.replace(day=1).normalize() - pd.Timedelta(days=1)).normalize()
    if mkt.index[-1] < expected - pd.Timedelta(days=3):
        raise RuntimeError(f"시장 월간 데이터가 {mkt.index[-1]:%Y-%m} 에서 끊겼습니다 (기대: {expected:%Y-%m}).")
    return mkt, rf.reindex(mkt.index).ffill()


def rules(mkt: pd.Series, rf: pd.Series) -> dict[str, pd.Series]:
    """True = 주식 보유. 각 월말 기준 신호 (다음 달에 적용)."""
    eq = (1 + mkt).cumprod()
    a = eq > eq.rolling(SMA_MONTHS).mean()
    b = (eq / eq.shift(MOM_MONTHS) - 1) > rf.rolling(MOM_MONTHS).sum()
    return {"그냥 보유": pd.Series(True, index=mkt.index), "10개월선": a, "12개월 모멘텀": b, "둘 다 하락 시 현금 (기본)": a | b}


def _stats(r: pd.Series) -> dict:
    e = (1 + r).cumprod()
    return dict(cagr=e.iat[-1] ** (12 / len(r)) - 1, mdd=(e / e.cummax() - 1).min(), vol=r.std() * np.sqrt(12))


def backtest() -> dict:
    mkt, rf = monthly()
    out = {"rules": [], "crashes": []}
    applied = {}
    for name, sig in rules(mkt, rf).items():
        inv = sig.shift(1, fill_value=True)
        switch = (inv != inv.shift(1, fill_value=True)).astype(float)
        r = mkt.where(inv, rf) - switch * SWITCH_COST
        applied[name] = r
        x = inv.loc["1927":]
        out["rules"].append(dict(name=name, periods=[_stats(r.loc[a:b]) for _, a, b in PERIODS],
                                 switches=switch.loc["1927":].sum() / (len(x) / 12), invested=x.mean()))
    base = applied["둘 다 하락 시 현금 (기본)"]
    for name, a, b in CRASHES:
        out["crashes"].append(dict(name=name, market=(1 + mkt.loc[a:b]).prod() - 1, rule=(1 + base.loc[a:b]).prod() - 1))
    out["through"] = mkt.index[-1]
    return out


def signal() -> dict:
    """현재 신호. 공식 판단은 직전 월말 기준이고, 오늘 종가로 다음 월말 판단을 미리 본다."""
    mkt, rf = monthly()
    eq = (1 + mkt).cumprod()
    sig = rules(mkt, rf)
    a, b = bool(sig["10개월선"].iat[-1]), bool(sig["12개월 모멘텀"].iat[-1])
    sma = eq.rolling(SMA_MONTHS).mean().iat[-1]
    mom = eq.iat[-1] / eq.iat[-1 - MOM_MONTHS] - 1
    rf12 = rf.rolling(MOM_MONTHS).sum().iat[-1]

    # 오늘 기준 미리보기: SPY 일봉으로 월말 종가 10개를 만들고 마지막 자리에 오늘 종가를 넣는다
    d = _spy_daily()["Close"].dropna()
    me = d.resample("ME").last()
    me.iloc[-1] = d.iat[-1]
    sma_now = me.iloc[-SMA_MONTHS:].mean()
    mom_now = d.iat[-1] / me.iat[-1 - MOM_MONTHS] - 1 if len(me) > MOM_MONTHS else np.nan
    a_now, b_now = d.iat[-1] > sma_now, mom_now > rf12
    high = d.cummax().iat[-1]

    invested = a or b
    inv = sig["둘 다 하락 시 현금 (기본)"]
    turned = bool((inv.iloc[-3:] & ~inv.shift(1, fill_value=True).iloc[-3:]).any())
    bottom_state = "하락 추세" if not invested else ("상승 전환 직후" if turned else "상승 지속")
    if a and b:
        stance, action = "상승 추세", "지수 ETF 보유 유지"
    elif invested:
        stance, action = "경계", "보유 유지. 두 신호 중 하나가 꺾였으니 다음 월말 확인"
    else:
        stance, action = "하락 추세", "현금성 자산(단기 국채 ETF 등)으로 전환, 매월 말 재확인"
    return dict(
        as_of=eq.index[-1].date(), invested=invested, stance=stance, action=action, bottom_state=bottom_state,
        sma_ok=a, mom_ok=b, sma_gap=eq.iat[-1] / sma - 1, mom=mom, rf12=rf12,
        today=d.index[-1].date(), price=float(d.iat[-1]), sma_now=float(sma_now), gap_now=float(d.iat[-1] / sma_now - 1),
        mom_now=float(mom_now), preview_invested=bool(a_now or b_now), drawdown=float(1 - d.iat[-1] / high),
    )
