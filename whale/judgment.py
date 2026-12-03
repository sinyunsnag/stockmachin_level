"""판단 단계: 숫자로 추린 후보를 Claude 판단 + 내 판단으로 최종 순위 매기기.

  숫자(바닥권 필터·움직임 점수·시장 국면·증권사 목표가)는 후보를 추리는 데까지만 쓴다.
  최종 순위는 판단 점수(1~5)로 정한다:  내 점수(data/my_judgment.csv) > Claude 회복 가능성 점수 > 없음
  같은 점수끼리는 움직임 점수 순.

  data/my_judgment.csv  (엑셀로 편집 가능, UTF-8)
    ticker,score,note
    ORCL,4,OCI 매출이 부채 문제를 덮을 것. 12/14 실적 확인 후 매수
    TTD,2,매출 감소가 멈추는 것 확인 전까지 보류
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

PATH = Path(__file__).resolve().parent.parent / "data" / "my_judgment.csv"
LABEL = {5: "매우 높음", 4: "높음", 3: "보통", 2: "낮음", 1: "매우 낮음"}


def load_mine() -> dict[str, dict]:
    if not PATH.exists():
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text("ticker,score,note\n", encoding="utf-8-sig")
        return {}
    df = pd.read_csv(PATH, encoding="utf-8-sig", dtype={"ticker": str})
    out = {}
    for r in df.itertuples():
        t = str(r.ticker).strip().upper().replace(".", "-")
        try:
            s = int(r.score)
        except (TypeError, ValueError):
            continue
        if 1 <= s <= 5:
            out[t] = dict(score=s, note="" if pd.isna(getattr(r, "note", None)) else str(r.note))
    return out


def apply(picks: list[dict], stocks_ai: dict, rank: dict | None = None) -> list[dict]:
    """picks 에 judge(최종 점수)·judge_src·my_note 를 붙이고 판단 점수 순으로 다시 정렬한다."""
    mine = load_mine()
    ranked = (rank or {}).get("bottom", {})
    for r in picks:
        ai = stocks_ai.get(r["ticker"], {}) or {}
        rk = ranked.get(r["ticker"])
        r["ai_score"] = rk["score"] if rk else ai.get("recovery_score")
        r["rank_reason"] = rk["reason"] if rk else None
        m = mine.get(r["ticker"])
        if m:
            r["judge"], r["judge_src"], r["my_note"] = m["score"], "내 판단", m["note"]
        elif isinstance(r["ai_score"], int):
            r["judge"], r["judge_src"] = r["ai_score"], "Claude"
        else:
            r["judge"], r["judge_src"] = None, None
    return sorted(picks, key=lambda r: (-(r["judge"] or 0), -(r.get("move") or 0)))
