from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from whale.data import download
from whale.forecast import assess_trade, price_outlooks

TODAY = date(2026, 12, 2)


def _reference(published="2026-11-24"):
    return {"published": published, "title": "분기 실적", "url": "https://www.sec.gov/Archives/example",
            "fact": "단위가 명시된 2027년 이익 전망"}


def _response(estimates=(4.5, 6.0, 7.0)):
    values = {
        "method": "pe",
        "earnings_period": "2027 회계연도",
        "financial_source": _reference(),
        "multiple_source": _reference(),
        "balance_sheet": None,
        "net_debt_millions": None,
        "diluted_shares_millions": None,
    }
    for label, estimate in zip(("bear", "base", "bull"), estimates):
        values[label] = {"estimate": estimate, "multiple": 20.0, "reason": "실적과 동종기업 배수 가정"}
    return {"valuation": values, "events": [], "missing": ""}


def _prices(dates):
    return pd.DataFrame({"Open": 100.0, "High": 102.0, "Low": 98.0,
                         "Close": 100.0, "Volume": 1e6}, index=dates)


def test_pe_price_range_drives_buy_hold_and_sell():
    view = assess_trade(100.0, _response(), TODAY)
    assert view["action"] == "매수 검토"
    assert view["scenarios"]["bear"]["price"] == 90
    assert view["scenarios"]["base"]["change"] == pytest.approx(0.20)
    assert view["scenarios"]["bull"]["price"] == 140

    weaker = _response((3, 4, 5.5))
    assert assess_trade(100, weaker, TODAY, held=True)["action"] == "매도 검토"
    assert assess_trade(100, weaker, TODAY)["action"] == "관망"
    assert assess_trade(100, _response((4, 5.2, 6)), TODAY, held=True)["action"] == "보유"


def test_ev_sales_subtracts_net_debt_and_divides_by_diluted_shares():
    research = _response((100, 120, 150))
    inputs = research["valuation"]
    inputs.update(method="ev_sales", net_debt_millions=40, diluted_shares_millions=20,
                  balance_sheet=_reference())
    for case in ("bear", "base", "bull"):
        inputs[case]["multiple"] = 2
    result = assess_trade(8, research, TODAY)
    assert [case["price"] for case in result["scenarios"].values()] == [8, 10, 13]
    assert result["action"] == "매수 검토"


def test_missing_future_or_inconsistent_evidence_withholds_action():
    result = assess_trade(100, None, TODAY, held=True)
    assert result["action"] == "판단 보류" and "scenarios" not in result
    research = _response()
    research["valuation"]["financial_source"] = _reference("2026-12-03")
    assert assess_trade(100, research, TODAY)["action"] == "판단 보류"
    assert assess_trade(100, _response((5.0, 4.5, 6.0)), TODAY)["action"] == "판단 보류"


def test_price_outlook_uses_matching_recent_close_and_sourced_upcoming_events(monkeypatch):
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    last = pd.Timestamp(today) - pd.Timedelta(days=1)
    prices = _prices(pd.DatetimeIndex([last]))
    queries = []

    def fetch(tickers, **kwargs):
        assert kwargs["period"] == "1mo" and kwargs["price_only"]
        return {"SPY": prices, "ABC": prices}

    def research(prompt, schema, *, system):
        queries.append(prompt)
        result = _response()
        for key in ("financial_source", "multiple_source"):
            result["valuation"][key] = _reference(today.isoformat())
        result["events"] = [{"event_date": (today + pd.Timedelta(days=10)).isoformat(),
                             "impact": "실적 발표 예정", "source": _reference(today.isoformat())}]
        return result

    monkeypatch.setattr("whale.forecast.download", fetch)
    monkeypatch.setattr("whale.forecast.ai_analyst.research", research)
    abc, missing = price_outlooks(["ABC", "MISS"])
    assert abc["action"] == "매수 검토"
    assert abc["close"] == 100 and abc["as_of"] == last.date()
    assert abc["events"][0]["impact"] == "실적 발표 예정"
    assert len(queries) == 1 and "ABC" in queries[0]
    assert missing["action"] == "판단 보류"


def test_price_only_download_uses_separate_cache_and_excludes_unclosed_quotes(monkeypatch):
    today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()
    dates = pd.DatetimeIndex([today - pd.Timedelta(days=2), today + pd.Timedelta(days=1)])
    calls = []

    def fetch(tickers, *, auto_adjust, **kwargs):
        calls.append(auto_adjust)
        frame = _prices(dates)
        if auto_adjust:
            frame["Close"] *= 0.9
        return frame

    monkeypatch.setattr("whale.data.yf.download", fetch)
    with TemporaryDirectory(prefix="stockmachine-price-test-") as cache_dir:
        monkeypatch.setattr("whale.data.CACHE_DIR", Path(cache_dir))
        simple = download(["SPY"], price_only=True, verbose=False)["SPY"]
        adjusted = download(["SPY"], verbose=False)["SPY"]
        from_cache = download(["SPY"], price_only=True, verbose=False)["SPY"]
    assert calls == [False, True]
    assert simple.index.tolist() == [dates[0]]
    assert simple["Close"].iat[0] == pytest.approx(100)
    assert adjusted["Close"].iat[0] == pytest.approx(90)
    pd.testing.assert_frame_equal(simple, from_cache)
