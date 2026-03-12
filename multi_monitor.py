#!/usr/bin/env python3
"""Multi-asset Polymarket fast market monitor - Time-window based detection"""
import os, sys, time, json
from datetime import datetime, timezone
from simmer_sdk import SimmerClient

SIMMER_API_KEY = os.environ.get('SIMMER_API_KEY', '')
LOG_FILE = '/tmp/polymarket_multi.log'
ASSETS = ['BTC', 'ETH', 'SOL', 'XRP']

def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    with open(LOG_FILE, 'a') as f:
        f.write(line + '\n')

def parse_time(time_str):
    """Parse ISO time string to UTC datetime"""
    if not time_str:
        return None
    try:
        return datetime.fromisoformat(time_str.replace('Z', '+00:00'))
    except Exception:
        return None

def classify_events(markets, now):
    """Classify events by time window: current, future, past.

    current: opens_at <= now < resolves_at  (the event we should trade)
    future:  opens_at > now                 (upcoming events)
    past:    resolves_at <= now             (already resolved)
    """
    current, future, past = [], [], []

    for m in markets:
        opens_at = parse_time(m.opens_at) if m.opens_at else None
        resolves_at = parse_time(m.resolves_at) if m.resolves_at else None

        if not resolves_at:
            continue

        if opens_at and opens_at <= now < resolves_at:
            current.append(m)
        elif opens_at and opens_at > now:
            future.append(m)
        else:
            past.append(m)

    # Sort future by opens_at ascending (nearest first)
    future.sort(key=lambda m: parse_time(m.opens_at) or datetime.max.replace(tzinfo=timezone.utc))
    return current, future, past

def scan_all():
    client = SimmerClient(api_key=SIMMER_API_KEY)
    now = datetime.now(timezone.utc)
    log(f"=== 扫盘开始 (UTC {now.strftime('%H:%M:%S')}) ===")

    any_tradeable = False

    for asset in ASSETS:
        try:
            markets = client.get_fast_markets(asset=asset, window='5m', limit=50)
            total = len(markets)

            current, future, past = classify_events(markets, now)

            log(f"\n{asset}: 总计 {total} | 当前窗口 {len(current)} | 未来 {len(future)} | 过去 {len(past)}")

            if current:
                log(f"  ✅ 命中 {len(current)} 个当前窗口 event:")
                for m in current:
                    resolves = parse_time(m.resolves_at)
                    time_left = int((resolves - now).total_seconds()) if resolves else 0
                    prob = m.current_probability or 0.5
                    divergence = abs(prob - 0.5)

                    # Tradeable = in current window + is_live_now + enough time + tight spread
                    is_tradeable = (
                        m.is_live_now and
                        time_left > 60 and
                        (m.spread_cents or 99) < 10
                    )

                    status = "🟢 可交易" if is_tradeable else "🟡 当前窗口但不可交易"
                    log(f"    {status} | YES={prob:.1%} 偏离={divergence:.3f} | 剩余={time_left}s | 价差={getattr(m, 'spread_cents', '?')}¢")
                    log(f"      {m.question[:60]}")

                    if is_tradeable:
                        any_tradeable = True
                    else:
                        if not m.is_live_now:
                            log(f"      ⚠️ is_live_now=False (在当前时间窗口内但流动性未就绪)")
                        if time_left <= 60:
                            log(f"      ⚠️ 剩余时间不足 60s")
                        if (m.spread_cents or 99) >= 10:
                            log(f"      ⚠️ 价差过大 ({m.spread_cents}¢ >= 10¢)")
            else:
                # No current-window event — report next future event
                if future:
                    next_event = future[0]
                    next_opens = parse_time(next_event.opens_at)
                    wait_seconds = int((next_opens - now).total_seconds()) if next_opens else 0
                    log(f"  ⏳ 当前无匹配时间窗口 | 下一个 event 还需 {wait_seconds}s")
                    log(f"      opens_at: {next_event.opens_at}")
                    log(f"      {next_event.question[:60]}")
                else:
                    log(f"  ⚠️ 未找到当前或未来 event (接口返回不全或该品种暂停挂牌)")

        except Exception as e:
            log(f"  ❌ {asset} 查询失败: {e}")

    if not any_tradeable:
        log("\n📊 结论: 当前无可交易市场")
    else:
        log("\n📊 结论: 发现可交易市场 ✅")

    log(f"=== 扫盘结束 ===\n")
    return any_tradeable

if __name__ == '__main__':
    scan_all()
