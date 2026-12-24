#!/usr/bin/env python3
"""通过飞书自定义机器人 webhook 发送文本消息。"""

from __future__ import annotations

import json
import os
import sys

import requests

FEISHU_ENV_VAR = "FEISHU_WEBHOOK"
TIMEOUT_SECONDS = 10


def send(text: str, webhook_url: str | None = None) -> dict:
    """向飞书机器人发送一条文本消息。

    webhook 优先取参数，其次取环境变量 FEISHU_WEBHOOK。
    """
    url = webhook_url or os.environ.get(FEISHU_ENV_VAR, "").strip()
    if not url:
        raise RuntimeError(
            f"未配置飞书 webhook：请设置环境变量 {FEISHU_ENV_VAR} 或传入 webhook_url"
        )

    payload = {"msg_type": "text", "content": {"text": text}}
    resp = requests.post(url, json=payload, timeout=TIMEOUT_SECONDS)
    resp.raise_for_status()

    result = resp.json()
    # 飞书正常返回 {"code": 0, "msg": "success", ...}
    code = result.get("code", result.get("StatusCode", 0))
    if code not in (0, "0"):
        raise RuntimeError(f"飞书推送失败：{result}")
    return result


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]).strip() or sys.stdin.read().strip()
    if not message:
        raise SystemExit("用法：python push_feishu.py <文本>，或从 stdin 读取文本")
    print(json.dumps(send(message), ensure_ascii=False))
