"""급락 반등 순위에 사용하는 실적 발표와 SEC 원문 목록."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from math import isfinite
from pathlib import Path
from time import sleep
from urllib.parse import quote

import pandas as pd
import requests
import yfinance as yf
from yfinance.exceptions import YFException

from .early import BOT_UA, _sec_company_tickers
from .universe import _cached, _yf_symbol

EARNINGS_DAYS = 92
SEC_DAYS = 120
ET = "America/New_York"
ARCHIVE = Path(__file__).resolve().parent.parent / "data" / "long" / "earnings.pkl"
EDGAR = "https://www.sec.gov/Archives/edgar/data"
ITEMS = {
    "1.01": "중요 계약", "1.03": "파산·관리절차", "2.02": "실적 발표", "2.03": "부채 인수",
    "3.01": "상장 기준 충족 여부", "3.02": "미등록 지분 발행", "4.02": "기존 재무제표 신뢰 철회",
}
RISK_ITEMS = {"1.03", "3.01", "4.02"}
OWNERSHIP_FORMS = {"SCHEDULE 13D", "SCHEDULE 13D/A", "SC 13D", "SC 13D/A"}
FINANCIAL_TAGS = {
    "현금 및 현금성자산": "CashAndCashEquivalentsAtCarryingValue",
    "유동부채": "LiabilitiesCurrent",
    "영업현금흐름": "NetCashProvidedByUsedInOperatingActivities",
}


def market_close(dates: pd.Series) -> pd.Series:
    return (pd.to_datetime(dates).dt.normalize() + pd.Timedelta(hours=16)).dt.tz_localize(ET).dt.tz_convert("UTC")


def attach_earnings(candidates: pd.DataFrame, earnings: pd.DataFrame) -> pd.DataFrame:
    """신호일 장 마감 전 공개된 최신 실적과 당시 컨센서스를 붙인다."""
    e = earnings[["ticker", "when", "est", "actual"]].copy()
    e["when"] = pd.to_datetime(e["when"], errors="coerce", utc=True).astype("datetime64[ns, UTC]")
    market_time = e["when"].dt.tz_convert(ET)
    e = e[market_time.dt.hour.ne(0) & e["actual"].notna()].dropna(subset=["when"]).sort_values("when")
    if e.empty:
        return candidates.assign(when=pd.NaT, est=float("nan"), actual=float("nan"))
    c = candidates.assign(close_at=market_close(candidates["date"]).astype("datetime64[ns, UTC]"))
    c["ticker"] = c["ticker"].astype("string")
    e["ticker"] = e["ticker"].astype("string")
    return pd.merge_asof(c.sort_values("close_at"), e, left_on="close_at", right_on="when", by="ticker",
                         tolerance=pd.Timedelta(days=EARNINGS_DAYS), allow_exact_matches=False).drop(columns="close_at")


def prioritize(rows: pd.DataFrame) -> pd.DataFrame:
    """어닝 서프라이즈가 있으면 차트 점수가 낮아도 후보에 포함한다."""
    diff = rows["actual"] - rows["est"]
    tier = (diff.gt(0).astype(int) - diff.lt(0).astype(int))
    out = rows.assign(evidence_tier=tier)
    return out.loc[out["technical_pass"] | tier.gt(0)].sort_values(
        ["date", "evidence_tier", "score", "ticker"], ascending=[True, False, False, True])


def recent_earnings(tickers: list[str], signal: date, use_cache: bool) -> pd.DataFrame:
    cols = ["ticker", "when", "est", "actual"]
    if use_cache and ARCHIVE.is_file() and pd.Timestamp(ARCHIVE.stat().st_mtime, unit="s", tz=ET).date() >= signal:
        archive = pd.read_pickle(ARCHIVE)
        return archive.loc[archive.ticker.isin(tickers), cols]

    def one(ticker: str) -> pd.DataFrame:
        def fetch():
            raw = yf.Ticker(ticker).get_earnings_dates(limit=8)
            if raw is None or raw.empty:
                return pd.DataFrame(columns=cols)
            return pd.DataFrame({"ticker": ticker, "when": raw.index, "est": raw["EPS Estimate"].to_numpy(),
                                 "actual": raw["Reported EPS"].to_numpy()}).dropna(subset=["actual"])

        try:
            return _cached(f"rebound_earnings_{ticker}", fetch) if use_cache else fetch()
        except (KeyError, ValueError, requests.RequestException, YFException):
            return pd.DataFrame(columns=cols)

    with ThreadPoolExecutor(max_workers=3) as pool:
        found = [part for part in pool.map(one, tickers) if not part.empty]
    return pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=cols)


def filing_items(payload: dict, cik: int, signal: date) -> list[dict]:
    recent = payload["filings"]["recent"]
    cutoff = market_close(pd.Series([signal])).iat[0]
    rows = []
    fields = ("form", "filingDate", "acceptanceDateTime", "accessionNumber", "primaryDocument", "items")
    for form, filed, accepted, accession, doc, raw_items in zip(*(recent[k] for k in fields)):
        at = pd.to_datetime(accepted, errors="coerce", utc=True)
        if pd.isna(at) or not cutoff - pd.Timedelta(days=SEC_DAYS) <= at < cutoff:
            continue
        codes = {value.strip() for value in raw_items.split(",")} & ITEMS.keys() if isinstance(raw_items, str) else set()
        if form not in {"10-Q", "10-K", "8-K", "8-K/A"} | OWNERSHIP_FORMS:
            continue
        if form.startswith("8-K") and not codes:
            continue
        # For ownership filings the index under the issuer links to the actual filer’s document.
        target = f"{accession}-index.htm" if form in OWNERSHIP_FORMS else quote(doc, safe="/")
        url = f"{EDGAR}/{cik}/{accession.replace('-', '')}/{target}"
        rows.append(dict(form=form, published=filed, accession=accession, url=url, items=[ITEMS[k] for k in sorted(codes)],
                         risk=bool(codes & RISK_ITEMS)))
    return rows


def financial_facts(payload: dict, filings: list[dict], signal: date) -> dict:
    """그때 공개된 10-Q·10-K의 USD 단위 XBRL 수치를 사용한다."""
    accepted = {row["accession"] for row in filings}
    latest = signal.isoformat()
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    out = {}
    for label, tag in FINANCIAL_TAGS.items():
        facts = us_gaap.get(tag, {}).get("units", {}).get("USD", [])
        available = []
        for entry in facts:
            filed, end, value = entry.get("filed", ""), entry.get("end", ""), entry.get("val")
            if (entry.get("form") not in {"10-Q", "10-K", "10-Q/A", "10-K/A"} or not filed or not end
                    or end > latest or type(value) not in (int, float) or not isfinite(value)):
                continue
            if filed < latest or (filed == latest and entry.get("accn") in accepted):
                available.append(entry)
        if available:
            end, filed = max((entry["end"], entry["filed"]) for entry in available)
            chosen = min((entry for entry in available if (entry["end"], entry["filed"]) == (end, filed)),
                         key=lambda entry: entry.get("start") or "")
            out[label] = dict(value=chosen["val"], start=chosen.get("start"), end=end, filed=filed)
    return out


def describe_financials(facts: dict) -> str:
    values = []
    for name, fact in facts.items():
        period = f"{fact['start']}~{fact['end']}" if fact["start"] else fact["end"]
        values.append(f"{name} ${fact['value'] / 1e6:,.1f}M ({period})")
    return " · ".join(values)


def direct_filings(tickers: list[str], signal: date, use_cache: bool = True) -> dict:
    try:
        by_ticker = {_yf_symbol(r["ticker"]): int(r["cik_str"]) for r in _sec_company_tickers().values()}
    except (KeyError, ValueError, requests.RequestException):
        return {}
    result = {}
    with requests.Session() as session:
        session.headers.update(BOT_UA)
        for ticker in tickers:
            cik = by_ticker.get(ticker)
            if cik is None:
                continue

            def get(name, url):
                def fetch():
                    sleep(0.15)
                    response = session.get(url, timeout=12)
                    response.raise_for_status()
                    return response.json()

                return _cached(f"edgar_{name}_{cik}", fetch) if use_cache else fetch()

            try:
                payload = get("submissions", f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
                filings = filing_items(payload, cik, signal)
            except (KeyError, ValueError, requests.RequestException):
                continue
            result[ticker] = {"filings": filings, "financials": {}}
            try:
                facts = get("companyfacts", f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
                result[ticker]["financials"] = financial_facts(facts, filings, signal)
            except (KeyError, ValueError, requests.RequestException):
                pass
    return result
