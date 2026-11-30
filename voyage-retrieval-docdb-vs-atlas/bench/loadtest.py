"""Async load test: fixed target QPS with bounded concurrency."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any


async def run_load_test(
    retrieve: Callable[[dict], dict],
    queries: list[dict],
    concurrency: int,
    target_qps: float,
    duration_s: int,
) -> dict[str, Any]:
    """Drive `retrieve` at target_qps for duration_s with at most
    `concurrency` in-flight calls. Returns throughput and latency stats."""
    latencies: list[float] = []
    errors = 0
    interval = 1.0 / target_qps if target_qps > 0 else 0.0
    lock = asyncio.Lock()
    stop_at = time.monotonic() + duration_s

    async def worker(idx_q: tuple[int, dict]):
        nonlocal errors
        _, q = idx_q
        t0 = time.perf_counter()
        try:
            await asyncio.to_thread(retrieve, q)
        except Exception:  # noqa: BLE001
            async with lock:
                errors += 1
        async with lock:
            latencies.append(time.perf_counter() - t0)

    queue: asyncio.Queue[tuple[int, dict]] = asyncio.Queue()

    async def producer():
        i = 0
        while time.monotonic() < stop_at:
            t_send = time.monotonic()
            await queue.put((i, queries[i % len(queries)]))
            i += 1
            delay = t_send + interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
        await queue.put((None, None))  # sentinel

    async def consumer():
        while True:
            item = await queue.get()
            if item[0] is None:
                return
            await worker(item)

    consumers = [asyncio.create_task(consumer()) for _ in range(concurrency)]
    prod = asyncio.create_task(producer())
    await prod
    await asyncio.gather(*consumers)

    lat_sorted = sorted(latencies)
    n = len(lat_sorted)

    def pct(p):
        return lat_sorted[min(n - 1, round(p / 100 * (n - 1)))] if n else 0.0

    return {
        "sent": n,
        "completed": n,
        "errors": errors,
        "error_rate": errors / n if n else 0.0,
        "throughput_qps": n / duration_s if duration_s else 0.0,
        "latency_p50_s": pct(50),
        "latency_p90_s": pct(90),
        "latency_p95_s": pct(95),
        "latency_p99_s": pct(99),
        "concurrency": concurrency,
        "target_qps": target_qps,
        "duration_s": duration_s,
    }
