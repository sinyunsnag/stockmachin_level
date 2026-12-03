"""출력: 콘솔 요약 + 최종 Word 리포트 1개 (reports/분석리포트_YYYYMMDD.docx, 같은 날 재실행 시 덮어씀)."""
from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from rich.console import Console
from rich.table import Table

from .scenarios import HOLDS, MIN_SAMPLES, MIN_SIGNAL_DATES

REPORT_DIR = Path(__file__).resolve().parent.parent / "reports"
console = Console()
FONT = "Malgun Gothic"
NAVY, BLUE, GRAY, RED, GREEN = "1F3864", "2F5496", "595959", "C00000", "2E7D32"
FILL_HEAD, FILL_GOOD, FILL_BAD, FILL_WARN = "D9E2F3", "E2EFDA", "FBE5E5", "FFF2CC"
VERDICT_FILL = {"매수 고려": FILL_GOOD, "관망": FILL_WARN, "제외": FILL_BAD}


def _pct(x, d=0):
    return "-" if x is None or not np.isfinite(x) else f"{x:+.{d}%}"


def _scenario_cells(sample: dict | None) -> tuple:
    if not sample:
        return "표본 부족", "0건"
    match = "유형·등급 일치" if sample["same_grade"] else "유형만 일치"
    context = [f"{sample['count']:,}건 · 신호일 {sample['n_dates']}일",
               (f"{sample['start']:%y.%m.%d}~{sample['end']:%y.%m.%d}", GRAY)]
    if "median" not in sample:
        return ["표본 부족", (match, GRAY)], context
    returns = " / ".join(_pct(sample[key], 1) for key in ("p10", "median", "p90"))
    return [returns, (match, GRAY)], [f"{sample['beat_spy']:.0%}", *context]


# ═════════════════════════════ 콘솔 ═════════════════════════════
def print_table(rows: list[dict], title: str, ai: dict | None = None) -> None:
    stocks = (ai or {}).get("stocks", {})
    tb = Table(title=title)
    for c, j in [("#", "right"), ("종목", "left"), ("섹터 / 업종", "left"), ("움직임", "center"), ("가격", "right"),
                 ("고점대비", "right"), ("+50% 목표", "right"), ("목표가90일", "center"), ("최근 급등", "center"), ("AI 판정", "center")]:
        tb.add_column(c, justify=j)
    for n, r in enumerate(rows, 1):
        m, p = r["metrics"], r["plan"]
        jump = f"{r['jump']['date'][5:]} {r['jump']['ret']:+.0%}" if r.get("jump") else "-"
        tb.add_row(str(n), f"{r['name'][:22]}\n[dim]{r['ticker']}[/dim]", f"{r['sector_ko']}\n[dim]{r['industry_ko'][:16]}[/dim]",
                   r.get("move_band", "-"), f"{m['price']:.2f}", f"{-m['drawdown']:.0%}", f"{p['target50']:.2f}",
                   analyst_label(r.get("analyst")), jump,
                   stocks.get(r["ticker"], {}).get("verdict", "-"))
    console.print(tb)


HOLD_FILL = {"보유 유지": FILL_GOOD, "비중 축소": FILL_WARN, "매도 검토": FILL_BAD}


def print_holdings(held: dict, ai: dict | None = None) -> None:
    revs = (ai or {}).get("holdings", {})
    tb = Table(title=f"보유 종목 점검 (계좌 {', '.join(held['accounts']) or '-'}, 평가액 ${held['total']:,.0f})")
    for c, j in [("종목", "left"), ("비중", "right"), ("평단", "right"), ("현재가", "right"), ("손익", "right"),
                 ("고래", "right"), ("상태", "center"), ("Claude", "center"), ("점검 사항", "left")]:
        tb.add_column(c, justify=j, min_width=34 if c == "점검 사항" else None, no_wrap=c in ("상태", "손익"))
    for h in held["checks"]:
        r = h["analysis"] or {}
        st = "[red]점검 필요[/red]" if h["flags"] else "[green]유지[/green]"
        tb.add_row(f"{h['name'][:20]}\n[dim]{h['ticker']}[/dim]", f"{h['weight']:.0%}", f"{h['avg']:.2f}",
                   f"{h['price']:.2f}", f"{h['pnl_pct']:+.1%}", f"{r['whale']:.0f}/40" if "whale" in r else "-",
                   st, revs.get(h["ticker"], {}).get("verdict", "-"), "\n".join(h["flags"]) or "-")
    console.print(tb)


def print_detail(r: dict) -> None:
    if "error" in r:
        console.print(f"[red]{r['ticker']}: {r['error']}[/red]")
        return
    m, p = r["metrics"], r["plan"]
    console.print(f"[bold]{r['name']} ({r['ticker']})[/bold]  {r['sector_ko']} › {r['industry_ko']}  "
                  f"[{m['setup']}]  등급 {r['grade']}  점수 {r['score']:.1f}/100")
    if not r["passed"]:
        console.print(f"  [yellow]※ 스캔 필터 미통과: {r['fail_reason']}[/yellow]")
    for s in r["reasons"]:
        console.print(f"  [green]+[/green] {s}")
    for s in r["early_pos"]:
        console.print(f"  [cyan]▲[/cyan] {s}")
    for s in r["warnings"] + r["early_neg"]:
        console.print(f"  [red]![/red] {s}")
    console.print(f"  ▶ {p['entry_type']}: {p['entry']:.2f} | 손절 {p['stop']:.2f} ({-p['risk_pct']:.1%}) | "
                  f"목표 {p['target1']:.2f} / {p['target2']:.2f}\n")


# ═════════════════════════════ Word 도우미 ═════════════════════════════
def _font(run, size=None, bold=None, color=None, italic=None):
    run.font.name = FONT
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def _shade(cell, fill):
    tcPr = cell._element.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def _repeat_header(row):
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trPr.append(el)


def _no_split(row):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))


class Doc:
    def __init__(self):
        self.d = Document()
        sec = self.d.sections[0]
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(sec, side, Cm(1.9))
        self.width = sec.page_width - sec.left_margin - sec.right_margin
        st = self.d.styles["Normal"]
        st.font.name, st.font.size = FONT, Pt(10.5)
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
        st.paragraph_format.space_after = Pt(4)
        st.paragraph_format.line_spacing = 1.25
        for lvl, size, color in ((1, 15, NAVY), (2, 12.5, BLUE), (3, 11, "000000")):
            hs = self.d.styles[f"Heading {lvl}"]
            hs.font.name, hs.font.size, hs.font.bold = FONT, Pt(size), True
            hs.font.color.rgb = RGBColor.from_string(color)
            hs.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
            hs.paragraph_format.space_before = Pt(14 if lvl == 1 else 10)
            hs.paragraph_format.space_after = Pt(6 if lvl == 1 else 4)
            hs.paragraph_format.keep_with_next = True
        # 바닥글 페이지 번호
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _font(fp.add_run("미국주식 시장 신호 · 관심 종목 리포트 · "), 8, color=GRAY)
        r = fp.add_run()
        for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
            if tag:
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), tag)
                r._r.append(fc)
            else:
                it = OxmlElement("w:instrText")
                it.set(qn("xml:space"), "preserve")
                it.text = text
                r._r.append(it)
        _font(r, 8, color=GRAY)

    def h(self, text, lvl):
        p = self.d.add_heading(level=lvl)
        _font(p.add_run(text))
        return p

    def p(self, *parts, size=None, align=None, after=None):
        """parts: str 또는 (text, {bold,color,italic,size})."""
        para = self.d.add_paragraph()
        if align:
            para.alignment = align
        if after is not None:
            para.paragraph_format.space_after = Pt(after)
        for part in parts:
            text, o = (part, {}) if isinstance(part, str) else part
            _font(para.add_run(text), o.get("size", size), o.get("bold"), o.get("color"), o.get("italic"))
        return para

    def bullet(self, *parts, label=None, label_color=None):
        para = self.d.add_paragraph(style="List Bullet")
        para.paragraph_format.space_after = Pt(2)
        if label:
            _font(para.add_run(label + "  "), bold=True, color=label_color)
        for part in parts:
            text, o = (part, {}) if isinstance(part, str) else part
            _font(para.add_run(text), o.get("size"), o.get("bold"), o.get("color"))
        return para

    def note(self, text):
        return self.p((text, {"size": 8.5, "color": GRAY, "italic": True}), after=8)

    def link(self, para, title, url):
        """하이퍼링크 run 추가."""
        part = self.d.part
        rid = part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                             is_external=True)
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("r:id"), rid)
        new = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        for tag, val in (("w:color", "0563C1"), ("w:u", "single"), ("w:sz", "17")):
            e = OxmlElement(tag)
            e.set(qn("w:val"), val)
            rpr.append(e)
        fonts = OxmlElement("w:rFonts")
        fonts.set(qn("w:ascii"), FONT)
        fonts.set(qn("w:eastAsia"), FONT)
        fonts.set(qn("w:hAnsi"), FONT)
        rpr.insert(0, fonts)
        new.append(rpr)
        t = OxmlElement("w:t")
        t.text = title
        new.append(t)
        hl.append(new)
        para._p.append(hl)

    def sources(self, items, limit=8):
        items = [s for s in (items or []) if s.get("url")][:limit]
        if not items:
            return
        para = self.p(("출처: ", {"size": 8.5, "color": GRAY}), after=6)
        for i, s in enumerate(items):
            if i:
                _font(para.add_run(" · "), 8.5, color=GRAY)
            self.link(para, (s.get("title") or s["url"])[:60], s["url"])

    def table(self, headers, rows, widths, aligns=None, size=8.5):
        """rows: 셀 값 = str | (str, fill) | [str, (sub, color)] 줄 목록."""
        total = sum(widths)
        t = self.d.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        cols = [int(self.width * w / total) for w in widths]

        def fill_cell(cell, value, i, head=False):
            cell.width = cols[i]
            fill = None
            if isinstance(value, tuple):
                value, fill = value
            lines = value if isinstance(value, list) else [value]
            para = cell.paragraphs[0]
            para.paragraph_format.space_after = Pt(0)
            para.paragraph_format.line_spacing = 1.1
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER if head else (aligns[i] if aligns else WD_ALIGN_PARAGRAPH.LEFT)
            for k, line in enumerate(lines):
                text, color = (line, None) if isinstance(line, str) else line
                if k:
                    para.add_run().add_break()
                _font(para.add_run(str(text)), size if k == 0 else size - 1, bold=head or None, color=color)
            if head:
                _shade(cell, FILL_HEAD)
            elif fill:
                _shade(cell, fill)

        for i, h in enumerate(headers):
            fill_cell(t.rows[0].cells[i], h, i, head=True)
        _repeat_header(t.rows[0])
        for r in rows:
            row = t.add_row()
            _no_split(row)
            for i, v in enumerate(r):
                fill_cell(row.cells[i], v, i)
        self.d.add_paragraph().paragraph_format.space_after = Pt(2)
        return t

    def page_break(self):
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def save(self, path):
        self.d.save(path)


# ═════════════════════════════ 리포트 본문 ═════════════════════════════
R, C, L = WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT


def _holdings_section(doc: "Doc", held: dict, revs: dict) -> None:
    doc.h("5. 내 보유 종목 점검 (나무증권, 조회 전용)", 1)
    doc.p(f"계좌 {', '.join(held['accounts']) or '-'} · 미국 주식 {len(held['checks'])}종목 · 평가액 "
          f"${held['total']:,.0f}. 추천 종목과 같은 검증 로직(거래량 매집·분산, 섹터 단독 급락, 이익 전망)으로 점검합니다.")
    for e in held.get("errors", []):
        doc.note(f"조회 오류: {e}")
    if not held["checks"]:
        doc.note("보유 중인 미국 주식이 없습니다.")
        return
    rows = []
    for h in held["checks"]:
        r = h["analysis"] or {}
        v = revs.get(h["ticker"], {}).get("verdict")
        rows.append([[h["name"][:28], (h["ticker"], GRAY)], h.get("sector_ko") or "-", f"{h['weight']:.0%}",
                     f"{h['avg']:.2f}", f"{h['price']:.2f}",
                     (f"{h['pnl_pct']:+.1%}", FILL_GOOD if h["pnl_pct"] > 0 else FILL_BAD),
                     f"{r['whale']:.0f}/40" if "whale" in r else "-",
                     ("점검 필요", FILL_BAD) if h["flags"] else ("유지", FILL_GOOD),
                     (v or "-", HOLD_FILL.get(v))])
    doc.table(["종목", "섹터", "비중", "평단", "현재가", "손익", "고래", "정량 점검", "Claude"], rows,
              [22, 11, 7, 9, 9, 9, 8, 12, 13], [L, L, R, R, R, R, R, C, C])
    doc.note("정량 점검 '점검 필요' 조건: 평단 대비 -15% 이하, 주도 섹터 안 단독 급락, 이익 전망 하향, "
             "거래량상 매도 우위(고래 12/40 미만이면서 고점 대비 -15% 이상), 단일 종목 비중 25% 이상. "
             "고래 점수는 0~40이며 높을수록 매집 우위입니다.")
    sec = Counter()
    for h in held["checks"]:
        sec[h.get("sector_ko") or "-"] += h["weight"]
    top_sec, w = sec.most_common(1)[0]
    if w >= 0.5 and len(held["checks"]) > 1:
        doc.bullet(f"{top_sec} 섹터 비중 {w:.0%} — 섹터 방향은 예측력이 낮으므로 분산 권장.",
                   label="쏠림 주의", label_color=RED)
    for h in held["checks"]:
        rev = revs.get(h["ticker"])
        if not h["flags"] and not rev:
            continue
        doc.h(f"{h['name']} ({h['ticker']}) — 평단 {h['avg']:.2f} → {h['price']:.2f} ({h['pnl_pct']:+.1%})", 3)
        for f in h["flags"]:
            doc.bullet(f, label="점검", label_color=RED)
        r = h["analysis"] or {}
        for s in r.get("reasons", [])[:3]:
            doc.bullet(s, label="정량 근거", label_color=GREEN)
        if rev:
            doc.p(("Claude 점검: ", {"bold": True}), (rev["verdict"], {"bold": True, "color": {
                "보유 유지": GREEN, "비중 축소": "BF8F00", "매도 검토": RED}.get(rev["verdict"])}),
                  f"  (확신도 {rev['confidence']}) — {rev['summary']}")
            doc.bullet(f"{rev['drop_cause']} [{rev['drop_nature']}]", label="최근 움직임")
            for s in rev.get("fatal_risks", []):
                doc.bullet(s, label="위험", label_color=RED)
            for s in rev.get("catalysts", []):
                doc.bullet(s, label="촉매", label_color=GREEN)
            if rev.get("key_dates"):
                doc.bullet(" · ".join(rev["key_dates"]), label="일정")
            doc.sources(rev.get("sources"), limit=4)
        if r.get("plan"):
            doc.note(f"기술적 손절선(20일 저점·2.5ATR 기준): {r['plan']['stop']:.2f}")


def _timing_section(doc: "Doc", t: dict) -> None:
    sig, bt = t["signal"], t["backtest"]
    doc.h("1. 시장 신호와 권장 행동", 1)
    color = {"상승 추세": GREEN, "경계": "BF8F00", "하락 추세": RED}[sig["stance"]]
    doc.p(("판단: ", {"bold": True, "size": 12}), (sig["stance"], {"bold": True, "size": 12, "color": color}),
          ("  →  " + sig["action"], {"bold": True, "size": 12}), after=4)
    doc.table(["신호", "월말 기준 (" + f"{sig['as_of']:%Y-%m-%d})", f"오늘 기준 ({sig['today']:%m-%d}, 미리보기)", "의미"], [
        ["10개월 평균선", (f"{'위' if sig['sma_ok'] else '아래'} ({sig['sma_gap']:+.1%})", FILL_GOOD if sig["sma_ok"] else FILL_BAD),
         f"{'위' if sig['gap_now'] > 0 else '아래'} ({sig['gap_now']:+.1%}, 평균선 {sig['sma_now']:.0f})", "추세 방향"],
        ["12개월 수익 vs 단기금리", (f"{sig['mom']:+.1%} vs {sig['rf12']:.1%}", FILL_GOOD if sig["mom_ok"] else FILL_BAD),
         f"{sig['mom_now']:+.1%}", "모멘텀"],
        ["S&P500 고점 대비", f"{-sig['drawdown']:.1%}", "", "현재 낙폭"],
    ], [24, 26, 30, 20], [L, R, R, L])
    if 0 < sig["gap_now"] < 0.02 or 0 < sig["sma_gap"] < 0.02:
        doc.bullet("지수가 10개월 평균선 바로 위에 있습니다. 이번 달 말에 아래로 내려가면 '경계'로 바뀝니다.",
                   label="근접 주의", label_color=RED)
    doc.bullet("두 신호가 모두 하락일 때만 현금으로 바꿉니다. 판단은 매월 마지막 거래일 종가로 하고 다음 거래일에 실행합니다.",
               label="규칙")
    if sig.get("bottom_state"):
        doc.bullet(ADVICE[sig["bottom_state"]], label=f"바닥권 종목 ({sig['bottom_state']})",
                   label_color=RED if sig["bottom_state"] == "상승 지속" else GREEN)
    doc.bullet("미국 상장 ETF를 사고팔면 해외주식 양도세(연 250만 원 초과 이익의 22%)가 매번 생깁니다. "
               "연금저축·IRP·ISA 계좌에서 국내 상장 S&P500 ETF로 하면 과세가 이연·감면됩니다.", label="세금")
    doc.h("100년 검증 결과: 연수익 / 최대 낙폭 (월간, 교체당 0.1% 비용)", 3)
    rows = []
    for r in bt["rules"]:
        rows.append([r["name"]] + [f"{p['cagr']:+.1%} / {p['mdd']:.0%}" for p in r["periods"]]
                    + [f"{r['switches']:.1f}회", f"{r['invested']:.0%}"])
    doc.table(["규칙", "1927~1975", "1976~2004", "2005~현재", "교체/년", "주식 보유 비율"], rows,
              [24, 18, 18, 18, 10, 12], [L, R, R, R, R, R], size=8)
    doc.table(["폭락", "시장", "규칙 (기본)"], [[c["name"], (f"{c['market']:+.0%}", FILL_BAD),
                                           (f"{c['rule']:+.0%}", FILL_GOOD if c["rule"] > c["market"] / 2 else FILL_WARN)]
                                          for c in bt["crashes"]], [40, 30, 30], [L, R, R])
    doc.note("하락을 미리 맞히는 규칙이 아니라, 하락 추세가 확인된 뒤 빠져서 깊은 손실을 피하는 규칙입니다. "
             "코로나처럼 한 달 안에 급락·급반등하면 효과가 없고, 반등 초기를 놓쳐 수익이 '그냥 보유'보다 낮은 해도 많습니다. "
             f"자료: Ken French 시장 수익률(1926~) + SPY, {bt['through']:%Y-%m}까지.")


def _short_section(doc: "Doc", shorts: list[dict], revs: dict, ranked: dict | None = None) -> None:
    if not shorts:
        return
    from .judgment import LABEL
    doc.h("4.7 단기 상승 후보 (바닥권과 무관, 1~3개월)", 2)
    doc.p("S&P1500 전체에서 지금 움직이는 종목(시장과 무관한 꾸준한 상승, 최근 뉴스성 급등, 증권사 목표가 상향)을 추리고, "
          "Claude 가 앞으로 1~3개월 촉매·반영 여부를 조사해 점수를 매깁니다. 추리기 기준은 20년 검증에서 단독 효과가 "
          "약했으므로 최종 판단은 점수와 근거로 하세요.")
    ranked = ranked or {}
    sc_of = lambda t: (ranked.get(t) or {}).get("score") or revs.get(t, {}).get("short_score")  # noqa: E731
    order = sorted(shorts, key=lambda x: -(sc_of(x["ticker"]) or 0))
    rows = []
    for n, x in enumerate(order, 1):
        rv = revs.get(x["ticker"], {})
        sc = sc_of(x["ticker"])
        a = x.get("analyst")
        rows.append([str(n), [x["name"], (x["ticker"], GRAY)], x["sector_ko"], f"{x['ret21']:+.0%}", f"{x['hi52']:+.0%}",
                     f"{x['resid_rank']}위" if x.get("resid_rank") else "-",
                     (f"{x['jump']['date'][5:]} {x['jump']['ret']:+.0%}", FILL_WARN) if x.get("jump") else "-",
                     analyst_label(a),
                     ((f"{sc} {LABEL.get(sc, '')}", FILL_GOOD if sc >= 4 else FILL_BAD if sc <= 2 else FILL_WARN) if sc else "-"),
                     [rv.get("catalyst", "-")[:40], (rv.get("catalyst_date", ""), GRAY)] if rv else "-"])
    doc.table(["#", "종목", "섹터", "1개월", "52주 고점 대비", "잔차 모멘텀", "최근 급등", "목표가 90일", "단기 점수", "촉매 (시점)"],
              rows, [4, 17, 9, 7, 8, 8, 9, 8, 9, 21], [C, L, L, R, R, C, C, C, C, L], size=7.5)
    for x in order:
        rv = revs.get(x["ticker"])
        if not rv:
            continue
        doc.h(f"{x['name']} ({x['ticker']}) — 단기 {sc_of(x['ticker'])}점 · {rv['priced_in']}", 3)
        if ranked.get(x["ticker"]):
            doc.bullet(ranked[x["ticker"]]["reason"], label="비교 평가", label_color=BLUE)
        doc.p(rv["summary"])
        doc.bullet(rv["why_moving"], label="최근 움직임")
        doc.bullet(f"{rv['catalyst']} ({rv['catalyst_date']})", label="촉매", label_color=GREEN)
        for r in rv.get("risks", []):
            doc.bullet(r, label="위험", label_color=RED)
        doc.bullet(rv["exit_plan"], label="매도 계획", label_color=BLUE)
        doc.sources(rv.get("sources"), limit=4)


def _track_block(doc: "Doc", track: dict | None) -> None:
    if not track or not track.get("n"):
        return
    doc.h("관심 종목 실제 성과 (지난 리포트 추적)", 3)
    if not track["groups"]:
        doc.note(f"기록 {track['n_dates']}일 · {track['n']}종목. 아직 20거래일이 지난 기록이 없어 채점 전입니다.")
        return
    doc.table(["구분", "보유", "건수", "평균", "중앙값", "승률", "같은 기간 SPY", "SPY 초과 비율"],
              [[g["label"], f"{g['hold']}일", str(g["n"]), (f"{g['mean']:+.1%}", FILL_GOOD if g["mean"] > g["spy"] else FILL_BAD),
                f"{g['median']:+.1%}", f"{g['win']:.0%}", f"{g['spy']:+.1%}", f"{g['beat']:.0%}"] for g in track["groups"]],
              [22, 8, 8, 11, 11, 10, 15, 15], [L, C, R, R, R, R, R, R])
    doc.note("리포트에 실제로 올렸던 종목을 다음 거래일 시가에 샀다고 보고 채점합니다(사후 편향 없음). "
             "표본이 수십 건 이하일 때는 우연의 영향이 큽니다.")


from .bottom import ADVICE, MAX_HOLD_DAYS, RATES, analyst_label


def _rates(r: dict, state: str | None) -> tuple | None:
    return RATES.get(state or "", {}).get(r.get("move_band", ""))


def build_report(picks: list[dict], stats: dict, outlook: dict, ai: dict, universe: str,
                 held: dict | None = None, timing: dict | None = None, track: dict | None = None) -> Path:
    stocks_ai = ai.get("stocks", {}) or {}
    market_ai = ai.get("market")
    excluded = [r for r in picks if stocks_ai.get(r["ticker"], {}).get("verdict") == "제외"]
    final = [r for r in picks if r not in excluded]
    as_of = stats.get("as_of", "")
    doc = Doc()

    # 제목
    doc.p(("미국주식 시장 신호 · 관심 종목 리포트", {"size": 20, "bold": True}), align=C, after=2)
    doc.p((f"{date.today():%Y년 %m월 %d일} 작성 · {as_of} 종가 기준 · 유니버스 {universe}",
           {"size": 10, "color": GRAY}), align=C, after=2)
    doc.p(("거래량·가격 기반 정량 스크리닝 + Claude 뉴스·공시 점검. 종목 선별의 초과수익은 20년 검증에서 확인되지 않았습니다. 투자 권유가 아닙니다.",
           {"size": 8.5, "color": GRAY}), align=C, after=10)

    # 1. 시장 신호
    if timing:
        _timing_section(doc, timing)

    # 2. 핵심 요약
    doc.h("2. 핵심 요약", 1)
    breadth = stats.get("market_breadth")
    if breadth:
        observed, total = breadth["sectors_observed"], breadth["sectors_total"]
        sectors = (f"SPY 초과 {breadth['sectors_ahead']}/{observed}개" if observed else "비교 가능한 섹터 없음")
        doc.bullet(f"SPY 63일 수익률 {_pct(breadth['spy_63'], 1)} · SPY 200일선 대비 "
                   f"{_pct(breadth['spy_200_gap'], 1)} · RSP/SPY 변화 20일 {_pct(breadth['rsp_20'], 1)} / "
                   f"63일 {_pct(breadth['rsp_63'], 1)} · 63일간 {sectors} (전체 {total}개).",
                   label="시장 참여도")
        doc.note("RSP/SPY가 오르면 S&P 500 동일가중 ETF가 시가총액 가중 ETF를 앞선 것입니다. ‘-’ 표시는 시세 부족입니다.")
    doc.bullet(f"현재 지표와 비슷했던 과거의 이후 12개월 평균 {outlook['avg_ret']:+.1%}, 하락 빈도 "
               f"{outlook['avg_down']:.0%} (전체 평균 {outlook['base_ret']:+.1%}, 하락 빈도 {outlook['base_down']:.0%}).",
               label="유사 시장 국면")
    if market_ai:
        doc.bullet(f"{market_ai['stance']} — {market_ai['market_view']}", label="시장(Claude)")
    doc.bullet(f"{universe} {stats.get('universe', 0):,}종목 → 바닥권 필터 통과 {stats.get('필터 통과', 0)} → 점수 상위 "
               f"{len(picks)}종목" + (f" → Claude 점검 후 제외 {len(excluded)}종목" if excluded else ""), label="관심 종목")
    sec_cnt = Counter(r["sector_ko"] for r in final)
    if sec_cnt and sec_cnt.most_common(1)[0][1] >= max(4, len(final) * 0.35):
        s, n = sec_cnt.most_common(1)[0]
        doc.bullet(f"추천 {len(final)}종목 중 {n}개가 {s} 섹터 — 섹터 방향은 예측력이 낮으므로 2~3개로 줄여 분산 권장.",
                   label="쏠림 주의", label_color=RED)
    ups = [r for r in final if (r.get("early_raw", {}).get("eps_90d") or 0) >= 0.10]
    dns = [r for r in final if (r.get("early_raw", {}).get("eps_90d") or 0) <= -0.10
           or any("하향" in s for s in r["early_neg"])]
    if ups:
        doc.bullet(", ".join(f"{r['name']}({_pct(r['early_raw']['eps_90d'])})" for r in ups[:5]),
                   label="이익 전망 상향", label_color=GREEN)
    if dns:
        doc.bullet(", ".join(r["name"] for r in dns[:6]) + " — 실적 하향이 멈출 때까지 관찰 권장",
                   label="이익 전망 하향", label_color=RED)
    if held and held["checks"]:
        need = [h for h in held["checks"] if h["flags"]]
        doc.bullet(f"{len(held['checks'])}종목, 평가액 ${held['total']:,.0f}, 평가손익 "
                   f"${sum(h['pnl'] for h in held['checks']):+,.0f} · 점검 필요 {len(need)}종목"
                   + (f" ({', '.join(h['ticker'] for h in need)})" if need else "") + " — 5장 참고",
                   label="내 보유 종목", label_color=RED if need else GREEN)

    # 2. 시장 전망
    doc.h("3. 시장 전망", 1)
    doc.h("3.1 유사 시장 국면의 과거 성과", 2)
    doc.p("지표별로 현재 값과 같은 역사적 분위에 속했던 월의 이후 12개월 시장 총수익률을 비교합니다.")
    rows = []
    for name, v in outlook["table"].iterrows():
        val = v["현재값"]
        vs = f"{val:.1%}" if name in ("산업생산 12개월 증가율", "물가상승률", "과거36개월수익률") else (
            f"{val:.1f}" if name in ("실업률", "소비자심리") else f"{val:.2f}")
        good = v["이후12개월평균"] - outlook["base_ret"]
        fill = FILL_GOOD if good > 0.02 else (FILL_BAD if good < -0.02 else None)
        rows.append([f"{name} ({v['기준']})", vs, f"{v['역사적백분위']:.0%}",
                     (f"{v['이후12개월평균']:+.1%}", fill), f"{v['하락확률']:.0%}"])
    doc.table(["지표 (기준월)", "현재 값", "역사적 백분위", "이후 12개월 평균", "1년 뒤 하락 빈도"],
              rows, [34, 13, 15, 22, 16], [L, R, R, R, R])
    doc.note("핵심 요약의 수치는 6개 지표별 역사적 평균과 하락 빈도를 각각 동일 가중해 계산합니다. "
             "경제지표에는 사후 개정값이 포함될 수 있고 인접 월의 12개월 수익률 구간은 겹칩니다.")
    doc.h("지금과 지표 조합이 가장 비슷했던 과거 시기", 3)
    a = outlook["analogs"]
    doc.table(["시기", "이후 12개월", "실업률", "소비자심리", "물가", "과거 3년 수익", "밸류에이션"],
              [[when, (f"{r['이후12개월']:+.1%}", FILL_GOOD if r["이후12개월"] > 0 else FILL_BAD),
                f"{r['실업률']:.1f}%", f"{r['소비자심리']:.0f}", f"{r['물가상승률']:.1%}",
                f"{r['과거36개월수익률']:+.0%}", f"{r['실질가격/10년평균']:.2f}"] for when, r in a.iterrows()],
              [13, 14, 12, 13, 12, 16, 15], [C, R, R, R, R, R, R])
    doc.p(f"유사 시기 {len(a)}곳 중 상승 {int((a['이후12개월'] > 0).sum())}곳, 중앙값 {a['이후12개월'].median():+.1%}.")

    doc.h("3.2 Claude 시장 종합 (최신 뉴스 + 정량 지표)", 2)
    if market_ai:
        doc.p(("판단: ", {"bold": True}), (market_ai["stance"], {"bold": True, "color": BLUE}), "  ", market_ai["market_view"])
        for s in market_ai.get("key_risks", []):
            doc.bullet(s, label="위험", label_color=RED)
        if market_ai.get("key_events"):
            doc.table(["날짜", "일정", "의미"], [[e["date"], e["event"], e["why"]] for e in market_ai["key_events"]],
                      [14, 30, 56], [C, L, L])
        if market_ai.get("sector_notes"):
            fills = {"긍정": FILL_GOOD, "부정": FILL_BAD, "중립": None}
            doc.table(["섹터", "전망", "근거"], [[n["sector"], (n["view"], fills.get(n["view"])), n["reason"]]
                                              for n in market_ai["sector_notes"]], [16, 10, 74], [L, C, L])
            doc.note("섹터 전망은 뉴스 기반 정성 판단입니다. 가격 데이터로는 1999년 이후 섹터 방향 예측력이 확인되지 않았습니다.")
        for s in market_ai.get("portfolio_advice", []):
            doc.bullet(s, label="조언", label_color=GREEN)
        doc.sources(market_ai.get("sources"))
    else:
        doc.note("Claude 분석이 실행되지 않았습니다 (Claude Code CLI·API 키 없음, data/ai 결과 파일 없음).")

    # 3. 추천 종목
    doc.h("4. 관심 종목 (참고용)", 1)
    doc.h("4.1 선정 방법", 2)
    for label, text in [
        ("바닥권 필터", "52주 고점 대비 -35% 이상 하락, 52주 범위 하위 50%, 최근 10거래일 내 신저가 없음, 50일 평균 거래대금 $5M 이상"),
        ("고래 매집 50%", "A/D 라인 순매집, CMF(20), OBV 순매수 거래량, 상승일/하락일 거래량 비율"),
        ("바닥 성숙·할인 37.5%", "52주 신저가 이후 경과일, 고점 대비 할인 폭"),
        ("변동성 수축 12.5%", "ATR10/ATR50 — 매도 물량 소진, 하방 꼬리위험 감소"),
        ("셋업 유형", "장기 바닥형(52주 저점 대비 +30% 이내, 가장 안정적) · 중간형 · 급등 후 조정형(+60% 초과, 변동성 큼)"),
    ]:
        doc.bullet(text, label=label)
    doc.note("20년 검증(2005~2024.9, 과거 시점 지수 구성 종목, 가격 상한 없음, 60일 보유): 고래 점수 상위 10종목 +2.4% vs "
             "S&P500 +2.6% vs 바닥권 전체 +3.1%. 고래 점수로 고르는 초과수익은 없었습니다(95% 구간 -2.5%~+2.4%). "
             "그래서 목록은 '크게 움직일 가능성' 순으로 정렬합니다.")

    from .judgment import LABEL, apply as judge
    final = judge(final, stocks_ai, ai.get("rank"))
    if (ai.get("rank") or {}).get("best_ideas"):
        doc.p(("Claude 가 본 지금 가장 좋은 아이디어: ", {"bold": True}), ai["rank"]["best_ideas"])
    doc.h("4.2 관심 종목 목록 (판단 점수 순 · 같은 점수는 움직임 순)", 2)
    state = (timing or {}).get("signal", {}).get("bottom_state")
    if state:
        doc.p(("지금 시장: ", {"bold": True}), (state, {"bold": True, "color": RED if state == "상승 지속" else GREEN}),
              f" — {ADVICE[state]}")
    verdict = lambda t: stocks_ai.get(t, {}).get("verdict")

    def rate_cells(r):
        x = _rates(r, state)
        if not x:
            return ["-", "-"]
        return [(f"{x[1]:.0%}", FILL_GOOD), (f"{x[2]:.0%}", FILL_BAD)]
    def pt_cell(r):
        a = r.get("analyst")
        lab = analyst_label(a)
        if a and a["n"] and a["pt_up"] > a["pt_down"]:
            return (lab, FILL_GOOD)
        if a and (a["n"] == 0 or a["pt_down"] > a["pt_up"]):
            return (lab, FILL_BAD)
        return lab
    def judge_cell(r):
        if not r.get("judge"):
            return "-"
        fill = FILL_GOOD if r["judge"] >= 4 else FILL_BAD if r["judge"] <= 2 else FILL_WARN
        return ([f"{r['judge']} {LABEL[r['judge']]}", (r["judge_src"], GRAY)], fill)
    doc.table(["#", "종목 (티커)", "섹터 › 업종", "고점 대비", "움직임", "가격", "+50% 목표", "1년 내 +50%", "1년 내 -50%", "증권사 목표가 90일", "판단 점수", "Claude"],
              [[str(n), [r["name"], (r["ticker"], GRAY)], [r["sector_ko"], (r["industry_ko"], GRAY)],
                f"{-r['metrics']['drawdown']:.0%}", r.get("move_band", "-"), f"{r['metrics']['price']:.2f}",
                f"{r['plan']['target50']:.2f}", *rate_cells(r), pt_cell(r), judge_cell(r),
                (verdict(r["ticker"]) or "-", VERDICT_FILL.get(verdict(r["ticker"])))]
               for n, r in enumerate(final, 1)],
              [4, 17, 12, 7, 8, 7, 7, 7, 7, 8, 8, 9], [C, L, L, R, C, R, R, R, R, C, C, C], size=7.5)
    doc.note("움직임: 바닥권 통과 종목 안에서 '크게 움직일 가능성' 순위(변동성·하락폭·반등 시작 등). 크게 오를 확률과 "
             "반토막 날 확률이 함께 높습니다. 확률은 같은 시장 국면·같은 순위 구간의 2005~2025년 실제 비율입니다. "
             f"매도 기준: +50% 도달 시 매도, 아니면 {MAX_HOLD_DAYS // 365}년 뒤 정리(20년 검증에서 보통의 결과가 가장 좋았음). "
             "증권사 목표가 90일: 목표가 상향↑·하향↓ 건수. 상향 우세 종목이 2012~2025 검증에서 1년 중앙값이 높았으나 연도별로 엇갈림, "
             "의견 변경이 없는(관심 없음) 종목이 가장 나빴음. "
             "판단 점수: 회복 가능성 1~5. data/my_judgment.csv 에 적은 내 점수가 Claude 점수보다 우선합니다. "
             "판단 점수는 과거 검증이 불가능해 성과 추적으로만 확인합니다. Claude 판정은 상위 종목만 점검.")
    _track_block(doc, track)

    if any("scenarios" in r for r in final):
        doc.h("4.3 유사 종목 신호의 과거 성과", 2)
        doc.p("같은 유니버스에서 바닥 유형·등급이 일치한 신호를 우선 사용하고, 표본이 부족하면 같은 유형의 전체 등급을 사용합니다. "
              "10거래일 간격으로 신호를 골라 다음 거래일 시가부터 보유 종료일 종가까지 계산합니다.")
        rows = []
        for r in final:
            row = [r["ticker"]]
            for hold in HOLDS:
                row.extend(_scenario_cells(r.get("scenarios", {}).get(hold)))
            rows.append(row)
        doc.table(["티커", "20일 하위10% / 중앙 / 상위10%", "20일 SPY 초과 비율 · 표본",
                   "60일 하위10% / 중앙 / 상위10%", "60일 SPY 초과 비율 · 표본"],
                  rows, [10, 23, 22, 23, 22], [L, R, R, R, R])
        doc.note(f"하위·상위 10%는 각각 수익률 분포의 10·90번째 백분위입니다. 기간별 {MIN_SAMPLES}건·"
                 f"{MIN_SIGNAL_DATES}일 이상의 신호가 있을 때 수익률을 표시합니다. "
                 "표본 기간은 신호일 기준이며 종목이나 보유 구간이 중복될 수 있습니다. 거래비용과 생존 편향의 영향이 있습니다.")

    doc.h("4.4 선행 신호 (뉴스보다 먼저 움직이는 데이터)", 2)
    doc.p("애널리스트 이익 전망 변화(학계에서 반복 확인된 이익 수정 모멘텀)와 SEC 13D 공시(경영 참여 목적 5% 이상 지분, "
          "백테스트상 큰 상승 확률↑)만 씁니다. 점수에는 넣지 않고 경고·참고로만 표시합니다.")

    def interp(r):
        if r["early_neg"] and not r["early_pos"]:
            return ("주의", FILL_BAD)
        if r["early_pos"] and not r["early_neg"]:
            return ("긍정", FILL_GOOD)
        return ("혼재", FILL_WARN) if r["early_pos"] else "-"
    rows = []
    for r in final:
        e = r.get("early_raw", {})
        e90 = e.get("eps_90d")
        rows.append([f"{r['ticker']}", (_pct(e90), FILL_GOOD if (e90 or 0) >= .1 else FILL_BAD if (e90 or 0) <= -.1 else None),
                     f"{e.get('rev_up30', '-')} / {e.get('rev_dn30', '-')}",
                     "있음" if e.get("f13d_new", 0) + e.get("f13d_amend", 0) else "-", interp(r)])
    doc.table(["티커", "이익 전망 90일 변화", "30일 상향 / 하향 (명)", "13D 공시 (90일)", "해석"], rows,
              [14, 22, 24, 20, 20], [L, R, C, C, C])

    doc.h("4.5 종목별 상세", 2)
    for n, r in enumerate(final, 1):
        rev = stocks_ai.get(r["ticker"])
        if n > 10 and not rev:
            break
        m, p = r["metrics"], r["plan"]
        doc.h(f"{n}. {r['name']} ({r['ticker']}) — {r['sector_ko']} › {r['industry_ko']}", 3)
        doc.p((f"{m['setup']} · 등급 {r['grade']} · 점수 {r['score']:.1f}", {"bold": True}),
              f"  (고래 {r['whale']:.1f}/40 · 바닥 {r['bottom']:.1f}/30 · 수축 {r['vcp']:.1f}/10 원점수) · "
              f"가격 {m['price']:.2f} · 52주 {m['l52']:.2f}~{m['h52']:.2f} · 고점 대비 {-m['drawdown']:.0%}")
        for s in r["reasons"]:
            doc.bullet(s, label="매집·바닥", label_color=GREEN)
        for s in r["early_pos"]:
            doc.bullet(s, label="선행", label_color=BLUE)
        for s in r["warnings"] + r["early_neg"]:
            doc.bullet(s, label="주의", label_color=RED)
        if rev:
            doc.p(("Claude 점검: ", {"bold": True}), (rev["verdict"], {"bold": True, "color": {
                "매수 고려": GREEN, "관망": "BF8F00", "제외": RED}.get(rev["verdict"])}),
                  f"  (확신도 {rev['confidence']}) — {rev['summary']}")
            doc.bullet(f"{rev['drop_cause']} [{rev['drop_nature']}]", label="하락 원인")
            if rev.get("resolution_path"):
                doc.bullet(f"{rev['resolution_path']} (시점: {rev.get('resolution_timing', '불명')})", label="해결 경로",
                           label_color=BLUE)
            if r.get("ai_score"):
                doc.bullet(f"{r['ai_score']}점 ({LABEL.get(r['ai_score'], '')})"
                           + (f" — {r['rank_reason']}" if r.get("rank_reason") else ""), label="회복 가능성")
            for s in rev.get("fatal_risks", []):
                doc.bullet(s, label="치명적 위험", label_color=RED)
            for s in rev.get("catalysts", []):
                doc.bullet(s, label="촉매", label_color=GREEN)
            for s in rev.get("early_signs", []):
                doc.bullet(s, label="선행 징후", label_color=BLUE)
            if rev.get("key_dates"):
                doc.bullet(" · ".join(rev["key_dates"]), label="일정")
            doc.sources(rev.get("sources"), limit=5)
        para = doc.p(("매매 계획  ", {"bold": True}),
                     f"{p['entry_type']} {p['entry']:.2f} → 손절 {p['stop']:.2f} ({-p['risk_pct']:.1%}) → "
                     f"목표 {p['target1']:.2f} / {p['target2']:.2f}", after=10)
        pPr = para._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), "F2F2F2")
        pPr.append(shd)

    if excluded:
        doc.h("4.6 Claude 점검에서 제외된 종목", 2)
        for r in excluded:
            rev = stocks_ai[r["ticker"]]
            doc.bullet(f"{rev['summary']} (치명적 위험: {'; '.join(rev.get('fatal_risks', [])) or '-'})",
                       label=f"{r['name']} ({r['ticker']})", label_color=RED)

    _short_section(doc, stats.get("short") or [], ai.get("short", {}) or {}, (ai.get("rank") or {}).get("short", {}))

    # 5. 보유 종목 점검
    if held:
        _holdings_section(doc, held, ai.get("holdings", {}) or {})

    # 5. 검증 근거
    doc.h(f"{6 if held else 5}. 이 리포트의 근거와 한계", 1)
    doc.table(["항목", "사용 여부", "근거"], [
        ["고래 매집·바닥 성숙·변동성 수축 점수", ("정렬용", FILL_WARN), "최근 2년에만 효과. 2005~2024년 20년 검증에서는 초과수익 없음"],
        ["손절 -15%·목표가 2R", ("위험 관리", FILL_WARN), "20년 검증: 평균 수익 +3.1%→+1.6%로 감소, 대신 하위10% 손실 -35%→-15%"],
        ["시장 지표 6개", ("과거 비교", FILL_WARN), "지표별 역사적 분위의 이후 12개월 수익률"],
        ["주도 섹터 내 단독 급락 경고", ("경고", FILL_GOOD), "두 계산법 모두 하위10% 손실 최대"],
        ["애널리스트 이익 전망 변화", ("참고·경고", FILL_WARN), "학계 근거 강함, 과거 데이터 없어 자체 검증 불가"],
        ["13D 공시", ("참고", FILL_WARN), "큰 상승 확률↑, 승률 개선은 없음 (표본 23종목)"],
        ["Claude 뉴스·공시 점검", ("제외 필터·해설", FILL_WARN), "백테스트 불가 — 치명적 악재 확인 시에만 제외"],
        ["섹터 방향 예측, 13G, 위키피디아 관심도, VIX·신용스프레드·금리차", ("제외", FILL_BAD),
         "백테스트에서 효과 없음 또는 기간별로 결과가 뒤집힘"],
        ["기관 13F·내부자 수급, 옵션·공매도·개인 여론", ("제외", FILL_BAD), "과거 데이터가 없어 검증 불가"],
    ], [38, 16, 46], [L, C, L])
    for s in ["모든 수치는 과거 평균이며 미래 수익을 보장하지 않습니다. 같은 조건에서도 결과의 편차가 큽니다.",
              "바닥권 종목은 60일 하위 10% 결과가 -20~-25%입니다. 손절가 이탈 시 기계적으로 정리하세요.",
              "데이터: Yahoo Finance, SEC EDGAR, FRED, Ken French 데이터 라이브러리, Shiller, Wikipedia, Anthropic Claude(웹 검색).",
              "본 문서는 데이터 기반 스크리닝 결과이며 매수·매도 권유가 아닙니다. 투자 판단과 책임은 투자자 본인에게 있습니다."]:
        doc.bullet(s)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"분석리포트_{date.today():%Y%m%d}.docx"
    doc.save(path)
    return path
