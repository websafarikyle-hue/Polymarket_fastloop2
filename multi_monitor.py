#!/usr/bin/env python3
"""Multi-asset Polymarket fast market monitor (discovery only)."""
import os
import time
from datetime import datetime, timezone

from simmer_sdk import SimmerClient

SIMMER_API_KEY = os.environ.get("SIMMER_API_KEY", "")
LOG_FILE = "/tmp/polymarket_multi.log"
ASSETS = ["BTC", "ETH", "SOL"]
WINDOW = "5m"
MIN_TIME_REMAINING = 60
MAX_SPREAD_CENTS = 10


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")


def parse_time(time_str):
    if not time_str:
        return None
    try:
        return datetime.fromisoformat(time_str.replace("Z", "+00:00"))
    except Exception:
        return None


def event_id(m):
    return f"{getattr(m, 'id', 'unknown')}|{getattr(m, 'opens_at', 'na')}"


def classify_events(markets, now):
    current, future, past = [], [], []
    for m in markets:
        opens_at = parse_time(getattr(m, "opens_at", None))
        resolves_at = parse_time(getattr(m, "resolves_at", None))
        if not resolves_at:
            continue
        if opens_at and opens_at <= now < resolves_at:
            current.append(m)
        elif opens_at and opens_at > now:
            future.append(m)
        else:
            past.append(m)
    future.sort(key=lambda m: parse_time(getattr(m, "opens_at", None)) or datetime.max.replace(tzinfo=timezone.utc))
    return current, future, past


def scan_all():
    client = SimmerClient(api_key=SIMMER_API_KEY)
    now = datetime.now(timezone.utc)
    log(f"=== Fast market 扫盘开始 (UTC {now.strftime('%H:%M:%S')}) ===")

    tradeable_count = 0
    for asset in ASSETS:
        try:
            markets = client.get_fast_markets(asset=asset, window=WINDOW, limit=50)
            current, future, past = classify_events(markets, now)
            log(f"\n{asset}: 总计 {len(markets)} | 当前 {len(current)} | 未来 {len(future)} | 过去 {len(past)}")

            if not current:
                if future:
                    nxt = future[0]
                    next_opens = parse_time(getattr(nxt, "opens_at", None))
                    wait = int((next_opens - now).total_seconds()) if next_opens else 0
                    log(f"  ⏳ 当前无匹配 event，下一个在 {wait}s 后开启")
                    log(f"      event_id={event_id(nxt)}")
                    log(f"      {getattr(nxt, 'question', '')[:80]}")
                else:
                    log("  ⚠️ 当前与未来 event 均缺失（接口数据可能不完整）")
                continue

            for m in current:
                resolves = parse_time(getattr(m, "resolves_at", None))
                time_left = int((resolves - now).total_seconds()) if resolves else 0
                prob = getattr(m, "current_probability", None)
                spread = getattr(m, "spread_cents", None)
                reasons = []
                if getattr(m, "is_live_now", None) is False:
                    reasons.append("is_live_now=False")
                if time_left <= MIN_TIME_REMAINING:
                    reasons.append(f"time_left<={MIN_TIME_REMAINING}s")
                if spread is None or spread >= MAX_SPREAD_CENTS:
                    reasons.append(f"spread>={MAX_SPREAD_CENTS}¢")

                status = "🟢 tradeable" if not reasons else "🟡 current-but-skip"
                log(f"  {status} | event_id={event_id(m)} | YES={prob if prob is not None else 'N/A'} | spread={spread}¢ | left={time_left}s")
                log(f"      {getattr(m, 'question', '')[:80]}")
                if reasons:
                    log(f"      skip_reason={', '.join(reasons)}")
                else:
                    tradeable_count += 1
        except Exception as e:
            log(f"  ❌ {asset} 查询失败: {e}")

    if tradeable_count == 0:
        log("\n📊 结论: 当前无可交易市场")
    else:
        log(f"\n📊 结论: 发现 {tradeable_count} 个可交易候选")
    log("=== 扫盘结束 ===\n")
    return tradeable_count > 0


if __name__ == "__main__":
    scan_all()
