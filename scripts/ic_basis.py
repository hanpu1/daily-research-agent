#!/usr/bin/env python3
"""IC 贴水测算（中证500，分红矫正，代理数据）。"""

from __future__ import annotations

import requests

DATA_URL = "https://hanpu1.github.io/cffex-basis/data/latest.json"
TIMEOUT_SECONDS = 15
TITLE = "IC贴水测算（中证500，分红矫正，代理数据）"
FOOTER = (
    "说明：矫正年化已扣期内估算分红；分位越高表示当前越贴水；"
    "年化按365自然日、不扣无风险利率；"
    "数据来自 cffex-basis，代理监测，非官方确认。"
)


def _format_ann(value: object) -> str:
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value) * 100:.2f}%"
    except (TypeError, ValueError):
        return "—"


def _format_hist(value: object) -> str:
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value):.1f}%"
    except (TypeError, ValueError):
        return "—"


def run() -> str:
    """每日工作流入口，返回 IC 贴水文本报告。"""
    try:
        resp = requests.get(DATA_URL, timeout=TIMEOUT_SECONDS)
        resp.raise_for_status()
        data = resp.json()

        products = data.get("products")
        if not isinstance(products, list):
            raise ValueError("JSON 中缺少 products 列表")

        ic_product = next(
            (
                product
                for product in products
                if isinstance(product, dict) and product.get("code") == "IC"
            ),
            None,
        )
        if ic_product is None:
            raise ValueError("未找到 code == 'IC' 的产品")

        contracts = ic_product.get("contracts")
        if not isinstance(contracts, list) or not contracts:
            raise ValueError("IC 产品缺少 contracts 数据")

        lines = [TITLE]
        for contract in contracts:
            if not isinstance(contract, dict):
                continue
            label = str(contract.get("label") or "")
            code = str(contract.get("code") or "")
            lines.append(
                f"{label} {code}："
                f"矫正年化{_format_ann(contract.get('corr_ann_365'))}｜"
                f"未矫正{_format_ann(contract.get('raw_ann_365'))}｜"
                f"近3年分位{_format_hist(contract.get('hist_pct'))}"
            )

        lines.append(FOOTER)
        return "\n".join(lines)
    except Exception as exc:
        return f"【IC贴水】数据获取失败：{exc}"


if __name__ == "__main__":
    print(run())
