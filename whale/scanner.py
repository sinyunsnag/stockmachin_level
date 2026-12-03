"""스캔 파이프라인.

시세 → 바닥권 필터 → 고래 매집·바닥 성숙·변동성 수축 점수 → 상위 종목 (20년 검증에서 초과수익 없음: README 참고)
→ 경고: 주도 섹터 내 단독 급락(검증) / 선행 신호: 애널리스트 전망 변화·13D 공시
"""
from __future__ import annotations

from collections import Counter, defaultdict

import pandas as pd

from . import bottom, early
from .config import StrategyConfig
from .data import BENCH, download
from .gics_ko import industry_ko, sector_ko
from .indicators import compute_features
from .scenarios import historical_samples, scenarios_for, signal_windows, summarize_samples
from .sector import EQUAL_WEIGHT, SECTOR_ETF, leading_sectors, lone_faller_warning, market_breadth
from .strategy import grade, score_at, trade_plan
from .universe import load_meta

EXTRA = sorted(set(SECTOR_ETF.values()) | {BENCH})


def _row(t: str, ps, meta: pd.DataFrame, sectors: dict) -> dict:
    m = ps.metrics
    info = meta.loc[t] if t in meta.index else None
    sector = info["sector"] if info is not None else None
    industry = info["industry"] if info is not None else None
    warnings = []
    w = lone_faller_warning(sector, m.get("drawdown", float("nan")), sectors)
    if w:
        warnings.append(w)
    return dict(
        ticker=t, name=(info["name"] if info is not None else None) or t,
        sector=sector, sector_ko=sector_ko(sector), industry=industry, industry_ko=industry_ko(industry),
        score=ps.score100, grade=grade(ps.score100), whale=ps.whale, bottom=ps.bottom, vcp=ps.chart,
        passed=ps.passed, fail_reason=ps.fail_reason, metrics=m, reasons=list(ps.reasons),
        warnings=warnings, plan=trade_plan(m), early_pos=[], early_neg=[],
    )


def _add_early(rows: list[dict]) -> None:
    sig = early.collect([r["ticker"] for r in rows])
    for r in rows:
        raw = sig.get(r["ticker"], {})
        r["early_pos"], r["early_neg"] = early.interpret(raw)
        r["early_raw"] = raw


def scan(tickers: list[str], cfg: StrategyConfig, period: str = "2y",
         use_cache: bool = True) -> tuple[list[dict], dict]:
    data = download(sorted(set(tickers) | set(EXTRA) | {EQUAL_WEIGHT}), period=period, use_cache=use_cache)
    benchmark = data[BENCH]
    bench = benchmark["Close"]
    last_date = bench.index[-1]
    meta, sectors = load_meta(), leading_sectors(data)
    targets = [t for t in tickers if t in data]

    stats: Counter = Counter(universe=len(tickers), downloaded=len(targets))
    windows = signal_windows(benchmark)
    samples = defaultdict(list)
    scored = []
    for t in targets:
        df = data[t]
        features = compute_features(df, cfg.spike_mult, bench)
        for group, observation in historical_samples(df, features, windows, cfg):
            samples[group].append(observation)
        if (last_date - df.index[-1]).days > 7:
            stats["거래 정지/상폐 의심"] += 1
            continue
        ps = score_at(features, len(df) - 1, cfg)
        if not ps.passed:
            stats[ps.fail_reason.split(" (")[0]] += 1
            continue
        stats["필터 통과"] += 1
        fx = bottom.features(features, len(df) - 1, ps.metrics, ps.metrics["parts"], ps.total, ps.whale, bench)
        scored.append((t, ps, fx, bottom.news_jump(df, bench)))

    # 바닥권 통과 종목 전체 안에서 '크게 움직일 가능성' 순위 (20년 검증: 고래 점수 순서는 효과 없음)
    move = bottom.move_percentile([fx for _, _, fx, _ in scored])
    order = sorted(range(len(scored)), key=lambda k: -move[k])
    picks = []
    for k in order[: cfg.top_n]:
        t, ps, fx, jump = scored[k]
        r = _row(t, ps, meta, sectors)
        r.update(move=float(move[k]), move_band=bottom.band(move[k]), jump=jump)
        picks.append(r)
    scenarios = summarize_samples(samples)
    for r in picks:
        r["scenarios"] = scenarios_for(scenarios, r["metrics"]["setup"], r["grade"])
    print(f"  증권사 목표가 변경 조회 (최근 90일): {len(picks)}종목", flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as ex:
        for r, a in zip(picks, ex.map(lambda r: bottom.analyst_flow(r["ticker"]), picks)):
            r["analyst"] = a
    print(f"  선행 신호 조회 (애널리스트 전망·13D): {len(picks)}종목", flush=True)
    _add_early(picks)
    stats["추천"] = len(picks)
    print("  단기 상승 후보 추리기 (잔차 모멘텀·급등·목표가)", flush=True)
    from .short_term import candidates as short_candidates
    try:
        shorts = short_candidates(data, targets, bench, meta, cfg.short_top_n)
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] 단기 후보 실패: {e}")
        shorts = []
    return picks, dict(stats, as_of=str(last_date.date()), market_breadth=market_breadth(data), short=shorts)


def check_holdings(hold: dict, cfg: StrategyConfig, use_cache: bool = True) -> list[dict]:
    """보유 종목 점검. 추천과 같은 검증 로직(매집 흐름·섹터 단독 급락·이익 전망)을 보유 관점으로 해석한다.

    '점검 필요' 조건 (하나라도 해당):
      * 평단 대비 -15% 이하 — 리포트 손절 상한과 같은 기준
      * 주도 섹터 안에서 혼자 급락 (검증된 꼬리위험 경고)
      * 애널리스트 이익 전망 90일 -10% 이하 또는 하향 우세
      * 고래 점수가 낮고(40점 중 12 미만) 고점 대비 하락 중 — 거래량상 매도(분산) 우위
    """
    positions = hold["positions"]
    if not positions:
        return []
    rows = {r["ticker"]: r for r in analyze([p["ticker"] for p in positions], cfg, use_cache=use_cache)}
    out = []
    for p in positions:
        r = rows.get(p["ticker"], {})
        flags = []
        if p["pnl_pct"] <= -0.15:
            flags.append(f"평단 대비 {p['pnl_pct']:.0%} — 손절 기준(-15%) 도달")
        if "error" not in r and r:
            flags += r["warnings"]
            e90 = r.get("early_raw", {}).get("eps_90d")
            if (e90 is not None and e90 <= -0.10) or any("하향" in s for s in r["early_neg"]):
                flags.append("애널리스트 이익 전망 하향")
            if r["whale"] < 12 and r["metrics"].get("drawdown", 0) >= 0.15:
                flags.append(f"거래량상 매도 우위 (고래 {r['whale']:.0f}/40)")
        if p["weight"] >= 0.25 and len(positions) > 1:
            flags.append(f"단일 종목 비중 {p['weight']:.0%} — 분산 권장")
        out.append({**p, "analysis": r, "flags": flags,
                    "sector_ko": r.get("sector_ko", "-") if r else "-",
                    "status": "점검 필요" if flags else "유지"})
    return out


def analyze(tickers: list[str], cfg: StrategyConfig, period: str = "2y", use_cache: bool = True) -> list[dict]:
    """개별 종목 상세 (필터에 걸려도 점수를 보여준다)."""
    data = download(sorted(set(tickers) | set(EXTRA)), period=period, use_cache=use_cache, verbose=False)
    bench = data[BENCH]["Close"]
    meta, sectors = load_meta(), leading_sectors(data)
    out = []
    for t in tickers:
        if t not in data:
            out.append(dict(ticker=t, error="시세 없음"))
            continue
        ps = score_at(compute_features(data[t], cfg.spike_mult, bench), len(data[t]) - 1, cfg, strict=False)
        if "pivot" not in ps.metrics:
            out.append(dict(ticker=t, error=ps.fail_reason))
            continue
        out.append(_row(t, ps, meta, sectors))
    _add_early([r for r in out if "error" not in r])
    return out
