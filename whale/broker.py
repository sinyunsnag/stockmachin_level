"""NH투자증권(나무) 계좌 연동 — 해외주식 보유 종목 **조회 전용**.

NH 공식 SDK(nhplug)를 쓴다. 주문 API 는 호출하지 않는다.
자격 증명은 프로젝트 루트 .env (또는 ~/.nhplug/.env) 에 둔다 — .env.example 참고.

  NHPLUG_APP_KEY / NHPLUG_APP_SECRET    나무 PLUG 포털에서 발급
  NHPLUG_BASE_URL / NHPLUG_AUTH_URL     https://api.nhplug.com:8443 (운영)
  NHPLUG_DEFAULT_ACCOUNT                (선택) 해외주식 계좌번호. 없으면 계좌 목록에서 운영 계좌를 모두 조회
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BALANCE = "/gbstock/inquiry/v1/balance"
ACCOUNTS = "/n2/acctinfo"
LIVE_TYPES = {"01", "02"}   # 01 운영(일반) 02 운영(주문대리인) 03 모의투자


def _sdk():
    """nhplug 를 불러온다. 프로젝트 .env 를 우선 읽도록 경로를 지정한다. 미설치·미설정이면 None."""
    env = ROOT / ".env"
    if env.exists():
        os.environ.setdefault("NHPLUG_ENV_FILE", str(env))
    try:
        import nhplug
    except ImportError:
        return None
    key = os.environ.get("NHPLUG_APP_KEY", "")
    if not key or key.startswith("여기에"):
        return None
    return nhplug


def configured() -> bool:
    return _sdk() is not None


def mask(acct: str | None) -> str:
    acct = acct or ""
    return acct[:3] + "*" * max(len(acct) - 5, 0) + acct[-2:] if len(acct) > 5 else "***"


def _num(x) -> float:
    try:
        return float(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _accounts(nh) -> list[str]:
    acct = os.environ.get("NHPLUG_DEFAULT_ACCOUNT", "").strip()
    if acct and not acct.startswith("계좌"):
        return [acct]
    data = nh.call(ACCOUNTS, {})
    rows = data.get("Output_0", []) if isinstance(data, dict) else []
    live = "moapi." not in nh.get_base_url()
    return [a["acct_no"] for a in rows
            if a.get("acct_no") and ((a.get("acct_type") or "").strip() in LIVE_TYPES) == live]


def holdings() -> dict | None:
    """{"positions": [...], "accounts": [마스킹], "errors": [...]} — 미설정이면 None.

    position: ticker, name, qty, avg, price, value, pnl, pnl_pct (모두 USD 기준, 미국 시장만)
    """
    nh = _sdk()
    if nh is None:
        return None
    positions, errors, accts = {}, [], []
    for acct in _accounts(nh):
        try:
            pages = list(nh.paginate(BALANCE, {
                "act_no": acct, "qut_iqr_dit_cd": "9", "fc_sec_trd_nat_cd": "200",
                "cur_cd": "USD", "xns_dit_cd": "1"}, max_pages=10))
        except nh.NhplugError as e:
            errors.append(f"{mask(acct)}: {e.message or e}")
            continue
        accts.append(mask(acct))
        for page in pages:
            if not isinstance(page, dict):
                continue
            if not page.get("Output_1") and page.get("rsp_msg") and not page.get("Output_0"):
                errors.append(f"{mask(acct)}: {page.get('rsp_msg')}")
            for r in page.get("Output_1") or []:
                qty = _num(r.get("cns_bse_bnc_qty"))
                if qty <= 0:
                    continue
                t = (r.get("iem_cd") or "").strip().upper().replace(".", "-").replace("/", "-")
                avg = _num(r.get("fc_avg_phs_pr")) or _num(r.get("fc_phs_uit_pr"))
                price = _num(r.get("fc_sec_end_pr"))
                p = positions.setdefault(t, dict(ticker=t, name=(r.get("iem_nm") or t).strip(),
                                                 qty=0.0, cost=0.0, price=price))
                p["qty"] += qty
                p["cost"] += qty * avg
                p["price"] = price or p["price"]
    out = []
    for p in positions.values():
        p["avg"] = p["cost"] / p["qty"] if p["qty"] else 0.0
        p["value"] = p["qty"] * p["price"]
        p["pnl"] = p["value"] - p["cost"]
        p["pnl_pct"] = p["price"] / p["avg"] - 1 if p["avg"] else 0.0
        out.append(p)
    total = sum(p["value"] for p in out) or 1.0
    for p in out:
        p["weight"] = p["value"] / total
    out.sort(key=lambda p: p["value"], reverse=True)
    return {"positions": out, "accounts": accts, "errors": errors, "total": sum(p["value"] for p in out)}
