"""미국주식 가격 전망과 매수·매도 판단.

사용 예:
  python main.py forecast KLIC MXL          # 3개월 가격 시나리오와 매수 판단
  python main.py forecast KLIC --held       # 보유 중인 종목의 보유·매도 판단
  python main.py scan                       # 전체 분석 → reports/분석리포트_YYYYMMDD.docx
  python main.py scan --setup base          # 장기 바닥형만 (가장 안정적)
  python main.py scan --max-price 30        # $30 이하만
  python main.py scan --no-ai               # Claude 점검 생략
  python main.py analyze KLIC MXL           # 개별 종목 상세 (콘솔)
  python main.py holdings                   # 나무증권 보유 종목 점검 (콘솔, .env 필요)
  python main.py market                     # 12개월 시장 수익률 분포 (콘솔)
  python main.py backtest                   # 정량 전략 과거 성과 검증
"""
from __future__ import annotations

import argparse
import sys

from whale.config import StrategyConfig
from whale.universe import load_universe


def _cfg(a) -> StrategyConfig:
    cfg = StrategyConfig()
    for k in ("min_price", "max_price", "min_market_cap", "min_dollar_volume", "top_n", "setup", "ai_top_n"):
        v = getattr(a, k, None)
        if v is not None:
            setattr(cfg, k, v)
    return cfg


def _print_forecast(args) -> None:
    from whale.forecast import price_outlooks

    tickers = list(dict.fromkeys(t.strip().upper().replace(".", "-") for t in args.tickers))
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
            if outlook["method"] == "pe":
                formula = f"예상 EPS ${base['estimate']:.2f} × P/E {base['multiple']:.1f}배"
            else:
                formula = (f"(예상 매출 ${base['estimate']:,.1f}M × {base['multiple']:.1f}배 "
                           f"− 순부채 ${outlook['net_debt']:,.1f}M) ÷ 주식수 {outlook['shares']:,.1f}M")
            print(f"  기준 계산  {outlook['earnings_period']} · {formula}")
            print(f"  기준 가정  {base['reason']}")
            for source in outlook["references"]:
                print(f"  {source['published']} · {source['fact']}")
                print(f"    {source['title']} {source['url']}")
        for event in outlook.get("events", []):
            when = event["date"] or "일정 미확정"
            print(f"  이벤트  {when} · {event['impact']}")
            print(f"    {event['source']['title']} {event['source']['url']}")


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


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="미국주식 3개월 가격 전망과 매수·매도 판단")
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
    common(s)

    a = sub.add_parser("analyze", help="개별 종목 상세 분석 (콘솔)")
    a.add_argument("tickers", nargs="+")
    common(a)

    f = sub.add_parser("forecast", help="최신 실적·공시로 3개월 가격 범위와 매수·매도 판단")
    f.add_argument("tickers", nargs="+")
    f.add_argument("--held", action="store_true", help="입력한 종목을 보유 중인 것으로 평가")
    f.add_argument("--no-cache", action="store_true", help="기준 종가를 새로 조회")

    h = sub.add_parser("holdings", help="나무증권 보유 종목 점검 (콘솔, 조회 전용)")
    common(h)

    sub.add_parser("market", help="12개월 미국시장 총수익률의 역사적 분포")

    b = sub.add_parser("backtest", help="정량 점수 백테스트")
    b.add_argument("--universe", default="sp1500")
    b.add_argument("--period", default="3y")
    b.add_argument("--top", type=int, default=10)
    b.add_argument("--step", type=int, default=10, help="리밸런싱 간격(거래일)")
    b.add_argument("--min-score", type=float, default=40.0, help="원점수(80점 만점) 최소치")
    common(b)

    args = p.parse_args()
    if args.cmd == "forecast":
        _print_forecast(args)
        return

    if args.cmd == "market":
        from whale.outlook import market_baseline, market_return_history

        base = market_baseline(market_return_history()["fwd12"])
        print(f"12개월 미국시장 총수익률 기준 분포 ({base['count']:,}개월 표본)")
        print(f"하위 10% 경계 {base['p10']:+.1%} · 중앙값 {base['median']:+.1%} · 상위 10% 경계 {base['p90']:+.1%}")
        print(f"평균 {base['mean']:+.1%} · 하락 빈도 {base['down_rate']:.1%}")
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
        print("필터 통계:", {k: v for k, v in stats.items() if k not in ("as_of", "market_breadth")})
        print("  시장 전망 (과거 70~100년 비교)", flush=True)
        outlook = market_outlook()
        held = _holdings(cfg, use_cache)
        ai = {"market": None, "stocks": {}, "holdings": {}, "source": "none"}
        if not args.no_ai and (picks or (held and held["checks"])):
            ai = ai_analyst.review(picks, outlook, cfg.ai_top_n, held["checks"] if held else None)
            if ai["source"] == "none":
                print("  [info] Claude 점검 생략: Claude Code CLI·ANTHROPIC_API_KEY 모두 없음 (data/ai/오늘날짜.json 결과 파일도 없음)")
        if not picks:
            print("조건을 만족하는 종목이 없습니다.")
        else:
            report.print_table(picks, f"바닥권 고래 매집 추천 ({stats['as_of']} 종가 기준)", ai)
        if held:
            report.print_holdings(held, ai)
        path = report.build_report(picks, stats, outlook, ai, args.universe, held)
        print(f"\n리포트: {path}")

    elif args.cmd == "holdings":
        held = _holdings(cfg, use_cache)
        if held:
            report.print_holdings(held)

    elif args.cmd == "analyze":
        from whale.scanner import analyze
        for r in analyze([t.upper().replace(".", "-") for t in args.tickers], cfg, use_cache=use_cache):
            report.print_detail(r)

    elif args.cmd == "backtest":
        from whale.backtest import run_backtest
        from whale.data import download
        tickers = load_universe(args.universe, cfg)
        print(f"유니버스 {args.universe}: {len(tickers)}종목, 기간 {args.period}")
        data = download(tickers, period=args.period, use_cache=use_cache)
        res = run_backtest(data, cfg, step=args.step, top=args.top, min_score=args.min_score)
        print(f"\n평가 {res['start']} ~ {res['end']} ({res['n_dates']}회, {res['n_tickers']}종목)")
        sm = res["summary"].copy()
        for c in ("mean", "median", "win_rate", "p10"):
            sm[c] = sm[c].map(lambda x, c=c: f"{x:.1%}" if c == "win_rate" else f"{x:+.2%}", na_action="ignore")
        sm["spy_excess"] = sm["spy_excess"].map(lambda x: f"{x * 100:+.2f}%p", na_action="ignore")
        print(sm.to_string(index=False))
        print("\n다음 거래일 시가 진입 기준. observed는 진입·종료 시세가 모두 있는 신호 수입니다.")
        print("현재 상장 종목 기준이라 생존 편향이 있습니다.")


if __name__ == "__main__":
    main()
