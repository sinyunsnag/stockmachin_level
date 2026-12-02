"""장기(수십~100년) 데이터: FRED 경제지표, Ken French 업종 수익률, Shiller CAPE. 하루 단위 캐시."""
from __future__ import annotations

import io
import re
import zipfile

import pandas as pd
import requests

from .universe import HEADERS, _cached

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
FRENCH_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{}_CSV.zip"
SHILLER_URL = "http://www.econ.yale.edu/~shiller/data/ie_data.xls"

FRED_SERIES = {
    "UMCSENT": "소비자심리(미시간대)",
    "UNRATE": "실업률",
    "T10Y3M": "장단기 금리차(10년-3개월)",
    "BAA10Y": "회사채(BAA)-국채 스프레드",
    "VIXCLS": "VIX",
    "NFCI": "금융여건지수(시카고연준)",
    "INDPRO": "산업생산",
    "CPIAUCSL": "소비자물가",
    "FEDFUNDS": "기준금리",
}

# Ken French 10개 업종 → 한글 / 대응 GICS 섹터 ETF (근사)
FRENCH10_KO = {
    "NoDur": ("필수소비재", "XLP"), "Durbl": ("내구소비재(자동차·가전)", "XLY"),
    "Manuf": ("제조·산업재·소재", "XLI"), "Enrgy": ("에너지", "XLE"),
    "HiTec": ("기술(IT·반도체)", "XLK"), "Telcm": ("통신·미디어", "XLC"),
    "Shops": ("유통·서비스", "XLY"), "Hlth": ("헬스케어", "XLV"),
    "Utils": ("유틸리티", "XLU"), "Other": ("기타(금융·건설 등)", "XLF"),
}


def fred(series_id: str) -> pd.Series:
    """월말 기준 월간 시계열 (일간 데이터는 월 평균)."""
    def fetch():
        txt = requests.get(FRED_URL.format(series_id), headers=HEADERS, timeout=60).text
        df = pd.read_csv(io.StringIO(txt), na_values=".")
        s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").values,
                      index=pd.to_datetime(df.iloc[:, 0])).dropna()
        return s.resample("ME").mean().dropna()
    return _cached(f"fred_{series_id}", fetch).rename(series_id)


def french(name: str = "10_Industry_Portfolios") -> pd.DataFrame:
    """월간 가치가중 수익률 (소수, 예: 0.0144). 첫 번째 표(Value Weighted Returns)만 사용."""
    def fetch():
        raw = requests.get(FRENCH_URL.format(name), headers=HEADERS, timeout=60).content
        z = zipfile.ZipFile(io.BytesIO(raw))
        lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
        start = next(i for i, l in enumerate(lines) if re.match(r"^\s*\d{6}\s*,", l))
        header = lines[start - 1]
        rows = []
        for l in lines[start:]:
            if not re.match(r"^\s*\d{6}\s*,", l):
                break                                     # 월간 VW 표 끝
            rows.append([x.strip() for x in l.split(",")])
        cols = ["date"] + [c.strip() for c in header.split(",")[1:]]
        df = pd.DataFrame(rows, columns=cols)
        df.index = pd.to_datetime(df.pop("date"), format="%Y%m") + pd.offsets.MonthEnd(0)
        df = df.apply(pd.to_numeric, errors="coerce")
        return df.where(df > -99) / 100
    return _cached(f"french_{name}", fetch)


def shiller() -> pd.DataFrame:
    """월간: price, dividend, earnings, cpi, cape, 실질 총수익지수(tr_real)."""
    def fetch():
        raw = requests.get(SHILLER_URL, headers=HEADERS, timeout=60).content
        x = pd.read_excel(io.BytesIO(raw), sheet_name="Data", header=7)
        x = x[pd.to_numeric(x["Date"], errors="coerce").notna()].copy()
        d = x["Date"].astype(float)
        year, month = d.astype(int), ((d % 1) * 100).round().astype(int).clip(1, 12)
        idx = pd.to_datetime(dict(year=year, month=month, day=1)) + pd.offsets.MonthEnd(0)
        out = pd.DataFrame({
            "price": pd.to_numeric(x["P"], errors="coerce").values,
            "dividend": pd.to_numeric(x["D"], errors="coerce").values,
            "earnings": pd.to_numeric(x["E"], errors="coerce").values,
            "cpi": pd.to_numeric(x["CPI"], errors="coerce").values,
            "cape": pd.to_numeric(x["CAPE"], errors="coerce").values,
        }, index=idx)
        return out[~out.index.duplicated()]
    return _cached("shiller", fetch)
