"""시장·섹터 전망: 현재 지표를 과거 수십~100년 역사와 비교한다.

검증 결과 (research/market_study.py, sector_study.py, etf_check.py):
  * 시장 전체 — '호황일수록 이후 1년 수익 ↓, 하락확률 ↑'가 70~100년, 전·후반 모두 일관.
      실업률 낮음, 산업생산 급증, 소비자심리 높음, 밸류에이션 높음, 과거 3년 급등, 물가 높음.
      VIX·신용스프레드·장단기 금리차는 기간마다 방향이 뒤집혀 제외.
  * 섹터 — 100년 49개 업종에선 모멘텀(강한 업종이 계속 강함)이 뚜렷했지만
      섹터 ETF 시대(1999~)의 11개 대분류 섹터에선 거의 사라짐 → 섹터 방향 예측은 리포트에서 제외.
      (경기 국면별 업종 경향은 ±2%p 수준의 약한 효과라 제외. 연구 스크립트: research/sector_study.py)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yfinance as yf

from .longdata import fred, french, shiller

H = 12
# 시장 전망에 쓰는 지표: (설명, 높을 때 의미)
ROBUST = {
    "실업률": "낮을수록 호황 정점 → 이후 수익 ↓",
    "소비자심리": "높을수록 낙관 과열 → 이후 수익 ↓",
    "산업생산 12개월 증가율": "높을수록 경기 과열 → 이후 수익 ↓",
    "물가상승률": "높을수록 이후 수익 ↓",
    "과거36개월수익률": "많이 올랐을수록 이후 수익 ↓",
    "실질가격/10년평균": "비쌀수록(밸류에이션↑) 이후 수익 ↓",
}


# ─────────────────────────── 데이터 ───────────────────────────
def _monthly_close(ticker: str) -> pd.Series:
    s = yf.download(ticker, period="max", interval="1mo", auto_adjust=True, progress=False)["Close"]
    s = s.squeeze("columns") if isinstance(s, pd.DataFrame) else s
    s.index = pd.DatetimeIndex(s.index).tz_localize(None) + pd.offsets.MonthEnd(0)
    current_month = pd.Timestamp.now(tz="America/New_York").tz_localize(None).replace(day=1).normalize()
    return s.loc[s.index < current_month].dropna().asfreq("ME")


def real_price() -> pd.Series:
    """S&P500 실질가격: Shiller(1871~2023) + 이후 ^GSPC / CPI."""
    sh = shiller().asfreq("ME")
    old = (sh["price"] / sh["cpi"].shift(1)).dropna()
    cpi = fred("CPIAUCSL").shift(1, freq=pd.offsets.MonthEnd())
    spx = _monthly_close("^GSPC")
    adjusted = (spx / cpi.reindex(cpi.index.union(spx.index)).ffill().reindex(spx.index)).dropna()
    overlap = old.index.intersection(adjusted.index)
    if overlap.empty:
        return old.asfreq("ME")
    anchor = overlap[-1]
    new = adjusted[adjusted.index > old.index[-1]] * (old.loc[anchor] / adjusted.loc[anchor])
    return pd.concat([old, new]).asfreq("ME")


def _market_returns(monthly: pd.Series) -> pd.DataFrame:
    gross = 1 + monthly.asfreq("ME")
    prior_year = gross.rolling(H).apply(np.prod, raw=True) - 1
    prior_3y = gross.rolling(36).apply(np.prod, raw=True) - 1
    return pd.DataFrame({"fwd12": prior_year.shift(-H), "과거12개월수익률": prior_year,
                         "과거36개월수익률": prior_3y})


def market_return_history() -> pd.DataFrame:
    """완결된 월간 수익률로 달력 기준 시장 총수익률을 계산한다."""
    ff = french("F-F_Research_Data_Factors")
    mret = ff["Mkt-RF"] + ff["RF"]
    spy = _monthly_close("SPY").pct_change(fill_method=None)  # F-F 이후 최근 몇 달은 SPY 로 이어붙임
    mret = pd.concat([mret, spy[spy.index > mret.index[-1]]])
    return _market_returns(mret)


def build() -> pd.DataFrame:
    """월간 역사 데이터 (지표 + 이후 12개월 시장 총수익률)."""
    d = market_return_history()
    rp = real_price().reindex(d.index)
    d["실질가격/10년평균"] = rp / rp.rolling(120).mean()
    d["CAPE"] = shiller()["cape"].reindex(d.index)

    lag = lambda s: s.reindex(d.index.union(s.index)).ffill().reindex(d.index).shift(1)
    d["소비자심리"] = lag(fred("UMCSENT"))
    un = fred("UNRATE")
    d["실업률"] = lag(un)
    ip = fred("INDPRO")
    d["산업생산 12개월 증가율"] = lag(ip / ip.shift(12) - 1)
    cpi = fred("CPIAUCSL")
    d["물가상승률"] = lag(cpi / cpi.shift(12) - 1)
    return d


def current_readings() -> dict[str, tuple[float, str]]:
    """가장 최근 값 (값, 기준월)."""
    out = {}
    for name, sid, fn in [("실업률", "UNRATE", lambda s: s),
                          ("소비자심리", "UMCSENT", lambda s: s),
                          ("산업생산 12개월 증가율", "INDPRO", lambda s: s / s.shift(12) - 1),
                          ("물가상승률", "CPIAUCSL", lambda s: s / s.shift(12) - 1)]:
        s = fn(fred(sid)).dropna()
        out[name] = (float(s.iloc[-1]), f"{s.index[-1]:%Y-%m}")
    spy = _monthly_close("SPY").pct_change(36, fill_method=None).dropna()
    out["과거36개월수익률"] = (float(spy.iloc[-1]), f"{spy.index[-1]:%Y-%m}")
    rp = real_price()
    valuation = (rp / rp.rolling(120).mean()).dropna()
    out["실질가격/10년평균"] = (float(valuation.iloc[-1]), f"{valuation.index[-1]:%Y-%m}")
    return out


# ─────────────────────────── 시장 전망 ───────────────────────────
def market_baseline(returns: pd.Series) -> dict:
    """12개월 시장 총수익률의 무조건 기준 분포."""
    returns = returns.dropna()
    p10, median, p90 = returns.quantile([0.1, 0.5, 0.9])
    return dict(mean=float(returns.mean()), p10=float(p10), median=float(median), p90=float(p90),
                down_rate=float((returns < 0).mean()), count=len(returns))


def market_outlook() -> dict:
    d = build()
    cur = current_readings()
    base = market_baseline(d["fwd12"])
    rows = []
    for name, meaning in ROBUST.items():
        hist = d[[name, "fwd12"]].dropna()
        val, asof = cur[name]
        edges = hist[name].quantile([0.2, 0.4, 0.6, 0.8]).to_numpy()
        q = int(np.searchsorted(edges, val))                     # 0~4
        lo, hi = ([-np.inf, *edges, np.inf])[q], ([-np.inf, *edges, np.inf])[q + 1]
        b = hist[(hist[name] > lo) & (hist[name] <= hi)]["fwd12"]
        rows.append(dict(지표=name, 현재값=val, 기준=asof, 역사적백분위=float((hist[name] < val).mean()),
                         분위=q + 1, 이후12개월평균=float(b.mean()), 하락확률=float((b < 0).mean()),
                         표본개월=len(b), 기간=f"{hist.index[0].year}~", 의미=meaning))
    t = pd.DataFrame(rows).set_index("지표")
    return dict(table=t, avg_ret=float(t["이후12개월평균"].mean()), avg_down=float(t["하락확률"].mean()),
                base_ret=base["mean"], base_down=base["down_rate"], baseline=base,
                analogs=analogs(d, cur))


def analogs(d: pd.DataFrame, cur: dict, k: int = 8) -> pd.DataFrame:
    """지금과 지표 조합이 가장 비슷했던 과거 시기 (연도 중복 없이 k개)."""
    cols = list(ROBUST)
    hist = d[cols + ["fwd12"]].dropna()
    mu, sd = hist[cols].mean(), hist[cols].std()
    z = (hist[cols] - mu) / sd
    now = (pd.Series({c: cur[c][0] for c in cols}) - mu) / sd
    dist = np.sqrt(((z - now) ** 2).sum(axis=1)).sort_values()
    out, years = [], set()
    for t, dv in dist.items():
        if t.year in years:
            continue
        years.add(t.year)
        out.append(dict(시기=f"{t:%Y-%m}", 유사도거리=round(float(dv), 2), 이후12개월=float(hist.loc[t, "fwd12"]),
                        **{c: float(hist.loc[t, c]) for c in cols}))
        if len(out) >= k:
            break
    return pd.DataFrame(out).set_index("시기")
