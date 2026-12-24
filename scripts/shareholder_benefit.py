#!/usr/bin/env python3
"""监测巨潮资讯“回馈/赠送”公告增量，并通过飞书推送。"""

from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

try:
    from .push_feishu import send
except ImportError:  # 直接运行 scripts/shareholder_benefit.py 时
    from push_feishu import send

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = PROJECT_ROOT / "state" / "benefit_seen.json"

SEARCH_URL = "http://www.cninfo.com.cn/new/fulltextSearch/full"
KEYWORDS = ("回馈", "赠送")
PAGE_SIZE = 30  # 巨潮 pageSize 硬上限 30
MAX_PAGES = 20
FIRST_RUN_MAX_PAGES = 1  # 首次只取最近一页建基线，避免推送历史积压
MAX_SEEN = 500
MAX_RETRIES = 4
BACKOFF_BASE_SECONDS = 2.0
REQUEST_TIMEOUT = 20
FIRST_RUN_PUSH = False  # 首次运行只建基线；改成 True 可首次也推送

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "http://www.cninfo.com.cn/new/fulltextSearch",
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
}


def _post_page(session: requests.Session, keyword: str, page_num: int) -> dict:
    data = {
        "searchkey": keyword,
        "tabName": "fulltext",
        "pageNum": str(page_num),
        "pageSize": str(PAGE_SIZE),
        "isfulltext": "false",
        "sortName": "nothing",
        "sortType": "desc",
        "isHLtitle": "false",
    }

    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        time.sleep(random.uniform(1.5, 3.0))
        try:
            resp = session.post(SEARCH_URL, data=data, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise ValueError("响应不是 JSON 对象")
            return payload
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt >= MAX_RETRIES:
                break
            backoff = (
                BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, 1)
            )
            print(
                f"巨潮请求失败（关键词={keyword}，第{page_num}页，"
                f"第{attempt}次尝试），{backoff:.1f}s 后重试：{exc}",
                file=sys.stderr,
            )
            time.sleep(backoff)

    raise RuntimeError(
        f"巨潮检索失败（关键词={keyword}，第{page_num}页）：{last_error}"
    ) from last_error


def _fetch_pages(
    session: requests.Session,
    keyword: str,
    known_ids: set[str],
    max_pages: int,
) -> list[dict]:
    announcements: list[dict] = []
    for page_num in range(1, max_pages + 1):
        payload = _post_page(session, keyword, page_num)
        page_items = payload.get("announcements") or []
        if not page_items:
            break

        announcements.extend(page_items)
        page_ids = {
            str(item.get("announcementId"))
            for item in page_items
            if item.get("announcementId")
        }
        # 结果按时间倒序；遇到已见记录说明更早的页面已处理过。
        if page_ids & known_ids:
            break

        has_more = payload.get("hasMore")
        if has_more is False or str(has_more).lower() == "false":
            break
        if len(page_items) < PAGE_SIZE:
            break
    return announcements


def _collect_new(
    session: requests.Session,
    seen_ids: set[str],
    max_pages: int,
) -> list[tuple[str, dict]]:
    new_items: list[tuple[str, dict]] = []
    new_ids: set[str] = set()
    for keyword in KEYWORDS:
        for item in _fetch_pages(session, keyword, seen_ids, max_pages):
            announcement_id = item.get("announcementId")
            if not announcement_id:
                continue
            id_str = str(announcement_id)
            if id_str in seen_ids or id_str in new_ids:
                continue
            new_ids.add(id_str)
            new_items.append((keyword, item))
    return new_items


def load_seen() -> list[str]:
    if not STATE_PATH.exists():
        return []
    try:
        payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"读取状态文件失败：{STATE_PATH}: {exc}") from exc

    if isinstance(payload, dict):
        payload = payload.get("seen_ids", payload.get("ids", []))
    if not isinstance(payload, list):
        raise RuntimeError(f"状态文件格式异常：{STATE_PATH} 应为 announcementId 列表")
    return [str(item) for item in payload if item][:MAX_SEEN]


def save_seen(ids: list[str]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp_path.write_text(
        json.dumps(ids[:MAX_SEEN], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_path.replace(STATE_PATH)


def _timestamp_ms(value: object) -> int:
    try:
        timestamp = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    # 兼容秒和毫秒时间戳
    return timestamp if timestamp >= 10_000_000_000 else timestamp * 1000


def _format_time(value: object) -> str:
    if value in (None, ""):
        return ""
    try:
        raw = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(value)
    timestamp = raw / 1000 if raw >= 10_000_000_000 else raw
    try:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return str(value)


def format_report(new_items: list[tuple[str, dict]]) -> str:
    lines = [f"巨潮“回馈/赠送”新增公告 {len(new_items)} 条："]
    for keyword, item in new_items:
        title = str(item.get("announcementTitle") or "").strip()
        sec_name = str(item.get("secName") or "").strip()
        sec_code = str(item.get("secCode") or "").strip()
        date_text = _format_time(item.get("announcementTime"))
        company = sec_name + (f"（{sec_code}）" if sec_code else "")
        meta = " ".join(part for part in (date_text, company) if part)
        lines.append(f"- [{keyword}] {meta} {title}".strip())
    return "\n".join(lines)


def _collect_new_items() -> tuple[list[tuple[str, dict]], bool, list[str]]:
    first_run = not STATE_PATH.exists()
    seen_list = load_seen()
    seen_ids = set(seen_list)

    with requests.Session() as session:
        session.headers.update(HEADERS)
        max_pages = FIRST_RUN_MAX_PAGES if first_run else MAX_PAGES
        new_items = _collect_new(session, seen_ids, max_pages)

    new_items.sort(
        key=lambda pair: _timestamp_ms(pair[1].get("announcementTime")), reverse=True
    )
    return new_items, first_run, seen_list


def _merge_seen(
    new_items: list[tuple[str, dict]],
    seen_list: list[str],
) -> list[str]:
    new_ids = [str(item.get("announcementId")) for _, item in new_items]
    new_id_set = set(new_ids)
    return new_ids + [item for item in seen_list if item not in new_id_set]


def run() -> str:
    """每日工作流入口：返回本次文本并更新 state。"""
    new_items, first_run, seen_list = _collect_new_items()

    if first_run and not FIRST_RUN_PUSH:
        report = ""
    elif not new_items:
        report = "股东回馈/赠送：今日无新增公告。"
    else:
        report = format_report(new_items)

    save_seen(_merge_seen(new_items, seen_list))
    return report


def main() -> None:
    new_items, first_run, seen_list = _collect_new_items()

    if new_items:
        if first_run and not FIRST_RUN_PUSH:
            print(
                f"首次运行：已记录 {len(new_items)} 条基准公告到 {STATE_PATH}，"
                "本次不推送（如需首次也推送，把 FIRST_RUN_PUSH 改为 True）。"
            )
        else:
            send(format_report(new_items))
            print(f"已推送 {len(new_items)} 条新增公告。")
    else:
        print("无新增公告。")

    # 推送成功后才更新 state；若 send() 抛异常，下次仍会重新尝试。
    save_seen(_merge_seen(new_items, seen_list))


if __name__ == "__main__":
    main()
