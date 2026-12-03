"""'바닥권 고래 매집' 점수 모델. 주의: 2005~2024년 20년 검증에서 초과수익이 확인되지 않았다 (README '20년 검증 결과').

원점수 80 = 고래 매집 40 + 바닥 성숙·할인 30 + 변동성 수축 10 → 100점으로 환산(score100).
검증되지 않은 수급 점수(13F 기관·내부자·공매도)는 v3에서 제거했다.

v1 → v2 에서 배운 점 (S&P1500, 2024-10 ~ 2026-09 백테스트):
  * A/D·CMF·OBV·상승/하락 거래량 → 미래 수익과 양(+)의 관계. 핵심 신호로 유지.
  * 할인 폭이 깊고, 52주 신저가 이후 오래 바닥을 다진 종목일수록 성과가 좋음.
  * 할인 폭이 깊은 종목군 안에서 매집 흐름 상/하위 차이가 가장 큼 (+5.5%p / 60일)
    → '깊은 할인 필터 + 매집 강도 랭킹' 구조가 핵심.
  * 이평선 회복·박스 상단 근접·저점 상승 등 '추세 확인' 가점은 오히려 성과를 낮춤
    (바닥권에선 눌림에서 사는 쪽이 유리) → 점수에서 제외, 참고 정보로만 표시.
  * 변동성 수축(ATR10/ATR50)은 승률↑·하방 꼬리위험↓ → 유일하게 남긴 차트 점수.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import StrategyConfig

MIN_BARS = 200


def setup_type(above_low: float) -> str:
    """52주 저점 대비 현재 위치로 셋업 분류.
    백테스트(상위 종목, 60일): 장기 바닥형 중앙값 +10.6%·승률 68%·하위10% -18% (가장 안정적)
                               급등 후 조정형 평균 +24% 이지만 변동성 큼."""
    if above_low < 0.30:
        return "장기 바닥형"
    if above_low > 0.60:
        return "급등 후 조정형"
    return "중간형"


def _lin(x: float, lo: float, hi: float) -> float:
    """lo 에서 0, hi 에서 1 (선형, 0~1로 자름)."""
    if x is None or not np.isfinite(x):
        return 0.0
    return float(min(max((x - lo) / (hi - lo), 0.0), 1.0))


@dataclass
class PriceScore:
    passed: bool
    fail_reason: str = ""
    whale: float = 0.0     # 고래 매집 (40)
    bottom: float = 0.0    # 바닥 성숙·할인 (30)
    chart: float = 0.0     # 변동성 수축 (10)
    metrics: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        """원점수 (80점 만점) — 백테스트 기준값."""
        return self.whale + self.bottom + self.chart

    @property
    def score100(self) -> float:
        return round(self.total * 100 / 80, 1)


def score_at(f: pd.DataFrame, i: int, cfg: StrategyConfig, strict: bool = True) -> PriceScore:
    """f.iloc[i] 시점 기준 점수. i 이후 데이터는 사용하지 않는다.
    strict=False 면 필터에 걸려도 점수를 계산한다 (passed=False, fail_reason 기록)."""
    if i < MIN_BARS:
        return PriceScore(False, "데이터 부족")

    close = f["close"].to_numpy()
    high = f["high"].to_numpy()
    low = f["low"].to_numpy()
    row = f.iloc[i]
    c = float(row.close)
    h52, l52 = float(row.h52), float(row.l52)
    if not np.isfinite(h52) or not np.isfinite(l52) or h52 <= l52:
        return PriceScore(False, "52주 범위 계산 불가")

    pos52 = (c - l52) / (h52 - l52)
    drawdown = 1 - c / h52
    win = low[max(0, i - 251): i + 1]
    days_since_low = int(np.argmax(win[::-1] == l52))  # 같은 저점을 재시험한 마지막 날부터 센다.
    dollar_vol = float(row.dollar_vol50)

    m = dict(price=c, pos52=pos52, drawdown=drawdown, days_since_low=days_since_low,
             dollar_vol50=dollar_vol, h52=h52, l52=l52, atr14=float(row.atr14))

    # ── 하드 필터 ──────────────────────────────────────────
    fail = ""
    if not (cfg.min_price <= c <= cfg.max_price):
        fail = "가격 범위 밖"
    elif not np.isfinite(dollar_vol) or dollar_vol < cfg.min_dollar_volume:
        fail = "거래대금 부족"
    elif pos52 > cfg.max_range_position or drawdown < cfg.min_drawdown:
        fail = f"바닥권 아님 (52주 위치 {pos52:.0%}, 고점대비 {-drawdown:.0%})"
    elif days_since_low < cfg.min_days_since_low:
        fail = f"신저가 진행 중 ({days_since_low}일 전 52주 신저가)"
    elif cfg.setup != "all":
        st = setup_type(c / l52 - 1)
        if st != {"base": "장기 바닥형", "pullback": "급등 후 조정형"}[cfg.setup]:
            fail = f"셋업 유형 불일치 ({st})"
    if fail and strict:
        return PriceScore(False, fail, metrics=m)

    reasons: list[str] = []

    # ════════ 고래 매집 (40) ════════
    vsum60 = float(row.vsum60)
    obv, ad = f["obv"].to_numpy(), f["ad"].to_numpy()
    ret60 = c / close[i - 60] - 1
    obv_chg = (obv[i] - obv[i - 60]) / vsum60   # 60일 거래량 중 순매수 비중
    ad_chg = (ad[i] - ad[i - 60]) / vsum60       # 장중 위치까지 반영한 순매집 비중
    cmf = float(row.cmf20)
    udr = float(row.upvol50) / max(float(row.dnvol50), 1.0)

    s_ad = 10 * _lin(ad_chg, -0.14, 0.07)
    s_cmf = 10 * _lin(cmf, -0.20, 0.16)
    s_obv = 10 * _lin(obv_chg, -0.20, 0.13)
    s_udr = 10 * _lin(udr, 0.63, 1.36)
    whale = s_ad + s_cmf + s_obv + s_udr

    if obv_chg > 0.03 and ret60 < 0.05:
        reasons.append(f"OBV 다이버전스: 가격 {ret60:+.0%} 정체/하락 중 순매수 거래량 {obv_chg:+.0%}")
    elif obv_chg > 0.05:
        reasons.append(f"OBV 60일 순매수 거래량 {obv_chg:+.0%}")
    if ad_chg > 0.03:
        reasons.append(f"A/D 라인 60일 순매집 {ad_chg:+.0%} (종가가 고가 쪽에서 마감)")
    if cmf > 0.05:
        reasons.append(f"CMF(20) {cmf:+.2f} — 최근 한 달 자금 유입")
    if udr >= 1.15:
        reasons.append(f"상승일/하락일 거래량 비율 {udr:.2f}")
    acc, dist, pp = int(row.acc40), int(row.dist40), int(row.pp30)
    if acc - dist >= 2:
        reasons.append(f"최근 40일 대량 매집일 {acc}회 vs 분산일 {dist}회")

    # ════════ 바닥 성숙·할인 (30) ════════
    s_mature = 15 * _lin(days_since_low, 15, 200)
    s_disc = 15 * _lin(drawdown, 0.35, 0.60)
    bottom = s_mature + s_disc
    above_low = c / l52 - 1
    setup = setup_type(above_low)
    if setup == "장기 바닥형":
        if days_since_low >= 40:
            reasons.append(f"52주 저점(+{above_low:.0%} 위) 부근에서 {days_since_low}거래일째 신저가 없이 바닥 다지기")
    elif setup == "급등 후 조정형":
        reasons.append(f"52주 저점 대비 +{above_low:.0%} 급등 후 고점 대비 {-drawdown:.0%} 조정 중")
    reasons.append(f"고점 대비 {-drawdown:.0%} 할인 (52주 범위 하위 {pos52:.0%})")
    m.update(above_low=above_low, setup=setup)

    # ════════ 변동성 수축 (10) ════════
    vcr = float(row.atr10) / float(row.atr50) if row.atr50 > 0 else 1.0
    chart = 10 * _lin(-vcr, -1.10, -0.75)
    if vcr < 0.85:
        reasons.append(f"변동성 수축 (ATR10/ATR50 = {vcr:.2f}) — 매도 물량 소진 신호")

    # ── 참고 정보 (점수 미반영) ─────────────────────────────
    ema20 = float(row.ema20)
    pivot = high[i - 40: i].max()
    low20 = low[i - 19: i + 1].min()
    m.update(obv_chg=obv_chg, ad_chg=ad_chg, cmf20=cmf, updown_vol=udr, ret60=ret60,
             acc_days=acc, dist_days=dist, pocket_pivots=pp, vcr=vcr,
             rsi=float(row.rsi), ema20=ema20, above_ema20=c > ema20,
             pivot=pivot, dist_pivot=c / pivot - 1, swing_low=low20,
             parts=dict(ad=s_ad, cmf=s_cmf, obv=s_obv, udr=s_udr,
                        mature=s_mature, disc=s_disc, vcp=chart))

    return PriceScore(not fail, fail, whale=round(whale, 1), bottom=round(bottom, 1),
                      chart=round(chart, 1), metrics=m, reasons=reasons)


def trade_plan(m: dict) -> dict:
    """진입 / 손절 / 목표가 제안.

    백테스트상 바닥권 매집주는 '눌림'에서 산 쪽이 성과가 좋았다 →
    20일선 아래면 현재가 분할매수, 위면 20일선 근처까지 눌림 대기 후 분할매수.
    """
    c, atr14 = m["price"], m["atr14"]
    if m["above_ema20"] and c > m["ema20"] + atr14:
        entry, entry_type = max(m["ema20"], c - atr14), "눌림 대기 (20일선 부근 지정가)"
    else:
        entry, entry_type = c, "현재가 분할매수"
    # 손절: 최근 20일 저점 이탈 또는 2.5 ATR 중 가까운 쪽, 단 최대 -15% 로 제한
    stop = max(m["swing_low"] * 0.97, entry - 2.5 * atr14, entry * (1 - MAX_STOP))
    stop = min(stop, entry * (1 - MIN_STOP))   # 너무 촘촘하면 일상 변동에 털린다
    risk = entry - stop
    return dict(
        target50=entry * 1.5,                                                  # 검증된 매도 기준: +50% 또는 1년
        entry=entry, entry_type=entry_type, stop=stop, risk_pct=risk / entry,
        target1=entry + 2 * risk,                                              # 1차: 2R
        target2=max(entry + 3 * risk, m["l52"] + 0.5 * (m["h52"] - m["l52"])),  # 2차: 52주 범위 50% 회복
        resistance=m["pivot"],
    )


MAX_STOP, MIN_STOP = 0.15, 0.05


def grade(score100: float) -> str:
    if score100 >= 75:
        return "A"
    if score100 >= 65:
        return "B"
    if score100 >= 55:
        return "C"
    return "D"
