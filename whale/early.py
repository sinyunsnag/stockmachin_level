"""뉴스보다 먼저 움직이는 '선행 신호'.

리포트에 쓰는 것 (검증됐거나 학계 근거가 강한 것만):
  * SEC 13D 공시 (경영 참여 목적 5%+) — 백테스트: 큰 상승 확률↑, 승률은 동일 → 참고 신호
  * 애널리스트 이익 전망 변화 — 학계에서 반복 확인된 이익 수정 모멘텀 → 경고/참고 신호
연구용 (research/early_study.py):
  * 위키피디아 조회수 관심도 — 백테스트상 전·후반 결과가 뒤집혀 효과 없음 → 리포트 미반영
  * 13G (단순 투자 5%+) — 백테스트상 효과 없음 → 리포트 미반영
제외: 옵션 거래, 공매도 변화, StockTwits 여론 (과거 데이터 없음, 검증 불가)
"""
from __future__ import annotations

import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import requests
import yfinance as yf

from .universe import HEADERS, WIKI, _cached, _yf_symbol

# SEC·Wikimedia 는 봇 식별 User-Agent 를 요구한다 (개인정보 없이 일반 식별자 사용)
BOT_UA = {"User-Agent": "stockmachine-research/0.1 (personal research script)"}


# ─────────────────────────── 위키피디아 관심도 ───────────────────────────
def wiki_titles() -> dict[str, str]:
    """S&P1500 티커 → 위키피디아 문서 제목 (목록 표의 링크에서 추출)."""
    import lxml.html

    def fetch():
        out = {}
        for url in WIKI.values():
            doc = lxml.html.fromstring(requests.get(url, headers=HEADERS, timeout=30).text)
            table = doc.xpath('//table[contains(@class,"wikitable")]')[0]
            for tr in table.xpath(".//tr")[1:]:
                tds = tr.xpath("./td")
                if len(tds) < 2:
                    continue
                sym = tds[0].text_content().strip()
                href = (tds[1].xpath(".//a/@href") or [""])[0]
                m = re.search(r"/wiki/([^#?]+)$", href)
                if sym and m and "redlink" not in href:
                    out[_yf_symbol(sym)] = requests.utils.unquote(m.group(1))
        if len(out) < 1000:
            raise RuntimeError(f"위키 문서 매핑 실패 ({len(out)}건)")   # 빈 결과가 캐시되지 않게
        return out
    return _cached("wiki_titles", fetch)


def wiki_views(title: str, start: str = "20150701", end: str | None = None) -> pd.Series:
    end = end or f"{date.today():%Y%m%d}"
    url = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
           f"{requests.utils.quote(title, safe='')}/daily/{start}/{end}")
    import time
    for n in range(4):
        r = requests.get(url, headers=BOT_UA, timeout=30)
        if r.status_code != 429:
            break
        time.sleep(2 * (n + 1))          # 요청 제한 → 잠시 후 재시도
    if not r.ok:
        return pd.Series(dtype=float)
    items = r.json().get("items", [])
    return pd.Series({pd.Timestamp(i["timestamp"][:8]): i["views"] for i in items}, dtype=float)


def wiki_views_many(tickers: list[str], start: str = "20230101") -> dict[str, pd.Series]:
    titles = wiki_titles()
    todo = [(t, titles[t]) for t in tickers if t in titles]
    with ThreadPoolExecutor(3) as ex:
        res = ex.map(lambda x: (x[0], wiki_views(x[1], start)), todo)
        return {t: s for t, s in res if len(s)}


def attention(views: pd.Series, at: pd.Timestamp | None = None) -> dict:
    """비정상 관심도: 최근 20일 평균 / 그 이전 100일 평균."""
    v = views if at is None else views[views.index <= at]
    if len(v) < 130:
        return {}
    recent, base = v.iloc[-20:].mean(), v.iloc[-120:-20].mean()
    return dict(attn_ratio=recent / base if base > 0 else np.nan,
                attn_5d=v.iloc[-5:].mean() / base if base > 0 else np.nan,
                views_per_day=recent)


# ─────────────────────────── SEC 13D / 13G ───────────────────────────
_FORMS = ("SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G")


def _sec_company_tickers() -> dict:
    return _cached("sec_company_tickers", lambda: requests.get(
        "https://www.sec.gov/files/company_tickers.json", headers=BOT_UA, timeout=60).json())


def _cik_to_ticker() -> dict[int, str]:
    j = _sec_company_tickers()
    return {int(v["cik_str"]): _yf_symbol(v["ticker"]) for v in j.values()}


def _quarter_index(year: int, q: int) -> pd.DataFrame:
    """해당 분기 13D/13G 공시 목록 (form, company, cik, date, file)."""
    def fetch():
        url = f"https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.idx"
        rows = []
        with requests.get(url, headers=BOT_UA, timeout=300, stream=True) as r:
            if not r.ok:
                return pd.DataFrame(columns=["form", "cik", "date", "file"])
            for raw in r.iter_lines():
                line = raw.decode("latin1")
                if not line.startswith(_FORMS):
                    continue
                m = re.match(r"^(.*?)\s{2,}(.*?)\s{2,}(\d+)\s+(\d{4}-\d{2}-\d{2})\s+(\S+)", line)
                if m:
                    rows.append(dict(form=m.group(1).strip(), cik=int(m.group(3)),
                                     date=pd.Timestamp(m.group(4)), file=m.group(5)))
        return pd.DataFrame(rows)
    today = date.today()
    current = (year, q) == (today.year, (today.month - 1) // 3 + 1)
    # 지난 분기는 고정 → 영구 캐시처럼 쓰려고 날짜 없는 키, 현재 분기는 매일 갱신
    key = f"sec13_{year}Q{q}" + (f"_{today:%Y%m%d}" if current else "")
    return _cached(key, fetch)


def sec_13dg(start: date, end: date | None = None) -> pd.DataFrame:
    """기간 내 13D/13G 공시를 '대상 회사 티커' 기준으로.

    form.idx 에는 공시 1건이 '대상 회사'와 '제출 기관' 두 줄로 나온다. 제출 기관(블랙록 등)은
    분기마다 수백 건을 내므로, 분기당 30건 넘게 등장하는 CIK 는 제출 기관으로 보고 제외한다.
    """
    end = end or date.today()
    parts, y, q = [], start.year, (start.month - 1) // 3 + 1
    while (y, q) <= (end.year, (end.month - 1) // 3 + 1):
        parts.append(_quarter_index(y, q))
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)
    df = pd.concat(parts, ignore_index=True)
    if df.empty:
        return df
    df["qtr"] = df["date"].dt.to_period("Q")
    busy = df.groupby(["qtr", "cik"]).size()
    filers = set(busy[busy > 30].index.get_level_values("cik"))
    df = df[~df["cik"].isin(filers)]
    df["ticker"] = df["cik"].map(_cik_to_ticker())
    df = df.dropna(subset=["ticker"])
    df["kind"] = np.where(df["form"].str.contains("13D"), "13D", "13G")
    df["amend"] = df["form"].str.endswith("/A")
    return df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]


def whale_filings(df13: pd.DataFrame, ticker: str, at: pd.Timestamp, days: int = 90) -> dict:
    x = df13[(df13["ticker"] == ticker) & (df13["date"] <= at) & (df13["date"] > at - pd.Timedelta(days=days))]
    return dict(f13d_new=int(((x.kind == "13D") & ~x.amend).sum()), f13d_amend=int(((x.kind == "13D") & x.amend).sum()),
                f13g_new=int(((x.kind == "13G") & ~x.amend).sum()), f13g_amend=int(((x.kind == "13G") & x.amend).sum()))


# ─────────────────────────── 애널리스트 이익 전망 변화 ───────────────────────────
def analyst_revisions(t: yf.Ticker) -> dict:
    """다음 회계연도(+1y, 없으면 올해) EPS 컨센서스의 30/90일 변화율과 최근 30일 상향/하향 애널리스트 수.

    과거 시점 데이터가 없어 직접 백테스트하지 못했지만, '이익 전망 상향 종목이 이후 강하다(이익 수정 모멘텀)'는
    학계에서 수십 년간 반복 확인된 효과라 경고/참고 신호로만 쓴다 (점수 미반영).
    """
    out = {}
    try:
        tr = t.eps_trend
        for per in ("+1y", "0y"):
            if tr is not None and per in tr.index:
                r = tr.loc[per]
                cur = float(r["current"])
                for lag in ("30daysAgo", "90daysAgo"):
                    old = float(r[lag])
                    out[f"eps_{lag[:2]}d"] = cur / old - 1 if old and np.isfinite(old) and old > 0 else np.nan
                break
        rv = t.eps_revisions
        if rv is not None and "+1y" in rv.index:
            out["rev_up30"] = int(rv.loc["+1y", "upLast30days"] or 0)
            out["rev_dn30"] = int(rv.loc["+1y", "downLast30days"] or 0)
    except Exception:  # noqa: BLE001
        pass
    return out


def collect(tickers: list[str], workers: int = 3) -> dict[str, dict]:
    """추천 종목의 선행 신호: 애널리스트 전망 변화 + 최근 90일 13D/13G 공시."""
    today = pd.Timestamp(date.today())
    try:
        df13 = sec_13dg(date.today() - timedelta(days=100))
    except Exception:  # noqa: BLE001
        df13 = pd.DataFrame()

    def one(t):
        d = whale_filings(df13, t, today) if len(df13) else {}
        d.update(analyst_revisions(yf.Ticker(t)))
        return t, d

    with ThreadPoolExecutor(workers) as ex:
        return dict(ex.map(one, tickers))


def interpret(d: dict) -> tuple[list[str], list[str]]:
    """선행 신호 → (긍정 문장, 주의 문장)."""
    pos, neg = [], []
    e90, up, dn = d.get("eps_90d"), d.get("rev_up30", 0) or 0, d.get("rev_dn30", 0) or 0
    if e90 is not None and np.isfinite(e90):
        if e90 >= 0.10:
            pos.append(f"애널리스트 이익 전망 90일간 {e90:+.0%} 상향")
        elif e90 <= -0.10:
            neg.append(f"애널리스트 이익 전망 90일간 {e90:+.0%} 하향")
    if dn >= up + 3:
        neg.append(f"최근 30일 전망 하향 {dn}명 vs 상향 {up}명")
    elif up >= dn + 3:
        pos.append(f"최근 30일 전망 상향 {up}명 vs 하향 {dn}명")
    if d.get("f13d_new", 0) + d.get("f13d_amend", 0) > 0:
        pos.append("최근 90일 13D 공시(경영 참여 목적 5% 이상 지분) — 백테스트상 큰 상승 확률↑ (승률 개선은 아님)")
    return pos, neg
