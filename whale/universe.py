"""분석 대상 종목 목록 + 종목 메타데이터(종목명·섹터·세부업종)."""
from __future__ import annotations

import io
import pickle
import re
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .config import StrategyConfig
from .gics_ko import NASDAQ_TO_GICS

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
WIKI = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "sp400": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
    "sp600": "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
}
NASDAQ_URL = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
_EXCLUDE_NAME = re.compile(r"warrant|\bunits?\b|\brights?\b|preferred|\bnotes?\b|acquisition corp", re.I)


def _yf_symbol(sym: str) -> str:
    return sym.strip().upper().replace(".", "-")


def _cached(name: str, fn):
    """하루 단위 캐시."""
    path = CACHE_DIR / f"{date.today():%Y%m%d}_{name}.pkl"
    if path.exists():
        with path.open("rb") as fh:
            return pickle.load(fh)
    obj = fn()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        pickle.dump(obj, fh)
    return obj


def _wiki(key: str) -> pd.DataFrame:
    """symbol, name, sector, industry (GICS)."""
    def fetch():
        html = requests.get(WIKI[key], headers=HEADERS, timeout=30).text
        t = pd.read_html(io.StringIO(html))[0]
        return pd.DataFrame({
            "symbol": t["Symbol"].astype(str).map(_yf_symbol),
            "name": t["Security"], "sector": t["GICS Sector"], "industry": t["GICS Sub-Industry"],
        })
    return _cached(f"wiki_{key}", fetch)


def _nasdaq_rows() -> list[dict]:
    return _cached("nasdaq_screener", lambda: requests.get(NASDAQ_URL, headers=HEADERS, timeout=30)
                   .json()["data"]["rows"])


def _sp1500() -> pd.DataFrame:
    return pd.concat([_wiki("sp500"), _wiki("sp400"), _wiki("sp600")]).drop_duplicates("symbol")


def _nasdaq_all(cfg: StrategyConfig) -> list[str]:
    """NASDAQ/NYSE/AMEX 전 종목에서 가격·시총으로 1차 필터."""
    out = []
    for r in _nasdaq_rows():
        sym, name = r["symbol"].strip(), r.get("name", "")
        if not re.fullmatch(r"[A-Z]{1,5}", sym) or _EXCLUDE_NAME.search(name):
            continue
        try:
            price = float(r["lastsale"].replace("$", "").replace(",", ""))
            mcap = float(r["marketCap"] or 0)
        except ValueError:
            continue
        # 가격 필터는 약간 여유를 둔다 (최종 판정은 실제 시세로)
        if not (cfg.min_price * 0.8 <= price <= cfg.max_price * 1.2):
            continue
        if mcap < cfg.min_market_cap:
            continue
        out.append(sym)
    return out


def load_universe(name: str, cfg: StrategyConfig) -> list[str]:
    """name: all | sp500 | sp1500 | file:<path> | AAPL,MSFT,..."""
    if name == "all":
        try:
            return sorted(set(_nasdaq_all(cfg)))
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 나스닥 스크리너 실패({e}) → S&P1500 으로 대체")
            name = "sp1500"
    if name == "sp500":
        return sorted(set(_wiki("sp500").symbol))
    if name == "sp1500":
        return sorted(set(_sp1500().symbol))
    if name.startswith("file:"):
        text = Path(name[5:]).read_text(encoding="utf-8")
        return sorted({_yf_symbol(t) for t in re.split(r"[\s,]+", text) if t.strip() and not t.startswith("#")})
    return sorted({_yf_symbol(t) for t in name.split(",") if t.strip()})


def load_meta() -> pd.DataFrame:
    """index=ticker, columns=name, sector(GICS), industry. S&P1500 우선, 나머지는 나스닥 스크리너."""
    sp = _sp1500().set_index("symbol")
    try:
        rows = _nasdaq_rows()
    except Exception:  # noqa: BLE001
        return sp
    nd = pd.DataFrame([{
        "symbol": _yf_symbol(r["symbol"]),
        "name": re.sub(r"\s+(Common Stock|Class [A-Z] Common Stock|Ordinary Shares|American Depositary Shares).*$",
                       "", r.get("name", "")),
        "sector": NASDAQ_TO_GICS.get(r.get("sector", ""), r.get("sector") or None),
        "industry": r.get("industry") or None,
    } for r in rows]).drop_duplicates("symbol").set_index("symbol")
    return pd.concat([sp, nd[~nd.index.isin(sp.index)]])
