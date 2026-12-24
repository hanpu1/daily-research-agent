#!/usr/bin/env python3
"""获取中证红利指数（000922）最新股息率（计算用股本口径）。"""

from __future__ import annotations

import io
from urllib.parse import quote

import pandas as pd
import requests

BASE_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/"
    "public/uploads/file/autofile/indicator/"
)
INDEX_NAME = "中证红利"
INDEX_CODE = "000922"  # 中证红利指数
FILENAME = f"{INDEX_CODE}indicator.xls"
TIMEOUT_SECONDS = 30


def _find_column(df: pd.DataFrame, prefix: str) -> str:
    for column in df.columns:
        if str(column).startswith(prefix):
            return column
    raise KeyError(f"未找到以“{prefix}”开头的列，实际列：{list(df.columns)}")


def fetch_indicator(timeout: float = TIMEOUT_SECONDS) -> pd.DataFrame:
    """下载并读取中证红利 indicator.xls。"""
    # 该目录实际使用指数代码命名；中文名文件（如“中证红利indicator.xls”）为 404。
    # 统一用 quote 编码，后续若换用含中文的文件名也能直接生效。
    url = BASE_URL + quote(FILENAME)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return pd.read_excel(io.BytesIO(resp.content), engine="xlrd")


def get_latest() -> tuple[str, float]:
    """返回最新一条的 (日期, 股息率2)。"""
    df = fetch_indicator()
    date_col = _find_column(df, "日期")
    yield_col = _find_column(df, "股息率2")

    data = df[[date_col, yield_col]].copy()
    data["_date"] = pd.to_datetime(
        data[date_col].astype(str), format="%Y%m%d", errors="coerce"
    )
    data[yield_col] = pd.to_numeric(data[yield_col], errors="coerce")
    data = data.dropna(subset=["_date", yield_col])

    if data.empty:
        raise ValueError("indicator.xls 中没有可用的日期/股息率数据")

    # 原始文件按日期倒序（最新在前）；升序排序后再取最后一行，保证取到最新一条。
    data = data.sort_values("_date")
    row = data.iloc[-1]

    date_str = row["_date"].strftime("%Y-%m-%d")
    yield2 = float(row[yield_col])
    return date_str, yield2


def format_report() -> str:
    """生成一段可直接推送的文本报告。"""
    date_str, yield2 = get_latest()
    return (
        f"{INDEX_NAME}指数（{INDEX_CODE}）股息率\n"
        f"日期：{date_str}\n"
        f"股息率2（计算用股本）：{yield2:.2f}%"
    )


def run() -> str:
    """每日工作流入口。"""
    return format_report()


if __name__ == "__main__":
    print(run())
