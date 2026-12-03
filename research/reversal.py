"""'분위기 반전' 검증: 시장 반전 시점 + 실적과 무관한 거래량 동반 급등(뉴스 흔적) 이후 바닥권 종목의 성과.

  1. 시장 국면: 신호일이 속한 달의 시장 신호(whale.timing, 직전 월말 기준)
       - 하락 추세 중 / 상승 전환 직후(하락→상승 바뀐 뒤 3개월 이내) / 상승 추세 지속
  2. 종목 반전 사건: 신호일 전 20거래일 안에 하루 수익률이 SPY 대비 +8% 이상이고 거래량이 50일 평균의 3배 이상인 날이 있고,
     그날이 실적 발표 반응일 ±2거래일 밖일 것 (= 실적이 아닌 소식으로 급등했을 가능성)
  모든 정보는 신호일까지 알 수 있는 것만 쓴다.

  python -m research.reversal
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.timing import monthly, rules

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
PERIODS = [("05-09", "2005", "2009"), ("10-14", "2010", "2014"), ("15-19", "2015", "2019"), ("20-25", "2020", "2025")]


def market_state(dates: pd.Series) -> pd.Series:
    mkt, rf = monthly()
    inv = rules(mkt, rf)["둘 다 하락 시 현금 (기본)"]
    state = pd.Series("상승 지속", index=inv.index)
    state[~inv] = "하락 추세"
    turned = inv & ~inv.shift(1, fill_value=True)
    recent = turned | turned.shift(1, fill_value=False) | turned.shift(2, fill_value=False)
    state[recent & inv] = "상승 전환 직후"
    # 신호일에는 직전 월말 신호만 알 수 있다
    prev_me = (dates - pd.offsets.MonthEnd(1)).dt.normalize()
    return pd.Series(state.reindex(prev_me.to_numpy()).to_numpy(), index=dates.index)


def jump_events(df: pd.DataFrame) -> pd.DataFrame:
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    spy = data["SPY"]["Close"].pct_change()
    ev = pd.read_pickle(OUT / "earn_events.pkl")
    edays = {t: pd.DatetimeIndex(g.rday) for t, g in ev.groupby("ticker")}
    flag, size = np.zeros(len(df), bool), np.full(len(df), np.nan)
    pos = {}
    for t, g in df.groupby("ticker"):
        px = data[t]
        ret = px["Close"].pct_change() - spy.reindex(px.index).fillna(0)
        vx = px["Volume"] / px["Volume"].rolling(50, min_periods=30).mean().shift(1)
        jump = (ret >= 0.08) & (vx >= 3)
        jd = px.index[jump.to_numpy()]
        if len(jd) and t in edays:
            ed = edays[t]
            near = np.array([np.abs((ed - d).days).min() <= 3 if len(ed) else False for d in jd])
            jd = jd[~near]
        jr = ret.reindex(jd)
        idx = px.index
        for i, d in zip(g.index, g.date):
            k = idx.searchsorted(d, side="right")
            lo = idx[max(k - 20, 0)] if k > 0 else d
            m = (jd > lo) & (jd <= d)
            if m.any():
                pos[i] = jr[m].max()
    for n, i in enumerate(df.index):
        if i in pos:
            flag[n], size[n] = True, pos[i]
    return df.assign(news_jump=flag, jump_size=size)


def summarize(x: pd.DataFrame, label: str) -> str:
    per = []
    for _, a, b in PERIODS:
        y = x[(x.date >= a) & (x.date <= f"{b}-12-31")]
        per.append(y.groupby("date").r252.mean().mean() if len(y) >= 30 else np.nan)
    return (f"{label:<28}{len(x):>7}{x.r63.median():>+9.1%}{x.r252.median():>+9.1%}{(x.max_up >= .5).mean():>9.0%}"
            f"{(x.min_dn <= -.5).mean():>9.0%}{x.spy252.median():>+8.1%}   " + " ".join(f"{v:+.0%}" for v in per))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    df = pd.read_pickle(OUT / "winners.pkl")
    df = df[df.date <= "2025-11-30"].copy()
    df["state"] = market_state(df["date"])
    df = jump_events(df)
    head = f"{'그룹':<28}{'건수':>7}{'3개월중앙':>9}{'1년중앙':>9}{'+50%도달':>9}{'-50%경험':>9}{'SPY1년':>8}   구간별 1년 평균(날짜별)"
    print("[1] 시장 국면별 바닥권 종목 (2005~2025)")
    print(head)
    for s in ["하락 추세", "상승 전환 직후", "상승 지속"]:
        print(summarize(df[df.state == s], s))
    print(f"  * 상승 전환 직후 신호일 수: {df[df.state == '상승 전환 직후'].date.nunique()}일 "
          f"(전환 횟수가 적어 표본이 작음)")

    print("\n[2] 실적과 무관한 거래량 동반 급등(최근 20일) 여부")
    print(head)
    print(summarize(df[df.news_jump], "급등 있음"))
    print(summarize(df[~df.news_jump], "급등 없음"))
    print(summarize(df[df.news_jump & (df.jump_size >= 0.15)], "급등 +15% 이상"))

    print("\n[3] 둘 다: 시장 상승 전환 직후 + 종목 급등")
    print(head)
    print(summarize(df[(df.state != "하락 추세") & df.news_jump], "시장 하락 아님 + 급등"))
    print(summarize(df[(df.state == "하락 추세") & df.news_jump], "시장 하락 중 + 급등"))
    df.to_pickle(OUT / "reversal.pkl")


if __name__ == "__main__":
    main()
