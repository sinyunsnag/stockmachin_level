"""Claude 리서치 애널리스트: 정량 스크리너가 고른 종목을 뉴스·공시로 점검하고 시장을 종합한다.

역할 분담
  * 정량 모델(strategy.py) — 무엇을 살지 고른다 (백테스트 검증).
  * Claude — 정량 신호가 못 보는 '치명적 악재'(회계 문제, 파산·상장폐지 위험, 대규모 희석,
    핵심 사업 상실 등)를 걸러내고, 하락이 일시적인지 구조적인지 판단한다. 웹 검색으로 최근 공시·실적·
    가이던스·소송·경영진 변화를 조사한다. 백테스트로 검증할 수 없는 판단이므로 점수에는 넣지 않고
    '제외 필터 + 해설'로만 쓴다.

실행 조건
  * 1순위: Claude Code CLI(claude -p, 구독 로그인 사용, PATH 또는 VSCode 확장 내장 바이너리, CLAUDE_CLI 로 지정 가능).
  * 2순위: ANTHROPIC_API_KEY 가 있으면 API 로 조사한다.
  * 없으면 data/ai/YYYYMMDD.json 에 같은 형식의 결과가 있을 때 그것을 쓴다 (수동 작성/이전 실행 결과).
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

AI_DIR = Path(__file__).resolve().parent.parent / "data" / "ai"
MODEL = "claude-opus-5-5"

STOCK_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["매수 고려", "관망", "제외"]},
        "drop_cause": {"type": "string", "description": "고점 대비 하락의 주된 원인 (사실 기반)"},
        "drop_nature": {"type": "string", "enum": ["일시적", "구조적", "불분명"]},
        "fatal_risks": {"type": "array", "items": {"type": "string"}},
        "catalysts": {"type": "array", "items": {"type": "string"}},
        "early_signs": {"type": "array", "items": {"type": "string"}},
        "key_dates": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
        "news_tone": {"type": "integer", "description": "최근 30일 기사 논조 -2(매우 부정)~+2(매우 긍정)"},
        "crowd_tone": {"type": "integer", "description": "개인투자자 여론(레딧·X·StockTwits 등) -2~+2, 확인 불가면 0"},
        "tone_shift": {"type": "string", "enum": ["좋아지는 중", "변화 없음", "나빠지는 중"],
                       "description": "최근 2주 논조가 그 전보다 어떻게 바뀌었나"},
        "dilution": {"type": "string", "enum": ["최근 증자·발행 있음", "발행 등록만 있음", "없음", "확인 불가"],
                     "description": "최근 180일 유상증자·전환사채·S-3/424B 공시"},
        "reversal_catalyst": {"type": "string", "description": "분위기를 바꿀 만한 새 소식(신기술·대형 계약·업황 반전 등), 없으면 '없음'"},
        "priced_in": {"type": "string", "enum": ["아직 덜 반영", "이미 반영", "판단 불가"],
                      "description": "그 소식이 주가에 이미 반영됐는지"},
        "recovery_score": {"type": "integer", "description": "회복 가능성 1(매우 낮음)~5(매우 높음)"},
        "resolution_path": {"type": "string", "description": "하락 원인이 풀리는 경로 (무엇이 확인되면 반등하나)"},
        "resolution_timing": {"type": "string", "description": "그 경로가 확인될 시점 (날짜·이벤트, 모르면 '불명')"},
        "confidence": {"type": "string", "enum": ["높음", "보통", "낮음"]},
        "sources": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
            "required": ["title", "url"], "additionalProperties": False}},
    },
    "required": ["verdict", "drop_cause", "drop_nature", "fatal_risks", "catalysts", "early_signs",
                 "key_dates", "summary", "news_tone", "crowd_tone", "tone_shift", "dilution",
                 "reversal_catalyst", "priced_in", "recovery_score", "resolution_path", "resolution_timing",
                 "confidence", "sources"],
    "additionalProperties": False,
}

SHORT_SCHEMA = {
    "type": "object",
    "properties": {
        "short_score": {"type": "integer", "description": "향후 1~3개월 상승 가능성 1(매우 낮음)~5(매우 높음)"},
        "why_moving": {"type": "string", "description": "최근 주가가 움직인 이유 (사실 기반)"},
        "catalyst": {"type": "string", "description": "앞으로 1~3개월 주가를 올릴 수 있는 촉매, 없으면 '없음'"},
        "catalyst_date": {"type": "string", "description": "촉매 날짜·이벤트, 모르면 '불명'"},
        "priced_in": {"type": "string", "enum": ["아직 덜 반영", "이미 반영", "판단 불가"]},
        "risks": {"type": "array", "items": {"type": "string"}},
        "exit_plan": {"type": "string", "description": "언제 팔지 (목표·기간·무엇이 틀리면 정리)"},
        "news_tone": {"type": "integer", "description": "최근 30일 기사 논조 -2~+2"},
        "crowd_tone": {"type": "integer", "description": "개인투자자 여론 -2~+2, 확인 불가면 0"},
        "summary": {"type": "string"},
        "confidence": {"type": "string", "enum": ["높음", "보통", "낮음"]},
        "sources": STOCK_SCHEMA["properties"]["sources"],
    },
    "required": ["short_score", "why_moving", "catalyst", "catalyst_date", "priced_in", "risks", "exit_plan",
                 "news_tone", "crowd_tone", "summary", "confidence", "sources"],
    "additionalProperties": False,
}

_RANK_ITEM = {"type": "object", "properties": {
    "ticker": {"type": "string"}, "score": {"type": "integer"}, "reason": {"type": "string"}},
    "required": ["ticker", "score", "reason"], "additionalProperties": False}
RANK_SCHEMA = {
    "type": "object",
    "properties": {"bottom": {"type": "array", "items": _RANK_ITEM}, "short": {"type": "array", "items": _RANK_ITEM},
                   "best_ideas": {"type": "string", "description": "전체 후보 중 지금 가장 좋은 1~3개와 이유"}},
    "required": ["bottom", "short", "best_ideas"], "additionalProperties": False,
}

HOLD_SCHEMA = json.loads(json.dumps(STOCK_SCHEMA))
HOLD_SCHEMA["properties"]["verdict"] = {"type": "string", "enum": ["보유 유지", "비중 축소", "매도 검토"]}

MARKET_SCHEMA = {
    "type": "object",
    "properties": {
        "stance": {"type": "string", "enum": ["비중 확대", "중립", "비중 축소"]},
        "market_view": {"type": "string"},
        "key_risks": {"type": "array", "items": {"type": "string"}},
        "key_events": {"type": "array", "items": {
            "type": "object",
            "properties": {"date": {"type": "string"}, "event": {"type": "string"}, "why": {"type": "string"}},
            "required": ["date", "event", "why"], "additionalProperties": False}},
        "sector_notes": {"type": "array", "items": {
            "type": "object",
            "properties": {"sector": {"type": "string"}, "view": {"type": "string", "enum": ["긍정", "중립", "부정"]},
                           "reason": {"type": "string"}},
            "required": ["sector", "view", "reason"], "additionalProperties": False}},
        "portfolio_advice": {"type": "array", "items": {"type": "string"}},
        "sources": STOCK_SCHEMA["properties"]["sources"],
    },
    "required": ["stance", "market_view", "key_risks", "key_events", "sector_notes", "portfolio_advice", "sources"],
    "additionalProperties": False,
}

SYSTEM = """당신은 미국 주식 리서치 애널리스트입니다. 한국 개인투자자를 위해 한국어로 답합니다.

정량 스크리너가 '52주 고점 대비 크게 하락했지만 거래량 흐름상 기관 매집 흔적이 있는 종목'을 골랐습니다.
스크리너는 백테스트로 검증됐지만 뉴스와 공시는 보지 못합니다. 당신의 역할은 그 빈틈을 메우는 것입니다.

조사 원칙
- 웹 검색으로 최근 90일의 실적 발표, 가이던스, SEC 공시(8-K, 13D, S-3/유상증자, 10-Q 경고 문구), 소송·규제,
  경영진 교체, M&A, 주요 고객·계약 변화를 확인하세요. 회사 IR, SEC, 주요 언론을 우선합니다.
- 하락 원인이 일시적(업황·시장 전체·일회성)인지 구조적(경쟁력 상실·회계 문제·파산 위험·대규모 희석)인지 판단하세요.
- '제외'는 치명적 악재가 사실로 확인될 때만 고르세요. 단순히 실적이 부진하거나 주가가 약한 것은 바닥권 종목의
  전제이므로 제외 사유가 아닙니다. 확인되지 않은 소문은 근거로 쓰지 마세요.
- early_signs 에는 아직 크게 기사화되지 않았지만 방향을 바꿀 수 있는 징후(내부자 매수, 행동주의 지분, 가이던스
  상향, 신규 대형 계약, 공매도 급변 등)를 사실 위주로 적으세요. 없으면 빈 배열로 두세요.
- 확인하지 못한 내용은 지어내지 말고 '확인 불가'라고 쓰세요. 모든 핵심 주장에는 sources 에 출처 URL 을 남기세요.
- 최종 답변은 지정된 JSON 형식 하나만 출력하세요."""


def _claude_cli() -> str | None:
    """Claude Code CLI 경로. PATH → VSCode 확장 내장 바이너리(최신 버전) 순으로 찾는다."""
    import os
    import shutil
    if os.environ.get("CLAUDE_CLI"):
        return os.environ["CLAUDE_CLI"]
    found = shutil.which("claude")
    if found:
        return found
    ext = Path.home() / ".vscode" / "extensions"
    cands = sorted(ext.glob("anthropic.claude-code-*/resources/native-binary/claude*"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return str(cands[0]) if cands else None


def _ask_cli(exe: str, prompt: str, schema: dict, max_searches: int = 8, *,
             system: str = SYSTEM, timeout: int = 900) -> dict | None:
    """Claude Code 비대화형(-p) 호출. 구독 로그인으로 실행되며 웹 검색·페이지 읽기만 허용한다."""
    import subprocess
    import tempfile
    cmd = [exe, "-p", "--output-format", "json", "--model", MODEL,
           "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch",
           "--no-session-persistence", "--strict-mcp-config",
           "--append-system-prompt", system + f"\n- 웹 검색은 최대 {max_searches}회 정도로 핵심만 확인하세요.",
           "--json-schema", json.dumps(schema, ensure_ascii=False)]
    try:
        out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                             cwd=tempfile.gettempdir(), timeout=timeout)
        res = json.loads(out.stdout)
    except subprocess.TimeoutExpired:
        print(f"    Claude CLI 응답 시간 초과 ({timeout}초)", flush=True)
        return None
    except Exception as e:  # noqa: BLE001
        print(f"    Claude CLI 실패: {e}", flush=True)
        return None
    if res.get("is_error"):
        print(f"    Claude CLI 오류: {str(res.get('result'))[:200]}", flush=True)
        return None
    return res.get("structured_output") or _extract_json(res.get("result") or "")


def _client():
    try:
        import anthropic
        c = anthropic.Anthropic()
        if not (c.api_key or getattr(c, "auth_token", None)):
            return None
        return c
    except Exception:  # noqa: BLE001
        return None


def _extract_json(text: str) -> dict | None:
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:  # noqa: BLE001
                return None
    return None


def _ask(client, prompt: str, schema: dict, max_searches: int = 8, *, system: str = SYSTEM) -> dict | None:
    """웹 검색을 쓰는 1회 질의. 서버 도구가 반복 한도에 걸리면(pause_turn) 이어서 진행한다."""
    import anthropic

    base = dict(
        model=MODEL, max_tokens=16000, system=system,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",   # 정책상 거절 시 서버가 대체 모델로 재시도
        tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}],
    )
    for use_format in (True, False):   # 구조화 출력이 검색 도구와 함께 거부되면 프롬프트 지시 방식으로 재시도
        content = prompt if use_format else (
            prompt + "\n\n최종 답변은 아래 JSON 스키마에 맞는 JSON 객체 하나만 출력하세요:\n"
            + json.dumps(schema, ensure_ascii=False))
        output_config = {"effort": "high"}
        if use_format:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        msgs = [{"role": "user", "content": content}]
        try:
            for _ in range(6):
                resp = client.beta.messages.create(**base, messages=msgs, output_config=output_config)
                if resp.stop_reason == "pause_turn":          # 검색 반복 한도 → 이어서 진행
                    msgs.append({"role": "assistant", "content": resp.content})
                    continue
                if resp.stop_reason == "refusal":
                    return None
                return _extract_json("".join(b.text for b in resp.content if b.type == "text"))
        except anthropic.BadRequestError:
            if not use_format:
                raise
    return None


def research(prompt: str, schema: dict, *, system: str, cli_timeout: int = 900) -> dict | None:
    """기존 Claude 조회 도구로 별도의 리서치 질문을 실행한다."""
    exe = _claude_cli()
    if exe:
        return _ask_cli(exe, prompt, schema, system=system, timeout=cli_timeout)
    client = _client()
    if client is None:
        return None

    import anthropic

    try:
        return _ask(client, prompt, schema, system=system)
    except anthropic.APIError:
        return None


def _stock_prompt(r: dict, today: str) -> str:
    m = r["metrics"]
    facts = {
        "종목": f"{r['name']} ({r['ticker']})", "섹터/업종": f"{r['sector_ko']} / {r['industry_ko']}",
        "가격": round(m["price"], 2), "52주 범위": [round(m["l52"], 2), round(m["h52"], 2)],
        "고점 대비": f"{-m['drawdown']:.0%}", "셋업": m["setup"],
        "정량 점수(100)": r["score"], "매집·바닥 근거": r["reasons"],
        "정량 경고": r["warnings"], "선행 신호": r.get("early_pos", []) + r.get("early_neg", []),
    }
    return (f"오늘은 {today}입니다. 아래 종목을 점검해 주세요.\n\n"
            f"{json.dumps(facts, ensure_ascii=False, indent=1)}\n\n"
            "1) 고점 대비 하락의 원인과 성격(일시적/구조적), 2) 치명적 악재 여부, 3) 향후 3~6개월 촉매와 일정, "
            "4) 아직 기사화가 덜 된 선행 징후를 조사해 판정해 주세요.\n"
            "5) 뉴스·여론: 최근 30일 기사 논조와 개인투자자 커뮤니티(레딧·X·StockTwits 등) 여론을 각각 -2~+2로 매기고, "
            "최근 2주 논조가 좋아지는지 나빠지는지 판단하세요. 6) 최근 180일 유상증자·전환사채·S-3/424B 발행 공시가 있는지 "
            "SEC EDGAR 에서 확인하세요. 7) 분위기를 바꿀 만한 새 소식(신기술, 대형 계약, 업황 반전 등)이 있으면 적고, "
            "그것이 주가에 이미 반영됐는지 판단하세요. 여론 점수는 사실 확인 없이 분위기만 기록하는 값입니다.\n"
            "8) 최종 판단: 하락 원인이 해결 가능한 문제인지(업황·일회성·자금조달·소송 등) 구조적 문제인지(경쟁력 상실·"
            "회계·사업 축소) 따져, 무엇이 확인되면 반등하는지(resolution_path)와 그 시점(resolution_timing)을 적고 "
            "향후 6~12개월 회복 가능성을 1~5점으로 매기세요. 5점은 '해결 경로가 분명하고 아직 덜 반영됨', "
            "1점은 '구조적 문제이거나 망할 위험'입니다. 주가가 이미 많이 빠졌다는 사실만으로 점수를 올리지 마세요.")


def _short_prompt(s: dict, today: str) -> str:
    facts = {
        "종목": f"{s['name']} ({s['ticker']})", "섹터/업종": f"{s['sector_ko']} / {s['industry_ko']}",
        "가격": round(s["price"], 2), "최근 5일": f"{s['ret5']:+.1%}", "최근 1개월": f"{s['ret21']:+.1%}",
        "52주 고점 대비": f"{s['hi52']:+.0%}",
        "잔차 모멘텀 순위": f"{s['resid_rank']}/{s['universe_n']}" if s.get("resid_rank") else "-",
        "최근 10일 거래량 급등": s["jump"] or "없음",
        "증권사 최근 90일": s.get("analyst") or "-",
    }
    return (f"오늘은 {today}입니다. 아래 종목이 앞으로 1~3개월 안에 오를 만한지 판단해 주세요. "
            "바닥권 여부와 무관하게 단기 관점입니다.\n\n"
            f"{json.dumps(facts, ensure_ascii=False, indent=1)}\n\n"
            "1) 최근 주가가 움직인 이유, 2) 앞으로 1~3개월 촉매와 날짜(실적, 제품 출시, 규제 결정, 계약, 지수 편입, "
            "업황 변화 등), 3) 그 촉매가 이미 주가에 반영됐는지, 4) 위험 요인, 5) 언제 팔지를 조사하세요. "
            "기사 논조와 개인투자자 여론을 각각 -2~+2로 매기세요. 마지막으로 향후 1~3개월 상승 가능성을 1~5점으로 "
            "매기세요. 5점은 '분명한 촉매가 가까이 있고 아직 덜 반영됨', 1점은 '이미 다 반영됐거나 악재 위험이 큼'입니다. "
            "이미 많이 올랐다는 사실만으로 점수를 올리지 마세요.")


def _rank_prompt(stocks: dict, shorts: dict, market: dict | None, today: str) -> str:
    keep = ("verdict", "drop_nature", "fatal_risks", "catalysts", "resolution_path", "resolution_timing",
            "priced_in", "dilution", "news_tone", "summary", "confidence")
    b = {t: {k: v.get(k) for k in keep if k in v} for t, v in stocks.items()}
    keep_s = ("why_moving", "catalyst", "catalyst_date", "priced_in", "risks", "summary", "confidence")
    s = {t: {k: v.get(k) for k in keep_s if k in v} for t, v in shorts.items()}
    mk = {k: market.get(k) for k in ("stance", "market_view")} if market else None
    return (f"오늘은 {today}입니다. 아래는 개별 조사가 끝난 후보들입니다. 새로 검색하지 말고 이 자료만으로 "
            "후보끼리 서로 비교해 점수를 다시 매기세요.\n\n"
            f"[시장] {json.dumps(mk, ensure_ascii=False)}\n"
            f"[바닥권 후보: 6~12개월 회복 가능성] {json.dumps(b, ensure_ascii=False)}\n"
            f"[단기 후보: 1~3개월 상승 가능성] {json.dumps(s, ensure_ascii=False)}\n\n"
            "규칙:\n"
            "- 각 목록 안에서 상대 비교로 1~5점을 주세요. 목록마다 가장 좋은 종목은 4점 이상, 가장 나쁜 종목은 2점 이하로 "
            "하고, 3점은 목록의 절반을 넘지 않게 하세요.\n"
            "- 회계 재작성·감사 문제, 상장 유지 기준 위반, 파산·유동성 위험, 확인된 대규모 희석이 있으면 최대 2점입니다.\n"
            "- 해결 경로와 시점이 분명하고 아직 덜 반영된 종목일수록 높게, 이미 반영됐거나 촉매가 불명확할수록 낮게 주세요.\n"
            "- 같은 업황에 묶인 종목(예: 정유주 여러 개)은 그중 가장 나은 하나만 높게 주세요.\n"
            "- reason 에는 다른 후보와 비교해 왜 그 점수인지 한두 문장으로 쓰세요.")


def _hold_prompt(h: dict, today: str) -> str:
    r = h.get("analysis") or {}
    m = r.get("metrics", {})
    facts = {
        "종목": f"{h['name']} ({h['ticker']})", "섹터": r.get("sector_ko", "-"),
        "평균 매입가": round(h["avg"], 2), "현재가": round(h["price"], 2), "평가 손익률": f"{h['pnl_pct']:+.1%}",
        "포트폴리오 비중": f"{h['weight']:.0%}",
        "52주 범위": [round(m["l52"], 2), round(m["h52"], 2)] if m.get("l52") else "-",
        "고래 매집 점수(40)": round(r["whale"], 1) if "whale" in r else "-",
        "정량 점검 결과": h["flags"] or ["특이사항 없음"],
    }
    return (f"오늘은 {today}입니다. 아래는 제가 **이미 보유 중인** 종목입니다. 계속 들고 갈지 점검해 주세요.\n\n"
            f"{json.dumps(facts, ensure_ascii=False, indent=1)}\n\n"
            "1) 최근 90일 주가 움직임의 원인(일시적/구조적), 2) 보유 논리를 깨는 치명적 악재 여부, 3) 향후 3~6개월 촉매·일정, "
            "4) 아직 기사화가 덜 된 선행 징후를 조사해 판정해 주세요. 판정 기준: '매도 검토'는 보유 논리를 깨는 악재가 "
            "사실로 확인될 때만, '비중 축소'는 위험이 커졌거나 비중이 과도할 때, 그 외는 '보유 유지'. "
            "매입가는 판단 근거가 아닙니다(손실 중이라는 이유만으로 매도 권고하지 마세요). "
            "drop_cause 에는 최근 주가 움직임의 원인을 적으세요.")


def _market_prompt(outlook: dict, picks: list[dict], today: str) -> str:
    t = outlook["table"]
    rows = [f"- {k}: 현재 {v['현재값']:.3g} (역사적 백분위 {v['역사적백분위']:.0%}) → 같은 수준일 때 이후 12개월 "
            f"{v['이후12개월평균']:+.1%}, 하락 빈도 {v['하락확률']:.0%}" for k, v in t.iterrows()]
    sectors = sorted({p["sector_ko"] for p in picks})
    return (f"오늘은 {today}입니다. 미국 주식시장과 섹터 전망을 종합해 주세요.\n\n"
            "[유사 시장 국면의 과거 성과. 지표별 역사적 분위의 집계]\n"
            + "\n".join(rows) +
            f"\n6개 지표를 동일 가중한 역사적 12개월 수익률 {outlook['avg_ret']:+.1%}, 하락 빈도 {outlook['avg_down']:.0%} "
            f"(역사적 평균 {outlook['base_ret']:+.1%} / {outlook['base_down']:.0%})\n\n"
            f"[추천 종목이 속한 섹터] {', '.join(sectors)}\n"
            f"[추천 종목] {', '.join(p['name'] + '(' + p['ticker'] + ')' for p in picks)}\n\n"
            "web_search 로 최신 연준·물가·고용·실적·정책 뉴스를 확인하고, 위 정량 지표와 함께 향후 1~3개월 시장 판단, "
            "핵심 위험, 주요 일정(날짜 포함), 추천 종목 섹터별 전망, 그리고 이 추천 목록으로 포트폴리오를 짤 때의 조언"
            "(섹터 쏠림, 비중, 매수 시점)을 주세요. 정량 지표와 뉴스가 엇갈리면 그 사실을 분명히 적으세요.")


def review(picks: list[dict], outlook: dict, top_n: int = 8, holdings: list[dict] | None = None,
           shorts: list[dict] | None = None, short_n: int = 6) -> dict:
    """{"market": {...}|None, "stocks": {ticker: {...}}, "holdings": {ticker: {...}}, "source": "cli"|"api"|"file"|"none"}"""
    today = f"{date.today():%Y-%m-%d}"
    path = AI_DIR / f"{date.today():%Y%m%d}.json"
    cached = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"market": None, "stocks": {}}
    cached.setdefault("holdings", {})
    cached.setdefault("short", {})
    holdings = holdings or []
    shorts = shorts or []

    # 1순위: Claude Code CLI(구독 로그인), 2순위: ANTHROPIC_API_KEY
    exe, client = _claude_cli(), None
    if exe:
        ask, src = (lambda prompt, schema, n=8: _ask_cli(exe, prompt, schema, n)), "cli"
    else:
        client = _client()
        if client is None:
            src = "file" if (cached.get("market") or cached.get("stocks") or cached.get("holdings")
                             or cached.get("short")) else "none"
            return {**cached, "source": src}
        ask, src = (lambda prompt, schema, n=8: _ask(client, prompt, schema, n)), "api"

    from concurrent.futures import ThreadPoolExecutor
    AI_DIR.mkdir(parents=True, exist_ok=True)
    save = lambda: path.write_text(json.dumps(cached, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    todo = [p for p in picks[:top_n] if p["ticker"] not in cached["stocks"]]
    print(f"  Claude 종목 점검({src}): {len(todo)}종목 (캐시 {len(picks[:top_n]) - len(todo)})", flush=True)
    with ThreadPoolExecutor(3) as ex:
        for p, res in zip(todo, ex.map(lambda p: ask(_stock_prompt(p, today), STOCK_SCHEMA), todo)):
            print(f"    {p['ticker']}: {res['verdict'] if res else '실패'}", flush=True)
            if res:
                cached["stocks"][p["ticker"]] = res
                save()   # 중간에 끊겨도 완료분은 남긴다
        short_todo = [s for s in shorts[:short_n] if s["ticker"] not in cached["short"]]
        if short_todo:
            print(f"  Claude 단기 상승 판단: {len(short_todo)}종목", flush=True)
        for s, res in zip(short_todo, ex.map(lambda s: ask(_short_prompt(s, today), SHORT_SCHEMA), short_todo)):
            print(f"    {s['ticker']}: {str(res['short_score']) + '점' if res else '실패'}", flush=True)
            if res:
                cached["short"][s["ticker"]] = res
                save()
        hold_todo = [h for h in holdings if h["ticker"] not in cached["holdings"]]
        if hold_todo:
            print(f"  Claude 보유 종목 점검: {len(hold_todo)}종목", flush=True)
        for h, res in zip(hold_todo, ex.map(lambda h: ask(_hold_prompt(h, today), HOLD_SCHEMA), hold_todo)):
            print(f"    {h['ticker']}: {res['verdict'] if res else '실패'}", flush=True)
            if res:
                cached["holdings"][h["ticker"]] = res
                save()
    stocks_now = {p["ticker"]: cached["stocks"][p["ticker"]] for p in picks[:top_n] if p["ticker"] in cached["stocks"]}
    shorts_now = {s["ticker"]: cached["short"][s["ticker"]] for s in shorts[:short_n] if s["ticker"] in cached["short"]}
    key = sorted(stocks_now) + ["|"] + sorted(shorts_now)
    if (stocks_now or shorts_now) and (cached.get("rank") or {}).get("key") != key:
        print("  Claude 후보 비교 순위 (상대 평가)", flush=True)
        rk = ask(_rank_prompt(stocks_now, shorts_now, cached.get("market"), today), RANK_SCHEMA, 1)
        if rk:
            cached["rank"] = {"key": key, "best_ideas": rk.get("best_ideas", ""),
                              "bottom": {x["ticker"]: x for x in rk.get("bottom", [])},
                              "short": {x["ticker"]: x for x in rk.get("short", [])}}
            save()
    if not cached.get("market") and picks:
        print("  Claude 시장 종합", flush=True)
        cached["market"] = ask(_market_prompt(outlook, picks, today), MARKET_SCHEMA, 10)
    save()
    return {**cached, "source": src}
