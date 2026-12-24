#!/usr/bin/env python3
"""监测核心宽基 ETF 份额变化（全市场净申赎代理，非国家队真实买入）。"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import akshare as ak
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = PROJECT_ROOT / "state" / "etf_shares_prev.json"

SSE_CODES = ("510300", "510050", "510500", "512100", "588000")
SZSE_CODES = ("159915",)
POOL = SSE_CODES + SZSE_CODES
ETF_NAMES = {
    "510300": "沪深300ETF",
    "510050": "上证50ETF",
    "510500": "中证500ETF",
    "512100": "中证1000ETF",
    "588000": "科创50ETF",
    "159915": "创业板ETF",
}
DISCLAIMER = "份额变化为全市场净申赎代理，非国家队真实买入"
SZSE_RETRY_ATTEMPTS = 3
SZSE_RETRY_INTERVAL_SECONDS = 3


def _extract(df: pd.DataFrame, codes: tuple[str, ...]) -> dict[str, float]:
    if df.empty or "基金代码" not in df.columns or "基金份额" not in df.columns:
        return {}

    working = df[["基金代码", "基金份额"]].copy()
    working["_code"] = working["基金代码"].astype(str).str.zfill(6)
    working = working[working["_code"].isin(codes)]

    result: dict[str, float] = {}
    for _, row in working.iterrows():
        try:
            shares = float(row["基金份额"])
        except (TypeError, ValueError):
            continue
        if pd.isna(shares):
            continue
        result[str(row["_code"])] = shares
    return result


def resolve_trade_date(max_lookback_days: int = 7) -> tuple[str, pd.DataFrame]:
    today = datetime.now().date()
    for offset in range(max_lookback_days):
        candidate = today - timedelta(days=offset)
        date_str = candidate.strftime("%Y%m%d")
        sse_df = ak.fund_etf_scale_sse(date=date_str)
        if not sse_df.empty:
            return date_str, sse_df
    raise RuntimeError(
        f"最近 {max_lookback_days} 天内未获取到上交所 ETF 份额数据"
    )


def _fetch_szse_df() -> pd.DataFrame:
    for attempt in range(1, SZSE_RETRY_ATTEMPTS + 1):
        try:
            df = ak.fund_etf_scale_szse()
            if df is not None and not df.empty:
                return df
            raise RuntimeError("接口返回空 DataFrame")
        except Exception as exc:
            if attempt >= SZSE_RETRY_ATTEMPTS:
                print(
                    f"深交所 ETF 份额获取失败（已尝试 {SZSE_RETRY_ATTEMPTS} 次）：{exc}",
                    file=sys.stderr,
                )
                return pd.DataFrame()
            time.sleep(SZSE_RETRY_INTERVAL_SECONDS)
    return pd.DataFrame()


def fetch_shares(
    trade_date: str,
    sse_df: pd.DataFrame | None = None,
) -> dict[str, float]:
    if sse_df is None:
        sse_df = ak.fund_etf_scale_sse(date=trade_date)
    szse_df = _fetch_szse_df()

    shares: dict[str, float] = {}
    shares.update(_extract(sse_df, SSE_CODES))
    shares.update(_extract(szse_df, SZSE_CODES))

    missing = [code for code in SSE_CODES if code not in shares]
    if missing:
        raise RuntimeError(
            f"{trade_date} 缺少以下上交所 ETF 的份额数据：{', '.join(missing)}"
        )
    return {code: shares[code] for code in POOL if code in shares}


def load_state() -> dict | None:
    if not STATE_PATH.exists():
        return None
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"读取基准文件失败：{STATE_PATH}: {exc}") from exc
    if not isinstance(state, dict) or "date" not in state or "shares" not in state:
        raise RuntimeError(f"基准文件格式异常：{STATE_PATH}")
    return state


def save_state(trade_date: str, shares: dict[str, float]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {"date": trade_date, "shares": shares}
    tmp_path = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp_path.replace(STATE_PATH)


def format_report(
    trade_date: str,
    shares: dict[str, float],
    prev_date: str,
    prev_shares: dict[str, float],
    codes: tuple[str, ...] = POOL,
) -> str:
    lines = [f"ETF 份额变化（{prev_date} → {trade_date}）"]
    total_shares = 0.0
    total_delta = 0.0

    for code in codes:
        if code not in shares or code not in prev_shares:
            continue
        current = shares[code]
        previous = prev_shares[code]
        delta = current - previous
        total_shares += current
        total_delta += delta
        name = ETF_NAMES.get(code, "")
        lines.append(
            f"{code} {name}：今日 {current / 1e8:.2f} 亿份，"
            f"变化 {delta / 1e8:+.2f} 亿份"
        )

    lines.append(
        f"合计今日 {total_shares / 1e8:.2f} 亿份，"
        f"合计变化 {total_delta / 1e8:+.2f} 亿份"
    )
    lines.append(f"注：{DISCLAIMER}。")
    return "\n".join(lines)


def run() -> str:
    today = datetime.now().strftime("%Y%m%d")
    trade_date, sse_df = resolve_trade_date()
    prefix = ""
    if trade_date != today:
        prefix = f"提示：{today} 的份额数据尚未发布，使用最近交易日 {trade_date}。\n"

    shares = fetch_shares(trade_date, sse_df)
    szse_failed = "159915" not in shares
    warning = ""
    if szse_failed:
        warning = "深交所份额获取失败，本次仅报告上交所 ETF\n"

    state = load_state()

    if state is None:
        if szse_failed:
            return (
                f"{warning}{prefix}首次运行：深交所份额缺失，未写入基准，"
                "下次运行将重试。\n"
                f"注：{DISCLAIMER}。"
            )
        save_state(trade_date, shares)
        return (
            f"{prefix}首次运行：已写入 {trade_date} 份额基准到 "
            "state/etf_shares_prev.json。\n"
            "下次运行将与此基准对比并输出份额变化。\n"
            f"注：{DISCLAIMER}。"
        )

    prev_date = str(state["date"])
    prev_shares = {str(code): float(value) for code, value in state["shares"].items()}

    report_codes = SSE_CODES if szse_failed else POOL
    missing = [code for code in report_codes if code not in prev_shares]
    if missing:
        raise RuntimeError(
            f"基准文件缺少以下 ETF：{', '.join(missing)}，请删除 {STATE_PATH} 后重建基准"
        )

    report = format_report(
        trade_date, shares, prev_date, prev_shares, codes=report_codes
    )
    if not szse_failed:
        save_state(trade_date, shares)
    return warning + prefix + report


def main() -> None:
    print(run())


if __name__ == "__main__":
    main()
