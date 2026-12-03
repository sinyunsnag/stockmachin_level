"""SEC 'Insider Transactions Data Sets'(Form 3/4/5, 2006~)에서 내부자 장내 매수(코드 P)를 모은다.

신호 정의는 공시일(FILING_DATE) 기준이라 미래 정보 누수가 없다.
  cluster   : 최근 90일 동안 장내 매수를 공시한 서로 다른 내부자 수
  buy_value : 같은 기간 매수 금액 합계 (USD)

  python -m research.insiders      # data/long/insider_buys.pkl
"""
from __future__ import annotations

import io
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from whale.early import BOT_UA

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
URL = "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{y}q{q}_form345.zip"


def quarter(y: int, q: int) -> pd.DataFrame:
    for attempt in range(4):
        r = requests.get(URL.format(y=y, q=q), headers=BOT_UA, timeout=180)
        if r.status_code == 404:
            return pd.DataFrame()
        if r.ok:
            break
        time.sleep(3 * (attempt + 1))
    else:
        r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))

    def read(name, cols):
        with z.open(name) as fh:
            return pd.read_csv(fh, sep="\t", usecols=cols, dtype=str, low_memory=False)

    tr = read("NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE"])
    tr = tr[tr.TRANS_CODE == "P"]
    tr["value"] = pd.to_numeric(tr.TRANS_SHARES, errors="coerce") * pd.to_numeric(tr.TRANS_PRICEPERSHARE, errors="coerce")
    val = tr.groupby("ACCESSION_NUMBER")["value"].sum()
    sub = read("SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "ISSUERTRADINGSYMBOL"]).set_index("ACCESSION_NUMBER")
    own = read("REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"]) \
        .drop_duplicates("ACCESSION_NUMBER").set_index("ACCESSION_NUMBER")
    d = pd.concat([val, sub.reindex(val.index), own.reindex(val.index)], axis=1).dropna(subset=["ISSUERTRADINGSYMBOL"])
    return pd.DataFrame({
        "ticker": d.ISSUERTRADINGSYMBOL.str.strip().str.upper().str.replace(".", "-", regex=False),
        "filed": pd.to_datetime(d.FILING_DATE, format="%d-%b-%Y", errors="coerce"),
        "owner": d.RPTOWNERCIK, "role": d.RPTOWNER_RELATIONSHIP, "value": d.value,
    }).dropna(subset=["filed"]).query("value > 0")


def build(first: int = 2006) -> pd.DataFrame:
    today = pd.Timestamp.today()
    parts = []
    for y in range(first, today.year + 1):
        for q in range(1, 5):
            if pd.Timestamp(year=y, month=3 * q, day=1) > today:
                break
            d = quarter(y, q)
            parts.append(d)
            print(f"  {y}Q{q}: 장내 매수 공시 {len(d):,}건", flush=True)
            time.sleep(0.3)
    return pd.concat(parts, ignore_index=True)


def attach(sig: pd.DataFrame, buys: pd.DataFrame, days: int = 90, min_value: float = 20_000) -> pd.DataFrame:
    """신호(date, ticker)에 최근 days 일간 내부자 매수 집계를 붙인다. 임원·이사의 2만 달러 이상 매수만 센다."""
    b = buys[(buys.value >= min_value) & buys.role.fillna("").str.contains("Officer|Director", case=False)]
    by = {t: g.sort_values("filed") for t, g in b.groupby("ticker")}
    cluster, value = np.zeros(len(sig), int), np.zeros(len(sig))
    for k, (t, d) in enumerate(zip(sig["ticker"], sig["date"])):
        g = by.get(t)
        if g is None:
            continue
        w = g[(g.filed <= d) & (g.filed > d - pd.Timedelta(days=days))]
        if len(w):
            cluster[k], value[k] = w.owner.nunique(), w.value.sum()
    return sig.assign(ins_cluster=cluster, ins_value=value)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1:                       # 형식 확인용: python -m research.insiders 2024 1
        print(quarter(int(sys.argv[1]), int(sys.argv[2])).head(10).to_string())
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        buys = build()
        buys.to_pickle(OUT / "insider_buys.pkl")
        print(f"내부자 장내 매수 {len(buys):,}건 · 종목 {buys.ticker.nunique():,}")
