"""저가 급락주 중 공개 촉매로 큰 반등을 설명할 수 있는 후보를 평가한다."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pandas as pd

from . import ai_analyst
from .config import StrategyConfig
from .data import BENCH, download
from .forecast import FORECAST_SCHEMA, FORECAST_SYSTEM, _REFERENCE, _STRING, _date, _object, _reference, assess_trade
from .indicators import compute_features
from .rebound_evidence import attach_earnings, describe_financials, direct_filings, prioritize, recent_earnings
from .scanner import EXTRA
from .sector import EQUAL_WEIGHT
from .strategy import PriceScore, score_at
from .universe import load_meta, load_universe

MIN_WHALE = 20
RESEARCH_LIMIT = 8
PARTIAL_TARGET, FINAL_TARGET = 0.50, 1.0
HOLD_DAYS = 252

REBOUND_SCHEMA = _object({
    **FORECAST_SCHEMA["properties"],
    "catalyst": {"anyOf": [_object({
        "milestone_by": _STRING, "mechanism": _STRING, "invalidation": _STRING, "source": _REFERENCE,
    }), {"type": "null"}]},
    "financing": _object({
        "status": {"type": "string", "enum": ["통과", "제외", "확인 필요"]},
        "reason": _STRING,
        "source": {"anyOf": [_REFERENCE, {"type": "null"}]},
    }),
})
REBOUND_SYSTEM = FORECAST_SYSTEM + """
이 경우 전망 기간은 12개월입니다. catalyst에는 오늘까지 공개된 SEC 공시·회사 IR·규제기관 자료에 기반한
6개월 안의 사업 변화 한 가지를 적으세요. 가이던스 상향, 매출·마진 개선, 실질적 계약 이행, 일정이 확인된 규제
결정처럼 매출·이익·현금흐름으로 이어지는 근거를 제시하세요. milestone_by는 공식 날짜 또는 공개 가이던스의
분기 마감일(YYYY-MM-DD)입니다. 막연한 실적 발표일, 과거 고점 회복, 유동성 없는 홍보와 미확인 소문은
촉매로 평가하지 마세요. 근거가 부족하면 catalyst를 null로 하세요.
거래량은 매수 주체의 신원을 보여주지 않습니다. 13D·Form 4에서 지분 취득이나 공개시장 매수가 확인되면
이를 보조 정보로 검토하고, 실제 사업 개선 효과와 구분하세요.
financing은 가장 최근 10-K/10-Q 또는 후속 공시를 확인해 촉매일까지의 현금·만기·증자 부담,
실질적 희석 및 상장 유지 위험을 점검하세요. 필요 자금이 확인되지 않거나 중대한 희석·상폐 위험이 있으면 제외,
자료를 확인하지 못했으면 확인 필요입니다. 확인이 끝났을 때만 통과를 쓰세요.
강세 가격의 가정은 2배 목표에 맞춰 역산하지 말고 공개된 이익·매출 규모와 관측된 배수로 뒷받침하세요."""


def rebound_config() -> StrategyConfig:
    return StrategyConfig(max_price=30.0, min_drawdown=0.50)


def qualifies(score: PriceScore, cfg: StrategyConfig) -> bool:
    return score.passed and score.whale >= MIN_WHALE and score.score100 >= cfg.min_score100


def _public_record(value, today: date) -> dict | None:
    source = _reference(value, today)
    if source is None:
        return None
    url = urlsplit(source["url"])
    host = url.hostname
    if (host.endswith(".gov") or host.endswith(".gcs-web.com")
            or host.split(".")[0] in {"ir", "investor", "investors", "investorrelations", "investor-relations"}
            or url.path.lower().startswith(("/investors/", "/investor-relations/"))):
        return source
    return None


def screen(data: dict[str, pd.DataFrame], tickers: list[str], meta: pd.DataFrame,
           cutoff: pd.Timestamp) -> tuple[list[dict], date]:
    """미국장 완료 종가로 저가·급락·유동성과 거래량 흐름을 확인한다."""
    cfg = rebound_config()
    if BENCH not in data or data[BENCH].loc[:cutoff].empty:
        raise ValueError("완료된 SPY 일봉을 확인할 수 없습니다.")
    bench = data[BENCH].loc[:cutoff, "Close"]
    signal = bench.index[-1]
    rows = []
    for ticker in tickers:
        prices = data.get(ticker)
        if prices is None or signal not in prices.index:
            continue
        prices = prices.loc[:signal]
        features = compute_features(prices, cfg.spike_mult, bench)
        score = score_at(features, len(features) - 1, cfg)
        if not score.passed:
            continue
        sector = meta.loc[ticker, "sector"] if ticker in meta.index else None
        rows.append(dict(ticker=ticker, sector=str(sector) if pd.notna(sector) and sector else "업종 미확인",
                         score=score.score100, whale=score.whale, technical_pass=qualifies(score, cfg),
                         price=score.metrics["price"],
                         drawdown=score.metrics["drawdown"], turnover=score.metrics["dollar_vol50"]))
    return sorted(rows, key=lambda row: (-row["score"], row["ticker"])), signal.date()


def assess_candidate(row: dict, research: dict | None, today: date) -> dict:
    """공개 촉매, 자금 위험과 목표 가격을 검사한다."""
    if not isinstance(research, dict):
        return dict(status="보류", reason="최신 공시 조사 자료 부족")
    financing = research.get("financing")
    if not isinstance(financing, dict) or _public_record(financing.get("source"), today) is None:
        return dict(status="보류", reason="현금·희석·상장 위험의 공시·IR 원문 확인 필요")
    financing_reason = financing.get("reason")
    if not isinstance(financing_reason, str) or not financing_reason.strip():
        return dict(status="보류", reason="현금·희석·상장 위험 판단 근거 부족")
    if financing.get("status") != "통과":
        return dict(status="제외" if financing.get("status") == "제외" else "보류",
                    reason=financing_reason, references=[financing["source"]])

    catalyst = research.get("catalyst")
    if not isinstance(catalyst, dict) or _public_record(catalyst.get("source"), today) is None:
        return dict(status="보류", reason="촉매의 공시·IR 원문 확인 필요")
    planned = _date(catalyst.get("milestone_by"))
    if planned is None or not today <= planned <= (pd.Timestamp(today) + pd.DateOffset(months=6)).date():
        return dict(status="보류", reason="6개월 이내 공개 촉매 일정 확인 필요")
    if not all(isinstance(catalyst.get(k), str) and catalyst[k].strip() for k in ("mechanism", "invalidation")):
        return dict(status="보류", reason="실적 개선 경로와 철회 조건 확인 필요")

    view = assess_trade(row["price"], research, today)
    if "scenarios" not in view:
        return dict(status="보류", reason=view["reason"])
    refs = [catalyst["source"], financing["source"], *view["references"]]
    result = dict(catalyst=catalyst, references=refs, financing=financing_reason)
    for key in ("scenarios", "method", "earnings_period", "net_debt", "shares"):
        result[key] = view[key]
    if view["scenarios"]["bull"]["price"] < row["price"] * (1 + FINAL_TARGET):
        return dict(status="제외", reason="강세 가격이 2배 목표에 미달", **result)
    if view["action"] != "매수 검토":
        return dict(status="제외", reason=view["reason"], **result)
    return dict(status="통과", reason=view["reason"], **result)


def select_candidates(rows: list[dict], slots: int) -> list[dict]:
    """공개 근거를 통과한 후보의 기준 상승 여력에서 약세 손실 폭을 빼 순위를 매긴다."""
    def margin(row):
        scenarios = row["scenarios"]
        return scenarios["base"]["change"] + min(0, scenarios["bear"]["change"])

    eligible = sorted((r for r in rows if r["status"] == "통과"), key=lambda r: (-margin(r), -r["score"], r["ticker"]))
    selected, sectors = [], set()
    for row in eligible:
        if row["sector"] not in sectors:
            selected.append(row)
            sectors.add(row["sector"])
        if len(selected) >= slots:
            break
    return selected


def run_screen(*, use_cache: bool = True) -> tuple[list[dict], date]:
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    cutoff = now.normalize() - pd.Timedelta(days=int(now.hour < 16))
    cfg = rebound_config()
    tickers = load_universe("sp1500", cfg)
    data = download(tickers + EXTRA + [EQUAL_WEIGHT], use_cache=use_cache)
    screened, signal = screen(data, tickers, load_meta(), cutoff)
    if not screened:
        return [], signal
    earnings = recent_earnings([row["ticker"] for row in screened], signal, use_cache)
    panel = pd.DataFrame(screened).assign(date=pd.Timestamp(signal))
    rows = prioritize(attach_earnings(panel, earnings)).to_dict("records")
    evidence = direct_filings([row["ticker"] for row in rows], signal, use_cache)
    for row in rows:
        entry = evidence.get(row["ticker"], {})
        row["filings"] = entry.get("filings")
        row["financials"] = entry.get("financials", {})
    rows.sort(key=lambda row: (any(filing["risk"] for filing in (row["filings"] or [])),
                               not row["technical_pass"], -row["score"], row["ticker"]))
    return rows, signal


def review(rows: list[dict], signal_date: date) -> list[dict]:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    target = (pd.Timestamp(today) + pd.DateOffset(months=12)).date()

    def one(row: dict) -> dict:
        filings = row.get("filings") or []
        risks = [f for f in filings if f["risk"]]
        if risks:
            return {**row, "status": "보류", "reason": "SEC 공시에서 상장·파산·재무제표 위험 항목 확인",
                    "references": [{"title": f["form"] + " · " + ", ".join(f["items"]), "url": f["url"]} for f in risks]}
        print(f"  {row['ticker']} 공개 자료 조사", flush=True)
        sources = "\n".join(f"{f['published']} {f['form']} {', '.join(f['items'])} {f['url']}" for f in filings[:6])
        earnings = (f"최근 EPS 실제 ${row['actual']:.2f}, 컨센서스 ${row['est']:.2f}."
                    if pd.notna(row.get("actual")) and pd.notna(row.get("est")) else "EPS 비교 자료 부족.")
        financials = describe_financials(row.get("financials", {})) or "직접 수집한 수치 없음."
        prompt = (f"분석일 {today}, 미국 주식 {row['ticker']}, {signal_date} 기준 종가 ${row['price']:.4f}, "
                  f"전망일 {target}. {earnings} 확인 가능한 공개 자료로 촉매, 재무 위험과 가격 가정을 조사하세요. "
                  f"공개 당시 수집한 SEC XBRL 재무를 근거로 사용하세요. {financials}. "
                  f"직접 수집한 SEC 공시 목록을 참고하고 내용은 원문에서 확인하세요.\n{sources}")
        research = ai_analyst.research(prompt, REBOUND_SCHEMA, system=REBOUND_SYSTEM, cli_timeout=180)
        return {**row, **assess_candidate(row, research, today)}

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(one, rows[:RESEARCH_LIMIT]))
