"""미국주식 시장 신호 · 관심 종목 분석기.

흐름: ① 시장 신호(지수 보유/현금) → ② 숫자로 후보 추리기(바닥권·단기) → ③ Claude·내 판단 → ④ 성과 채점.

사용 예:
  python main.py scan                       # 전체 분석 → reports/분석리포트_YYYYMMDD.docx (매일 자동 실행: run_daily.bat)
  python main.py scan --ai-top 20 --short-ai 10   # Claude 판단 종목 수 늘리기
  python main.py scan --no-ai               # Claude 판단 생략 (숫자만)
  python main.py timing                     # 시장 신호: 지수 ETF 보유/현금, 바닥권 매수 적기
  python main.py track                      # 지난 관심 종목·판단 점수의 실제 성과
  python main.py analyze ORCL TTD           # 개별 종목 숫자 점검 (콘솔)
  python main.py holdings                   # 나무증권 보유 종목 점검 (콘솔, .env 필요)
  python main.py momentum                   # 잔차 모멘텀 월간 후보 (콘솔, 20년간 S&P500 미달 · 참고용)
  python main.py market                     # 12개월 시장 수익률 분포 (콘솔)
  python main.py forecast ORCL              # [실험용·미검증] Claude 3개월 가격 시나리오

장기 검증은 research/ 스크립트 (README '20년 검증 결과' 참고).
"""
from __future__ import annotations

import argparse
import sys

from whale.config import StrategyConfig
from whale.universe import load_universe


def _cfg(a) -> StrategyConfig:
    cfg = StrategyConfig()
    for k in ("min_price", "max_price", "min_market_cap", "min_dollar_volume", "top_n", "setup", "ai_top_n", "short_ai_n"):
        v = getattr(a, k, None)
        if v is not None:
            setattr(cfg, k, v)
    return cfg


def _valuation_formula(outlook: dict, case: str) -> str:
    assumptions = outlook["scenarios"][case]
    if outlook["method"] == "pe":
        return f"예상 EPS ${assumptions['estimate']:.2f} × P/E {assumptions['multiple']:.1f}배"
    return (f"(예상 매출 ${assumptions['estimate']:,.1f}M × {assumptions['multiple']:.1f}배 "
            f"− 순부채 ${outlook['net_debt']:,.1f}M) ÷ 주식수 {outlook['shares']:,.1f}M")


def _print_forecast(args) -> None:
    from whale.forecast import price_outlooks

    tickers = list(dict.fromkeys(t.strip().upper().replace(".", "-") for t in args.tickers))
    print("[실험용] 이 기능의 가격 시나리오와 매수·매도 판단은 과거 검증을 거치지 않았습니다. 참고로만 보세요.")
    print("최신 실적·공시 및 가격 가정 조사 중", flush=True)
    for outlook in price_outlooks(tickers, held=args.held, use_cache=not args.no_cache):
        print(f"\n{outlook['ticker']} · {outlook['action']}")
        if "close" in outlook:
            print(f"  기준 종가 ${outlook['close']:.2f} ({outlook['as_of']}) · 전망일 {outlook['target_date']}")
        print(f"  판단 근거  {outlook['reason']}")
        if "scenarios" in outlook:
            scenarios = outlook["scenarios"]
            for key, name in (("bear", "약세"), ("base", "기준"), ("bull", "강세")):
                case = scenarios[key]
                print(f"  {name} ${case['price']:.2f} ({case['change']:+.1%})")
            base = scenarios["base"]
            print(f"  기준 계산  {outlook['earnings_period']} · {_valuation_formula(outlook, 'base')}")
            print(f"  기준 가정  {base['reason']}")
            for source in outlook["references"]:
                print(f"  {source['published']} · {source['fact']}")
                print(f"    {source['title']} {source['url']}")
        for event in outlook.get("events", []):
            when = event["date"] or "일정 미확정"
            print(f"  이벤트  {when} · {event['impact']}")
            print(f"    {event['source']['title']} {event['source']['url']}")


def _print_momentum(held: list[str], use_cache: bool) -> None:
    from whale.momentum import KEEP, TOP, latest_plan
    from whale.universe import _yf_symbol

    plan = latest_plan({_yf_symbol(t) for t in held}, use_cache=use_cache)
    print(f"잔차 모멘텀 · {plan['as_of']} 미국장 종가 기준 · {plan['ranked']}/{plan['members']}종목 평가")
    first = plan["first_session"]
    if first is None:
        print("이번 달 첫 거래일 시가 교체 기준")
    else:
        print(f"{first} 미국장 시가 교체 기준")
    print(f"목표 {TOP}종목 · 종목당 {1 / TOP:.0%} · 기존 종목은 {KEEP}위 이내 우선 유지")
    for row in plan["positions"]:
        status = "유지" if row["held"] else "신규 편입"
        print(f"  {row['rank']:>3}위  {row['ticker']:<6}  {row['score']:+.4f}  {status}")
    for row in plan["exits"]:
        reason = f"{row['rank']}위" if row["rank"] is not None else "월말 지수 구성에서 제외"
        print(f"  제외 검토  {row['ticker']} ({reason})")
    if plan["pending"]:
        print("  시세 확인 보류  " + ", ".join(plan["pending"]))




def _holdings(cfg: StrategyConfig, use_cache: bool) -> dict | None:
    """나무증권 보유 종목 조회 + 점검. .env 미설정이면 None."""
    from whale import broker
    if not broker.configured():
        print("  [info] 보유 종목 점검 생략: .env 에 NHPLUG_APP_KEY 미설정 (.env.example 참고)")
        return None
    print("  나무증권 보유 종목 조회 (조회 전용)", flush=True)
    try:
        hold = broker.holdings()
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] 계좌 조회 실패: {e}")
        return None
    for err in hold["errors"]:
        print(f"  [warn] {err}")
    from whale.scanner import check_holdings
    hold["checks"] = check_holdings(hold, cfg, use_cache)
    return hold


def _print_timing(sig: dict) -> None:
    print(f"\n[시장 신호] {sig['stance']} → {sig['action']}")
    print(f"  월말({sig['as_of']}) 기준: 10개월 평균선 {'위' if sig['sma_ok'] else '아래'} ({sig['sma_gap']:+.1%}) · "
          f"12개월 수익 {sig['mom']:+.1%} vs 단기금리 {sig['rf12']:.1%}")
    print(f"  오늘({sig['today']}) 미리보기: SPY {sig['price']:.2f} vs 10개월선 {sig['sma_now']:.2f} ({sig['gap_now']:+.1%}) · "
          f"12개월 {sig['mom_now']:+.1%} → {'보유' if sig['preview_invested'] else '현금'} · 고점 대비 {-sig['drawdown']:.1%}")
    if sig.get("bottom_state"):
        from whale.bottom import ADVICE
        print(f"  바닥권 종목: {sig['bottom_state']} — {ADVICE[sig['bottom_state']]}")
    if 0 < min(sig["gap_now"], sig["sma_gap"]) < 0.02:
        print("  ※ 10개월 평균선에 근접: 월말에 아래로 내려가면 '경계'로 바뀝니다.")


def _print_track(use_cache: bool) -> None:
    from whale import tracker
    ev = tracker.evaluate(use_cache)
    if ev.empty:
        print("추천 기록이 없습니다. `scan` 을 실행하면 data/track/ 에 쌓입니다.")
        return
    sm = tracker.summarize(ev)
    print(f"추천 기록 {sm['n_dates']}일 · {sm['n']}건 (20거래일 미경과 {sm['open']}건)")
    for g in sm["groups"]:
        print(f"  {g['label']:<14} {g['hold']}일: 평균 {g['mean']:+.1%} · 중앙값 {g['median']:+.1%} · 승률 {g['win']:.0%} · "
              f"SPY {g['spy']:+.1%} · SPY 초과 비율 {g['beat']:.0%} ({g['n']}건)")
    live = ev[ev.get("days", 0) > 0] if "ret_now" in ev else ev.iloc[0:0]
    if not live.empty:
        print("\n진행 중 (진입 후 현재까지):")
        for r in live.sort_values(["as_of", "rank"]).itertuples():
            print(f"  {r.as_of:%m-%d} {r.ticker:<6} {r.grade} {r.verdict or '-':<6} {r.days:>3}일 {r.ret_now:+7.1%} "
                  f"(SPY {r.spy_now:+.1%})")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="미국주식 시장 신호 · 관심 종목 분석기")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--min-price", dest="min_price", type=float)
        sp.add_argument("--max-price", dest="max_price", type=float)
        sp.add_argument("--min-mcap", dest="min_market_cap", type=float, help="최소 시가총액 (all 유니버스)")
        sp.add_argument("--min-dollar-vol", dest="min_dollar_volume", type=float)
        sp.add_argument("--setup", choices=["all", "base", "pullback"],
                        help="base=장기 바닥형만(가장 안정적), pullback=급등 후 조정형만")
        sp.add_argument("--no-cache", action="store_true")

    s = sub.add_parser("scan", help="전체 분석 후 Word 리포트 생성")
    s.add_argument("--universe", default="sp1500",
                   help="sp1500(기본) | sp500 | all(중소형주는 신호 신뢰도 낮음) | file:path | AAPL,MSFT")
    s.add_argument("--top", dest="top_n", type=int)
    s.add_argument("--ai-top", dest="ai_top_n", type=int, help="Claude 가 점검할 상위 종목 수 (기본 8)")
    s.add_argument("--no-ai", action="store_true", help="Claude 뉴스·공시 점검 생략")
    s.add_argument("--short-ai", dest="short_ai_n", type=int, help="Claude 가 단기 상승을 판단할 종목 수 (기본 6)")
    common(s)

    a = sub.add_parser("analyze", help="개별 종목 상세 분석 (콘솔)")
    a.add_argument("tickers", nargs="+")
    common(a)

    f = sub.add_parser("forecast", help="[실험용·미검증] 최신 실적·공시로 3개월 가격 범위와 매수·매도 판단")
    f.add_argument("tickers", nargs="+")
    f.add_argument("--held", action="store_true", help="입력한 종목을 보유 중인 것으로 평가")
    f.add_argument("--no-cache", action="store_true", help="기준 종가를 새로 조회")

    m = sub.add_parser("momentum", help="잔차 모멘텀 10종목 월간 편입·유지·제외 후보 (콘솔)")
    m.add_argument("--held", nargs="+", default=[], metavar="TICKER", help="모멘텀 전략에 이미 보유 중인 종목")
    m.add_argument("--no-cache", action="store_true", help="구성 종목과 시세를 새로 조회")


    h = sub.add_parser("holdings", help="나무증권 보유 종목 점검 (콘솔, 조회 전용)")
    common(h)

    sub.add_parser("market", help="12개월 미국시장 총수익률의 역사적 분포")
    sub.add_parser("timing", help="시장 신호: 지수 ETF 보유/현금 전환 판단 (콘솔)")
    tr = sub.add_parser("track", help="지난 추천의 실제 성과 채점 (콘솔)")
    tr.add_argument("--no-cache", action="store_true")


    args = p.parse_args()
    if args.cmd == "forecast":
        _print_forecast(args)
        return

    if args.cmd == "momentum":
        try:
            _print_momentum(args.held, not args.no_cache)
        except ValueError as exc:
            m.exit(1, f"잔차 모멘텀 평가 불가. {exc}\n")
        return


    if args.cmd == "market":
        from whale.outlook import market_baseline, market_return_history

        base = market_baseline(market_return_history()["fwd12"])
        print(f"12개월 미국시장 총수익률 기준 분포 ({base['count']:,}개월 표본)")
        print(f"하위 10% 경계 {base['p10']:+.1%} · 중앙값 {base['median']:+.1%} · 상위 10% 경계 {base['p90']:+.1%}")
        print(f"평균 {base['mean']:+.1%} · 하락 빈도 {base['down_rate']:.1%}")
        return

    if args.cmd == "timing":
        from whale import timing
        _print_timing(timing.signal())
        return

    if args.cmd == "track":
        _print_track(not args.no_cache)
        return

    cfg = _cfg(args)
    use_cache = not args.no_cache
    from whale import report

    if args.cmd == "scan":
        from whale import ai_analyst
        from whale.outlook import market_outlook
        from whale.scanner import scan
        tickers = load_universe(args.universe, cfg)
        print(f"유니버스 {args.universe}: {len(tickers)}종목")
        picks, stats = scan(tickers, cfg, use_cache=use_cache)
        print("필터 통계:", {k: v for k, v in stats.items() if k not in ("as_of", "market_breadth", "short")})
        print("  시장 전망 (과거 70~100년 비교)", flush=True)
        outlook = market_outlook()
        held = _holdings(cfg, use_cache)
        ai = {"market": None, "stocks": {}, "holdings": {}, "source": "none"}
        if not args.no_ai and (picks or (held and held["checks"])):
            ai = ai_analyst.review(picks, outlook, cfg.ai_top_n, held["checks"] if held else None,
                                   stats.get("short"), cfg.short_ai_n)
            if ai["source"] == "none":
                print("  [info] Claude 점검 생략: Claude Code CLI·ANTHROPIC_API_KEY 모두 없음 (data/ai/오늘날짜.json 결과 파일도 없음)")
        from whale.judgment import apply as judge
        picks = judge(picks, ai.get("stocks", {}) or {}, ai.get("rank"))       # 최종 순위 = 판단 점수(내 점수 > Claude), 같으면 움직임
        if not picks:
            print("조건을 만족하는 종목이 없습니다.")
        else:
            report.print_table(picks, f"바닥권 관심 종목, 크게 움직일 가능성 순 ({stats['as_of']} 종가 기준)", ai)
        if held:
            report.print_holdings(held, ai)
        from whale import timing, tracker
        tracker.save(picks, stats, ai)                       # 추천 기록 → 이후 `track` 으로 실제 성과 채점
        tracker.save_short(stats.get("short") or [], stats, ai)
        print("  시장 신호 (10개월선·12개월 모멘텀)", flush=True)
        try:
            tm = {"signal": timing.signal(), "backtest": timing.backtest()}
            _print_timing(tm["signal"])
        except RuntimeError as e:
            print(f"  [warn] 시장 신호 생략: {e}")
            tm = None
        try:
            track = tracker.summarize(tracker.evaluate(use_cache))
        except Exception as e:  # noqa: BLE001
            print(f"  [warn] 성과 추적 실패: {e}")
            track = None
        path = report.build_report(picks, stats, outlook, ai, args.universe, held, tm, track)
        print(f"\n리포트: {path}")

    elif args.cmd == "holdings":
        held = _holdings(cfg, use_cache)
        if held:
            report.print_holdings(held)

    elif args.cmd == "analyze":
        from whale.scanner import analyze
        for r in analyze([t.upper().replace(".", "-") for t in args.tickers], cfg, use_cache=use_cache):
            report.print_detail(r)



if __name__ == "__main__":
    main()
