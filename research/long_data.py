"""장기 백테스트용 데이터: 과거 시점 지수 구성 종목 + 장기 시세.

생존 편향을 줄이기 위해 Wikipedia 의 S&P 500/400/600 편입·편출 이력으로 '그 시점의 구성 종목'을 복원하고,
편출된 종목(인수·상폐 포함)의 시세도 Yahoo 에서 받을 수 있는 만큼 받는다.
받지 못한 종목 수는 coverage 로 보고한다 (남은 편향의 크기).

  python -m research.long_data      # data/long/ 에 저장
"""
from __future__ import annotations

import io
import pickle
import sys
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

from whale.data import BENCH, _split
from whale.sector import EQUAL_WEIGHT, SECTOR_ETF
from whale.universe import HEADERS, WIKI, _yf_symbol

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
START = "2004-01-01"
HIST = {k: f"https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_{k[2:]}" for k in WIKI}


def _flat(cols) -> list[str]:
    return [" ".join(str(x) for x in c if "Unnamed" not in str(x)).strip() if isinstance(c, tuple) else str(c)
            for c in cols]


def changes(key: str) -> pd.DataFrame:
    """date, added, removed (티커, 없으면 None)."""
    html = requests.get(HIST[key], headers=HEADERS, timeout=30).text
    for t in pd.read_html(io.StringIO(html)):
        cols = _flat(t.columns)
        low = [c.lower() for c in cols]
        if any("added" in c for c in low) and any("removed" in c for c in low):
            t.columns = cols
            date_col = next(c for c in cols if "date" in c.lower())
            add_col = next(c for c in cols if "added" in c.lower() and "ticker" in c.lower())
            rem_col = next(c for c in cols if "removed" in c.lower() and "ticker" in c.lower())
            out = pd.DataFrame({
                "date": pd.to_datetime(t[date_col], errors="coerce"),
                "added": t[add_col].map(lambda s: _yf_symbol(s) if isinstance(s, str) else None),
                "removed": t[rem_col].map(lambda s: _yf_symbol(s) if isinstance(s, str) else None),
            }).dropna(subset=["date"])
            return out.sort_values("date").reset_index(drop=True)
    raise RuntimeError(f"{key}: 변경 이력 표를 찾지 못함")


def current(key: str) -> list[str]:
    html = requests.get(WIKI[key], headers=HEADERS, timeout=30).text
    return sorted(set(pd.read_html(io.StringIO(html))[0]["Symbol"].astype(str).map(_yf_symbol)))


def membership(key: str) -> pd.DataFrame:
    """티커별 (start, end) 구간 목록. 현재 구성에서 변경 이력을 거꾸로 되돌려 복원한다."""
    ch = changes(key)
    members = set(current(key))
    open_end = {t: pd.Timestamp.max for t in members}   # 현재 구성원: 끝이 열려 있음
    spans = []
    for row in ch.iloc[::-1].itertuples():
        if row.added and row.added in open_end:          # 이 날 편입 → 구간 시작
            spans.append((row.added, row.date, open_end.pop(row.added)))
        if row.removed:                                   # 이 날 편출 → 그 전까지 구성원
            open_end[row.removed] = row.date
    first = ch["date"].min()
    spans += [(t, pd.Timestamp.min, end) for t, end in open_end.items()]   # 이력 시작 전부터 구성원
    out = pd.DataFrame(spans, columns=["ticker", "start", "end"])
    out = out[out["ticker"].map(lambda t: isinstance(t, str) and t not in ("", "NAN"))]
    out["index"] = key
    out.attrs["history_start"] = first
    return out


def fetch(tickers: list[str], chunk: int = 100) -> dict[str, pd.DataFrame]:
    data = {}
    for n in range(0, len(tickers), chunk):
        part = tickers[n: n + chunk]
        print(f"  시세 {n + len(part)}/{len(tickers)}", flush=True)
        raw = yf.download(part, start=START, auto_adjust=True, group_by="ticker", threads=True, progress=False)
        data.update(_split(raw, part))
    return data


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    mem = pd.concat([membership(k) for k in ("sp500", "sp400", "sp600")], ignore_index=True)
    for k in ("sp500", "sp400", "sp600"):
        m = mem[mem["index"] == k]
        print(f"{k}: 구간 {len(m)}, 티커 {m.ticker.nunique()}, 이력 시작 {m[m.start > pd.Timestamp.min].start.min():%Y-%m}")
    mem.to_pickle(OUT / "membership.pkl")

    tickers = sorted(set(mem.ticker) | set(SECTOR_ETF.values()) | {BENCH, EQUAL_WEIGHT})
    data = fetch(tickers)
    with (OUT / "prices.pkl").open("wb") as fh:
        pickle.dump(data, fh)

    cur = set().union(*(current(k) for k in ("sp500", "sp400", "sp600")))
    gone = set(mem.ticker) - cur
    got = {t for t in gone if t in data}
    print(f"시세 확보 {len(data)}/{len(tickers)} · 과거 구성원(현재 제외) {len(gone)}개 중 시세 확보 {len(got)}개 "
          f"({len(got) / max(len(gone), 1):.0%})")


if __name__ == "__main__":
    main()
