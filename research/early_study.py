"""검증 3: 뉴스보다 먼저 움직이는 신호가 바닥권 매집주의 성과를 더 가려내는가.

대상: 전략 시그널 (S&P1500, 2024-10~2026-09, 5거래일마다, 고점대비 -35% 이상 필터 통과 종목)
  * 위키피디아 관심도: 최근 20일 조회수 / 이전 100일 평균
  * SEC 13D/13G: 시그널 직전 90일 내 5% 이상 지분 신고
결과: 전체 / 전략 상위 10 각각에서 신호 유무별 이후 20·60일 수익, 전·후반 일관성.

입력: scratchpad 의 signals.pkl 경로를 인자로 받는다.
실행: .venv/Scripts/python.exe research/early_study.py <signals.pkl>
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd

from whale.early import attention, sec_13dg, whale_filings, wiki_titles, wiki_views_many

AGG = dict(n=("f60", "size"), 평균60=("f60", "mean"), 중앙60=("f60", "median"),
           승률60=("f60", lambda s: (s > 0).mean()), 하위10=("f60", lambda s: s.quantile(.1)),
           평균20=("f20", "mean"))


def show(df: pd.DataFrame, col: str, title: str) -> None:
    dates = sorted(df.date.unique())
    mid = dates[len(dates) // 2]
    print(f"\n── {title}")
    t = df.groupby(col, observed=True).agg(**AGG)
    t["전반 평균60"] = df[df.date < mid].groupby(col, observed=True).f60.mean()
    t["후반 평균60"] = df[df.date >= mid].groupby(col, observed=True).f60.mean()
    print(t.round(3).to_string())


if __name__ == "__main__":
    sig = pd.read_pickle(sys.argv[1])
    sig = sig[sig.drawdown >= 0.35].copy()
    pr = lambda c: sig.groupby("date")[c].rank(pct=True)
    sig["score"] = (pr("ad_chg") + pr("cmf20") + pr("obv_chg") + pr("updown_vol")) / 4 \
        + .5 * pr("days_since_low") + .5 * pr("drawdown")
    tickers = sorted(sig.t.unique())
    print(f"시그널 {len(sig)}건, 종목 {len(tickers)}개")

    # 1) 위키피디아
    titles = wiki_titles()
    print(f"위키 문서 매핑 {sum(t in titles for t in tickers)}/{len(tickers)}")
    views = wiki_views_many(tickers, start="20231201")
    att = [attention(views[t], d) if t in views else {} for t, d in zip(sig.t, sig.date)]
    sig = pd.concat([sig.reset_index(drop=True), pd.DataFrame(att)], axis=1)

    # 2) SEC 13D / 13G
    df13 = sec_13dg(date(2024, 7, 1), date(2026, 9, 30))
    print(f"13D/13G 공시 (대상 회사 기준) {len(df13)}건, 종목 {df13.ticker.nunique()}개")
    wf = [whale_filings(df13, t, d) for t, d in zip(sig.t, sig.date)]
    sig = pd.concat([sig, pd.DataFrame(wf)], axis=1)

    sig["관심도"] = pd.cut(sig.attn_ratio, [0, 0.8, 1.2, 2.0, np.inf],
                        labels=["감소(<0.8)", "보통", "증가(1.2~2)", "급증(>2)"])
    sig["13D(경영참여 5%+)"] = np.where(sig.f13d_new + sig.f13d_amend > 0, "있음", "없음")
    sig["13G 신규(5%+)"] = np.where(sig.f13g_new > 0, "있음", "없음")
    sig["13G 변경"] = np.where(sig.f13g_amend > 0, "있음", "없음")

    top = sig.sort_values("score", ascending=False).groupby("date").head(10)
    for col in ("관심도", "13D(경영참여 5%+)", "13G 신규(5%+)", "13G 변경"):
        show(sig, col, f"[전체 바닥권] {col}")
        show(top, col, f"[전략 상위10] {col}")
    sig.to_pickle(Path(sys.argv[1]).with_name("signals_early.pkl"))
