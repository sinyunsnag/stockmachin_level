"""추천 성과 추적: 매 스캔의 추천을 저장하고, 이후 실제 수익률을 채점한다.

  * 저장: data/track/YYYYMMDD.json (스캔 기준일별 1개, 같은 기준일에 다시 돌리면 덮어씀)
  * 채점: 기준일 다음 거래일 시가 진입 → 20/60거래일 뒤 종가. 같은 기간 SPY 와 비교.
          아직 기간이 안 찼으면 최근 종가까지의 수익률을 '진행 중'으로 표시한다.
  * 백테스트와 달리 실제로 추천했던 목록이므로 사후 편향이 없다. Claude 판정별 성과도 여기서만 검증할 수 있다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .data import BENCH, download

TRACK_DIR = Path(__file__).resolve().parent.parent / "data" / "track"
HOLDS = (20, 60)


def save(picks: list[dict], stats: dict, ai: dict | None = None) -> Path | None:
    """스캔 결과 저장. 기준일(as_of)이 같으면 덮어쓴다."""
    as_of = stats.get("as_of")
    if not as_of or not picks:
        return None
    verdicts = (ai or {}).get("stocks", {}) or {}
    tone = lambda t, k: verdicts.get(t, {}).get(k)  # noqa: E731
    rows = [dict(ticker=r["ticker"], name=r["name"], sector=r.get("sector_ko"), rank=n,
                 score=r["score"], grade=r["grade"], setup=r["metrics"]["setup"],
                 price=round(r["metrics"]["price"], 4), stop_pct=round(r["plan"]["risk_pct"], 4),
                 verdict=verdicts.get(r["ticker"], {}).get("verdict"), move=r.get("move_band"),
                 news_tone=tone(r["ticker"], "news_tone"), crowd_tone=tone(r["ticker"], "crowd_tone"),
                 tone_shift=tone(r["ticker"], "tone_shift"), dilution=tone(r["ticker"], "dilution"),
                 priced_in=tone(r["ticker"], "priced_in"), jump=bool(r.get("jump")),
                 pt_up=(r.get("analyst") or {}).get("pt_up"), pt_down=(r.get("analyst") or {}).get("pt_down"),
                 ai_score=r.get("ai_score") or tone(r["ticker"], "recovery_score"), my_score=r.get("judge") if r.get("judge_src") == "내 판단" else None)
            for n, r in enumerate(picks, 1)]
    TRACK_DIR.mkdir(parents=True, exist_ok=True)
    path = TRACK_DIR / f"{as_of.replace('-', '')}.json"
    path.write_text(json.dumps({"as_of": as_of, "picks": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def save_short(shorts: list[dict], stats: dict, ai: dict | None = None) -> Path | None:
    """단기 상승 후보 기록 (data/track/short_YYYYMMDD.json). 채점은 바닥권 추천과 같은 방식."""
    as_of = stats.get("as_of")
    if not as_of or not shorts:
        return None
    rev = (ai or {}).get("short", {}) or {}
    rk = ((ai or {}).get("rank") or {}).get("short", {})
    rows = [dict(ticker=s["ticker"], name=s["name"], sector=s.get("sector_ko"), rank=n, kind="short",
                 score=None, grade="단기", setup="단기", price=round(s["price"], 4), stop_pct=0.10, verdict=None,
                 short_score=(rk.get(s["ticker"]) or {}).get("score") or rev.get(s["ticker"], {}).get("short_score"),
                 priced_in=rev.get(s["ticker"], {}).get("priced_in"),
                 news_tone=rev.get(s["ticker"], {}).get("news_tone"), crowd_tone=rev.get(s["ticker"], {}).get("crowd_tone"),
                 jump=bool(s.get("jump")), resid_rank=s.get("resid_rank"))
            for n, s in enumerate(shorts, 1)]
    TRACK_DIR.mkdir(parents=True, exist_ok=True)
    path = TRACK_DIR / f"short_{as_of.replace('-', '')}.json"
    path.write_text(json.dumps({"as_of": as_of, "picks": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def load() -> pd.DataFrame:
    rows = []
    for p in sorted(TRACK_DIR.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        rows += [{**r, "as_of": pd.Timestamp(d["as_of"])} for r in d["picks"]]
    return pd.DataFrame(rows)


def evaluate(use_cache: bool = True) -> pd.DataFrame:
    """추천별 실제 수익률. 컬럼: ret20/ret60 (기간 종료 시), ret_now (최근 종가까지), spy*, days, stopped."""
    rec = load()
    if rec.empty:
        return rec
    data = download(sorted(set(rec.ticker)), period="2y", use_cache=use_cache, verbose=False)
    spy = data[BENCH]
    cal = spy.index
    out = []
    for r in rec.itertuples(index=False):
        row = r._asdict()
        i = cal.searchsorted(r.as_of, side="right")       # 기준일 다음 거래일
        px = data.get(r.ticker)
        if i >= len(cal) or px is None or cal[i] not in px.index:
            out.append({**row, "days": 0})
            continue
        entry, spy_entry = px["Open"].loc[cal[i]], spy["Open"].iat[i]
        held = px.loc[cal[i]:]
        row.update(entry=entry, days=len(cal) - 1 - i,
                   ret_now=held["Close"].iat[-1] / entry - 1, spy_now=spy["Close"].iat[-1] / spy_entry - 1,
                   stopped=bool((held["Low"].iloc[:60] <= entry * (1 - r.stop_pct)).any()))
        for h in HOLDS:
            if i + h < len(cal):
                c = px["Close"].get(cal[i + h], np.nan)
                last = px["Close"].loc[:cal[i + h]].iat[-1]          # 상폐·인수 시 마지막 종가
                row[f"ret{h}"] = (c if np.isfinite(c) else last) / entry - 1
                row[f"spy{h}"] = spy["Close"].iat[i + h] / spy_entry - 1
        out.append(row)
    return pd.DataFrame(out)


def summarize(ev: pd.DataFrame) -> dict:
    """{"n_dates", "n", "groups": [{label, n, hold, mean, median, win, spy, beat}]} — 기간이 찬 추천만 집계."""
    if ev.empty:
        return {"n_dates": 0, "n": 0, "groups": [], "open": 0}
    groups = []

    def add(label, x):
        for h in HOLDS:
            col = f"ret{h}"
            if col not in x or x[col].notna().sum() == 0:
                continue
            v = x.dropna(subset=[col])
            groups.append(dict(label=label, hold=h, n=len(v), mean=v[col].mean(), median=v[col].median(),
                               win=(v[col] > 0).mean(), spy=v[f"spy{h}"].mean(),
                               beat=(v[col] > v[f"spy{h}"]).mean()))

    if "kind" in ev and (ev["kind"] == "short").any():
        sh = ev[ev["kind"] == "short"]
        add("단기 후보 전체", sh)
        if "short_score" in sh and sh.short_score.notna().any():
            add("단기 Claude 4~5점", sh[sh.short_score >= 4])
            add("단기 Claude 1~2점", sh[sh.short_score <= 2])
        ev = ev[ev["kind"] != "short"]
    add("전체 추천", ev)
    for g in sorted(ev["grade"].dropna().unique()):
        add(f"등급 {g}", ev[ev.grade == g])
    for v in ("매수 고려", "관망", "제외"):
        if (ev["verdict"] == v).any():
            add(f"Claude {v}", ev[ev.verdict == v])
    # 뉴스·여론 (Claude 판단) — 앞으로 쌓아서 검증
    for col, label in (("news_tone", "뉴스"), ("crowd_tone", "여론")):
        if col in ev and ev[col].notna().any():
            add(f"{label} 긍정(+1 이상)", ev[ev[col] >= 1])
            add(f"{label} 부정(-1 이하)", ev[ev[col] <= -1])
    for col, label in (("ai_score", "Claude 회복 점수"), ("my_score", "내 판단 점수")):
        if col in ev and ev[col].notna().any():
            add(f"{label} 4~5점", ev[ev[col] >= 4])
            add(f"{label} 1~2점", ev[ev[col] <= 2])
    for col, vals in (("tone_shift", ("좋아지는 중", "나빠지는 중")), ("dilution", ("최근 증자·발행 있음", "없음")),
                      ("priced_in", ("아직 덜 반영", "이미 반영")), ("move", ("상위 10%", "하위 50%"))):
        if col in ev:
            for v in vals:
                if (ev[col] == v).any():
                    add(f"{v}", ev[ev[col] == v])
    done = ev["ret20"].notna().sum() if "ret20" in ev else 0
    return {"n_dates": ev.as_of.nunique(), "n": len(ev), "groups": groups, "open": len(ev) - int(done)}
