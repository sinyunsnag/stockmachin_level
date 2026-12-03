"""전략 파라미터. CLI 옵션으로 일부를 덮어쓸 수 있다."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class StrategyConfig:
    # ── 유니버스 / 유동성 필터 ─────────────────────────────
    min_price: float = 3.0              # 페니스톡 제외
    max_price: float = float("inf")     # 가격 상한 없음 ("저가" = 고점 대비 하락폭으로 판단, min_drawdown). CLI --max-price 로만 제한
    min_market_cap: float = 300e6       # 시총 3억 달러 미만 제외 (all 유니버스에서만 적용)
    min_dollar_volume: float = 5e6      # 50일 평균 거래대금 하한 (고래가 들어올 수 있는 유동성)

    # ── '저가 구간' 필터 (바닥권) ──────────────────────────
    max_range_position: float = 0.50    # 52주 고저 범위 중 하위 50% 이내
    min_drawdown: float = 0.35          # 52주 고점 대비 최소 35% 하락 (백테스트상 매집 신호가 가장 잘 통하는 구간)
    min_days_since_low: int = 10        # 최근 10거래일 내 52주 신저가면 제외 (떨어지는 칼날)

    # ── 고래 매집 판정 파라미터 ────────────────────────────
    spike_mult: float = 1.8             # 50일 평균 대비 1.8배 이상이면 '대량 거래일'

    # ── 셋업 유형 ─────────────────────────────────────────
    setup: str = "all"                  # all | base(장기 바닥형만) | pullback(급등 후 조정형만)

    # ── 결과 ──────────────────────────────────────────────
    top_n: int = 20                     # 최종 추천 개수
    min_score100: float = 55.0          # 최종 추천 최소 점수 (100점 환산)
    ai_top_n: int = 8                   # Claude 가 뉴스·공시를 조사할 상위 종목 수
    short_top_n: int = 12               # 단기 상승 후보 수 (바닥권과 무관)
    short_ai_n: int = 6                 # 그중 Claude 가 단기 판단할 종목 수
