"""월말 잔차 모멘텀을 일반 모멘텀, SPY, RSP와 비교한다.

고정 규칙: 당시 S&P 500, 상위 20개, 순위 40위까지 보유, 다음 시가 체결.
최근 21거래일을 건너뛴 뒤 231거래일 동안의 변동성 조정 잔차를 사용한다.
잔차는 종목 로그수익률에서 직전일까지 추정한 베타 × SPY 로그수익률을 뺀 값이다.
잔차 모멘텀 연구: https://pure.eur.nl/en/publications/residual-momentum/

실행: python -m research.residual_momentum [--risk]
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from research.long_analysis import boot_ci
from research.long_data import OUT
from research.long_signals import member_mask
from whale.data import CACHE_DIR
from whale.longdata import fred
from whale.momentum import KEEP as CONCENTRATED_KEEP, TOP as CONCENTRATED_TOP, scores, select_ranked

START = "2006-01-01"
HOLDOUT = "2022-01-01"
TOP, KEEP = 20, 40
FEE = 0.0015  # 매수·매도 각각 15bp
STALE = 5
BORROW_SPREAD = 0.02


def monthly_ranks(opens: pd.DataFrame, closes: pd.DataFrame, membership: pd.DataFrame) -> tuple[list, pd.DataFrame]:
    calendar = closes.index
    month = calendar.to_period("M")
    entries = np.flatnonzero((month[1:] != month[:-1]) & (calendar[1:] >= pd.Timestamp(START))) + 1
    signals = calendar[entries - 1]
    market = np.log(closes["SPY"]).diff()
    tickers = opens.columns
    keep = np.zeros((len(signals), len(tickers)), dtype=bool)
    member_count = np.zeros(len(signals), dtype=int)
    for ticker, spans in membership.groupby("ticker"):
        in_index = member_mask(spans, signals)
        member_count += in_index
        if ticker in tickers:
            keep[:, tickers.get_loc(ticker)] = in_index

    signal_values = np.full((2, len(signals), len(tickers)), np.nan)
    for col, ticker in enumerate(tickers):
        if not keep[:, col].any():
            continue
        signal_values[:, :, col] = [s.reindex(signals).to_numpy() for s in scores(closes[ticker], market)]
    signal_values = np.where(keep, signal_values, np.nan)
    ranks = []
    for matrix in signal_values:
        ranks.append({
            entry: np.argsort(-row, kind="stable")[:np.isfinite(row).sum()]
            for entry, row in zip(entries, matrix)
        })
    coverage = pd.DataFrame({
        "members": member_count,
        "quoted": (keep & closes.loc[signals, tickers].gt(0).to_numpy()).sum(axis=1),
        "ranked": np.isfinite(signal_values[0]).sum(axis=1),
    }, index=calendar[entries])
    return ranks, coverage


def rebalance(shares: np.ndarray, cash: float, at_open: np.ndarray, selected: np.ndarray, fee: float, *, top: int):
    traded = np.isfinite(at_open) & (at_open > 0)
    held = np.where(traded, shares * at_open, 0)
    # 거래가 막힌 포지션과 비어 있는 슬롯은 그대로 둔다.
    available = held.sum() + cash
    target = np.zeros_like(shares)
    target[selected] = available / top
    delta = np.where(traded, target - held, 0)
    sells, buys = np.maximum(-delta, 0), np.maximum(delta, 0)
    cash += sells.sum() * (1 - fee)
    if buys.sum() > 0:
        buys *= min(1.0, max(cash, 0.0) / (buys.sum() * (1 + fee)))
    cash = max(0.0, cash - buys.sum() * (1 + fee))
    shares[traded] += (buys[traded] - sells[traded]) / at_open[traded]
    turnover = (buys.sum() + sells.sum()) / (2 * available) if available else 0.0
    return cash, turnover


def simulate(opens: pd.DataFrame, closes: pd.DataFrame, ranks: dict, fee: float, *,
             top: int = TOP, keep: int = KEEP) -> pd.DataFrame:
    if not ranks:
        raise ValueError("월간 전략을 평가할 거래일이 부족합니다.")
    start = min(ranks)
    open_values = opens.to_numpy()
    close_values = closes.reindex(index=opens.index, columns=opens.columns).to_numpy()
    n = opens.shape[1]
    shares, marks = np.zeros(n), np.zeros(n)
    missing_age = np.zeros(n, dtype=int)
    cash = 1.0
    rows = []
    for i in range(start, len(opens)):
        turnover = 0.0
        if i in ranks:
            held = set(np.flatnonzero(shares > 1e-10))
            selected = np.asarray(select_ranked(ranks[i], held, top=top, keep=keep), dtype=int)
            cash, turnover = rebalance(shares, cash, open_values[i], selected, fee, top=top)

        close = close_values[i]
        quoted = np.isfinite(close) & (close > 0)
        missing_age = np.where(quoted, 0, missing_age + 1)
        marks[quoted] = close[quoted]
        write_downs = int(((missing_age == STALE) & (shares > 1e-10)).sum())
        marks[missing_age >= STALE] = 0
        rows.append((cash + shares @ marks, turnover, write_downs))
    return pd.DataFrame(rows, index=opens.index[start:], columns=["nav", "turnover", "unpriced"])


def leveraged_spy(spy: pd.DataFrame, entries, fedfunds: pd.Series, *,
                  leverage: float = 1.25, fee: float = FEE, spread: float = BORROW_SPREAD) -> pd.Series:
    """월초 시가에 목표 배수를 복원하고 직전 월 평균 금리로 차입 이자를 반영한다."""
    entries = set(entries)
    start = min(entries)
    dates = spy.index[start:]
    annual_rate = fedfunds.sort_index().dropna() / 100 + spread
    annual_rate.index += pd.offsets.MonthBegin(1)
    rate = annual_rate.reindex(dates, method="ffill").to_numpy()
    if not np.isfinite(rate).all():
        raise ValueError("차입 비용을 계산할 월간 금리가 부족합니다.")
    days = dates.to_series().diff().dt.days.fillna(0).to_numpy()
    rows = np.zeros(len(dates))
    shares, cash = 0.0, 1.0
    for j, (opening, closing) in enumerate(spy[["Open", "Close"]].iloc[start:].to_numpy()):
        if cash < 0:
            cash *= (1 + rate[j - 1] / 365) ** days[j]
        if j + start in entries:
            assets = shares * opening
            equity = cash + assets
            if equity <= 0:
                break
            desired = leverage * equity - assets
            trade = desired / (1 + np.sign(desired) * leverage * fee)
            shares += trade / opening
            cash -= trade + abs(trade) * fee
        equity = cash + shares * closing
        if equity <= 0:
            break
        rows[j] = equity
    return pd.Series(rows, index=dates)


def stats(nav: pd.Series, start: str) -> tuple[float, float, float]:
    end_values = nav.loc[start:]
    before = nav.loc[nav.index < end_values.index[0]]
    first = float(before.iloc[-1]) if len(before) else 1.0
    path = np.r_[first, end_values.to_numpy()]
    total = path[-1] / path[0] - 1
    annual = (1 + total) ** (252 / len(end_values)) - 1
    drawdown = np.min(path / np.maximum.accumulate(path) - 1)
    return float(total), float(annual), float(drawdown)


def compare_risk(opens: pd.DataFrame, closes: pd.DataFrame, spy: pd.DataFrame, ranks: dict) -> None:
    """상위 10개 집중과 1.25배 차입을 기존 전략 및 SPY와 같은 기간에 비교한다."""
    rates_cache = sorted(CACHE_DIR.glob("*_fred_FEDFUNDS.pkl"))
    rate = pd.read_pickle(rates_cache[-1]) if rates_cache else fred("FEDFUNDS")
    start = min(ranks)
    passive = spy["Close"].iloc[start:] / (spy["Open"].iat[start] * (1 + FEE))
    models = {
        "SPY 보유": passive,
        "잔차 모멘텀 20종목": simulate(opens, closes, ranks, FEE).nav,
        "잔차 모멘텀 10종목": simulate(opens, closes, ranks, FEE,
                                   top=CONCENTRATED_TOP, keep=CONCENTRATED_KEEP).nav,
        "SPY 1.25배": leveraged_spy(spy, ranks, rate),
        "SPY 1.25배 (고금리)": leveraged_spy(spy, ranks, rate, spread=0.04),
    }
    print(f"\n편도 거래비용 {FEE:.2%} · 1.25배 월초 복원 · 차입 금리 FEDFUNDS +2%p (고금리 +4%p)")
    for name, nav in models.items():
        _, full, full_dd = stats(nav, START)
        _, recent, recent_dd = stats(nav, HOLDOUT)
        print(f"{name:<19} 전체 연수익 {full:+.2%} · 낙폭 {full_dd:.2%} | "
              f"최근 연수익 {recent:+.2%} · 낙폭 {recent_dd:.2%}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--risk", action="store_true", help="10종목 집중과 SPY 1.25배 비교")
    args = parser.parse_args()
    membership = pd.read_pickle(OUT / "membership.pkl")
    membership = membership[membership["index"] == "sp500"]
    data = pd.read_pickle(OUT / "prices.pkl")
    tickers = sorted(set(membership["ticker"]) & data.keys())
    calendar = data["SPY"].index
    closes = pd.DataFrame({t: data[t]["Close"] for t in [*tickers, "SPY", "RSP"]}, index=calendar)
    opens = pd.DataFrame({t: data[t]["Open"] for t in tickers}, index=calendar)
    ranks, coverage = monthly_ranks(opens, closes, membership)
    print(f"최종 구간 {HOLDOUT} 이후 · 월말 순위 · 다음 거래일 시가 · 기본 상위 {TOP}개 · {KEEP}위까지 보유")
    print("월말 시세 확보율 중앙값",
          f"전체 {(coverage.quoted / coverage.members).median():.1%},",
          f"최종 구간 {(coverage.loc[HOLDOUT:].quoted / coverage.loc[HOLDOUT:].members).median():.1%}")
    if args.risk:
        compare_risk(opens, closes, data["SPY"], ranks[0])
        return
    for fee in (FEE, FEE * 2):
        residual, ordinary = (simulate(opens, closes, ranking, fee) for ranking in ranks)
        start = residual.index[0]
        benchmarks = {t: closes[t].loc[start:] / (data[t].at[start, "Open"] * (1 + fee)) for t in ("SPY", "RSP")}
        series = {"잔차 모멘텀": residual.nav, "일반 모멘텀": ordinary.nav, **benchmarks}
        print(f"\n편도 비용 {fee * 10000:.0f}bp, {start.date()}~{calendar[-1].date()}")
        for name, nav in series.items():
            total, annual, mdd = stats(nav, START)
            final_total, final_annual, final_mdd = stats(nav, HOLDOUT)
            print(f"{name:<12} 전체 누적 {total:+.1%} · 연환산 {annual:+.2%} · 낙폭 {mdd:.2%} | "
                  f"최종 누적 {final_total:+.1%} · 연환산 {final_annual:+.2%} · 낙폭 {final_mdd:.2%}")
        r, b = residual.nav, benchmarks["SPY"]
        r_month, b_month = r.resample("ME").last(), b.resample("ME").last()
        excess = (r_month.pct_change() - b_month.pct_change()).iloc[:-1].loc[HOLDOUT:]
        lo, hi, _ = boot_ci(excess.to_numpy())
        yearly_turnover = residual.turnover.sum() / (len(residual) / 252)
        print(f"잔차 모멘텀 연 회전율 {yearly_turnover:.0%} · 보유 시세 5일 결측 {residual.unpriced.sum()}건")
        print(f"최종 구간 월평균 SPY 초과 {excess.mean():+.2%} · 블록 부트스트랩 95% [{lo:+.2%}, {hi:+.2%}]")
        if fee == FEE:
            year_end = pd.DataFrame({"잔차 모멘텀": r, "SPY": b}).resample("YE").last()
            annual = year_end.pct_change().loc[HOLDOUT:]
            annual["차이"] = annual["잔차 모멘텀"] - annual["SPY"]
            annual.index = annual.index.year
            print("최종 구간 연도별 수익률 (마지막 해는 데이터 종료일까지)")
            print(annual.to_string(formatters={"잔차 모멘텀": "{:+.2%}".format, "SPY": "{:+.2%}".format,
                                               "차이": lambda x: f"{x * 100:+.2f}%p"}))


if __name__ == "__main__":
    main()
