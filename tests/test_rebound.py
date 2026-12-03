from datetime import date

import pandas as pd
import pytest

from research.rebound_study import FEE, exit_returns
from whale.rebound import assess_candidate, select_candidates
from whale.rebound_evidence import attach_earnings, filing_items, financial_facts, prioritize

TODAY = date(2026, 12, 3)


def _research(bull_eps=12):
    source = {
        "published": "2026-12-01",
        "url": "https://www.sec.gov/Archives/example",
        "title": "분기 공시",
        "fact": "실적과 재무제표",
    }
    return {
        "catalyst": {"milestone_by": "2027-03-31", "mechanism": "계약 매출 반영",
                     "invalidation": "납품 계약 해지", "source": source},
        "financing": {"status": "통과", "reason": "만기와 현금 확인", "source": source},
        "valuation": {
            "method": "pe", "earnings_period": "FY27",
            "financial_source": source, "multiple_source": source,
            "bear": {"estimate": 4, "multiple": 5, "reason": "약세 실적"},
            "base": {"estimate": 8, "multiple": 5, "reason": "기준 실적"},
            "bull": {"estimate": bull_eps, "multiple": 5, "reason": "강세 실적"},
        },
    }


def test_public_catalyst_and_double_scenario_are_both_required():
    row = {"price": 30}
    assert assess_candidate(row, _research(), TODAY)["status"] == "통과"
    assert assess_candidate(row, _research(bull_eps=11), TODAY)["status"] == "제외"
    missing = _research()
    missing["catalyst"] = None
    assert assess_candidate(row, missing, TODAY)["status"] == "보류"
    dilution = _research()
    dilution["financing"]["status"] = "제외"
    assert assess_candidate(row, dilution, TODAY)["status"] == "제외"
    syndicated = _research()
    syndicated["catalyst"]["source"] = {**syndicated["catalyst"]["source"],
                                         "url": "https://example.com/news/repost"}
    assert assess_candidate(row, syndicated, TODAY)["status"] == "보류"


def test_strategy_does_not_fill_slots_with_duplicates_or_unreviewed_names():
    rows = [
        {"ticker": ticker, "sector": sector, "status": status, "score": 70,
         "scenarios": {"base": {"change": base}, "bear": {"change": bear}}}
        for ticker, sector, status, base, bear in [
            ("A", "IT", "통과", 0.50, -0.30), ("B", "IT", "통과", 0.45, -0.05),
            ("C", "Energy", "보류", 0.90, -0.10), ("D", "Health", "통과", 0.30, -0.10),
        ]
    ]
    assert [row["ticker"] for row in select_candidates(rows, 3)] == ["B", "D"]


def test_partial_exit_and_gap_above_final_target_account_for_fees():
    path = pd.DataFrame({"Open": [10.0, 22.0], "High": [15.0, 23.0], "Close": [13.0, 21.0]})
    costs = (1 - FEE) / (1 + FEE)
    returns = exit_returns(path)
    assert returns["hit100"]
    assert returns["full"] == pytest.approx(2.2 * costs - 1)
    assert returns["staged"] == pytest.approx((1.5 + 2.2) / 2 * costs - 1)


def test_earnings_priority_excludes_after_close_and_can_admit_low_technical_score():
    day = pd.Timestamp("2026-12-02")
    candidates = pd.DataFrame({"ticker": ["AAA", "BBB", "CCC"], "date": day, "score": [80, 42, 30],
                               "technical_pass": [True, False, False]})
    earnings = pd.DataFrame([
        ("AAA", "2026-11-30T18:00:00Z", 1.00, 0.80),
        ("AAA", "2026-12-02T21:00:00Z", 1.00, 2.00),
        ("BBB", "2026-12-02T20:59:00Z", 1.00, 1.30),
        ("CCC", "2026-12-02T21:01:00Z", 1.00, 1.50),
    ], columns=["ticker", "when", "est", "actual"])
    result = prioritize(attach_earnings(candidates, earnings))
    assert result["ticker"].tolist() == ["BBB", "AAA"]
    assert result["actual"].tolist() == [1.30, 0.80]
    none = prioritize(attach_earnings(candidates, earnings.iloc[:0]))
    assert none["ticker"].tolist() == ["AAA"]


def test_sec_items_require_publication_before_signal_and_use_original_urls():
    latest = {"form": ["8-K", "8-K", "8-K"], "filingDate": ["2026-12-02"] * 3,
              "accessionNumber": ["0000000001-26-000003", "0000000001-26-000002", "0000000001-26-000001"],
              "primaryDocument": ["late.htm", "warning.htm", "earnings.htm"],
              "acceptanceDateTime": ["2026-12-02T21:01:00Z", "2026-12-02T20:55:00Z", "2026-12-02T20:10:00Z"],
              "items": ["1.03", "3.01, 3.02", "2.02"]}
    output = filing_items({"filings": {"recent": latest}}, 1, date(2026, 12, 2))
    assert [r["risk"] for r in output] == [True, False]
    assert output[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/warning.htm"


def test_ownership_filings_link_the_index_under_the_issuer():
    latest = {"form": ["SCHEDULE 13D/A"], "filingDate": ["2026-11-16"],
              "accessionNumber": ["0000000002-26-000001"], "primaryDocument": ["xslSCHEDULE_13D_X02/primary_doc.xml"],
              "acceptanceDateTime": ["2026-11-16T23:01:33Z"], "items": [""]}
    output = filing_items({"filings": {"recent": latest}}, 1, TODAY)
    assert output[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1/000000000226000001/0000000002-26-000001-index.htm"


def test_xbrl_ignores_restatements_and_same_day_releases_unless_already_accepted():
    cash = [
        {"form": "10-Q", "filed": "2026-11-02", "end": "2026-09-30", "val": 10e6, "accn": "known"},
        {"form": "10-Q/A", "filed": "2026-12-02", "end": "2026-09-30", "val": 20e6, "accn": "same_day"},
        {"form": "10-Q/A", "filed": "2026-12-03", "end": "2026-09-30", "val": 30e6, "accn": "future"},
    ]
    payload = {"facts": {"us-gaap": {"CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": cash}}}}}
    assert financial_facts(payload, [], date(2026, 12, 2))["현금 및 현금성자산"]["value"] == 10e6
    assert financial_facts(payload, [{"accession": "same_day"}], date(2026, 12, 2))["현금 및 현금성자산"]["value"] == 20e6
