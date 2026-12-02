"""섹터 ETF(1999~) 시대에도 업종 모멘텀이 통하는지 재확인. 전반(1999~2012)/후반(2013~)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.stdout.reconfigure(encoding="utf-8")
import numpy as np, pandas as pd, yfinance as yf
from research.sector_study import evaluate, forward_excess, signals
ETF = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
px = yf.download(ETF, period="max", interval="1mo", auto_adjust=True, progress=False)["Close"]
px.index = px.index + pd.offsets.MonthEnd(0)
r = px.pct_change(fill_method=None).iloc[:-1]          # 이번 달(미완성) 제외
for h in (6, 12):
    rows = [{"신호": n, **evaluate(s, forward_excess(r, h), min_n=8)} for n, s in signals(r).items()]
    t = pd.DataFrame(rows).set_index("신호")
    print(f"\n섹터 ETF 9~11개, 이후 {h}개월"); print(t[["기간", "IC", "IC>0 비율", "전반 IC", "후반 IC", "상위-하위"]].round(3).to_string())
