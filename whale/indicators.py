"""기술적 지표. 모든 함수는 인과적(과거 데이터만 사용)이라 백테스트에 그대로 쓸 수 있다."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(dn != 0, 100.0)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    pc = close.shift(1)
    tr = pd.concat([high - low, (high - pc).abs(), (low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    return (np.sign(close.diff()).fillna(0) * volume).cumsum()


def clv(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Close Location Value: 종가가 당일 범위 어디에 있는지 (-1 저가 ~ +1 고가)."""
    rng = (high - low).replace(0, np.nan)
    return (((close - low) - (high - close)) / rng).fillna(0)


def compute_features(df: pd.DataFrame, spike_mult: float = 1.8, bench: pd.Series | None = None) -> pd.DataFrame:
    """OHLCV → 점수 계산에 필요한 모든 시계열. bench 는 SPY 종가 (상대강도용)."""
    h, l, c = df["High"], df["Low"], df["Close"]
    v = df["Volume"].astype(float)

    f = pd.DataFrame(index=df.index)
    f["close"], f["high"], f["low"], f["volume"] = c, h, l, v

    # 추세 / 모멘텀
    f["ema20"] = ema(c, 20)
    f["sma10"] = sma(c, 10)
    f["sma50"] = sma(c, 50)
    f["rsi"] = rsi(c)
    f["atr10"] = atr(h, l, c, 10)
    f["atr14"] = atr(h, l, c, 14)
    f["atr50"] = atr(h, l, c, 50)

    # 52주 범위
    f["h52"] = h.rolling(252, min_periods=160).max()
    f["l52"] = l.rolling(252, min_periods=160).min()

    # 거래량 / 자금 흐름
    cl = clv(h, l, c)
    f["clv"] = cl
    f["obv"] = obv(c, v)
    f["ad"] = (cl * v).cumsum()
    f["cmf20"] = (cl * v).rolling(20).sum() / v.rolling(20).sum()
    f["vol50_prev"] = v.rolling(50).mean().shift(1)
    f["vsum60"] = v.rolling(60).sum()
    f["dollar_vol50"] = (c * v).rolling(50).mean()

    chg = c.diff()
    up, dn = chg > 0, chg < 0
    f["upvol50"] = v.where(up, 0).rolling(50).sum()
    f["dnvol50"] = v.where(dn, 0).rolling(50).sum()

    # 대량 매집일 / 대량 분산일
    spike = v > spike_mult * f["vol50_prev"]
    f["acc40"] = (spike & up & (cl > 0.3)).astype(int).rolling(40).sum()
    f["dist40"] = (spike & dn & (cl < -0.3)).astype(int).rolling(40).sum()

    # 포켓 피봇: 상승일 거래량이 직전 10일 하락일 최대 거래량보다 큼 (조용한 기관 매수 흔적)
    max_dn_vol10 = v.where(dn, 0).shift(1).rolling(10).max()
    pocket = up & (v > max_dn_vol10) & (c > f["sma10"])
    f["pp30"] = pocket.astype(int).rolling(30).sum()

    if bench is not None:
        f["bench"] = bench.reindex(f.index).ffill()
    return f
