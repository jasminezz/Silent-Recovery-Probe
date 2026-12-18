#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""batch 3 flash 预标 (并发版): sample_ext3_fail400.csv → labels_llm_ext3.csv.

复用 annotate_llm 的 codebook/prompt/解析; 并发 10 worker + 95/min 限速 (模型网关限速 QPM=100)。
断点续跑: 输出文件已有的 id 跳过。
"""
import csv
import os
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import annotate_llm as a

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
IN_CSV = os.path.join(BASE, "annotation", "sample_ext3_fail400.csv")
OUT_CSV = os.path.join(BASE, "annotation", "labels_llm_ext3.csv")
WORKERS = 10
QPM = 95

_lock = threading.Lock()
_stamps = deque()


def throttle():
    """滑动窗口限速: 60s 内不超过 QPM 次."""
    while True:
        with _lock:
            now = time.time()
            while _stamps and now - _stamps[0] > 60:
                _stamps.popleft()
            if len(_stamps) < QPM:
                _stamps.append(now)
                return
            wait = 60 - (now - _stamps[0]) + 0.05
        time.sleep(max(wait, 0.05))


def label_one(row, key):
    throttle()
    return row["id"], row["stratum_pop"], a.parse_response(
        a.call_llm(a.build_prompt(row), key), row["stratum_pop"])


def main():
    key = a.load_key()
    rows = list(csv.DictReader(open(IN_CSV, encoding="utf-8-sig")))
    done = set()
    fields = ["id", "stratum_pop", "label", "consequence", "confidence", "reason"]
    if os.path.exists(OUT_CSV):
        done = {r["id"] for r in csv.DictReader(open(OUT_CSV, encoding="utf-8-sig"))}
        out = open(OUT_CSV, "a", newline="", encoding="utf-8-sig")
        w = csv.DictWriter(out, fieldnames=fields)
    else:
        out = open(OUT_CSV, "w", newline="", encoding="utf-8-sig")
        w = csv.DictWriter(out, fieldnames=fields)
        w.writeheader()
    todo = [r for r in rows if r["id"] not in done]
    print(f"todo: {len(todo)} (skip {len(done)})", flush=True)
    n, t0 = 0, time.time()
    wlock = threading.Lock()
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(label_one, r, key) for r in todo]
        for f in as_completed(futs):
            rid, pop, res = f.result()
            with wlock:
                w.writerow({"id": rid, "stratum_pop": pop, **res})
                out.flush()
                n += 1
                if n % 50 == 0:
                    rate = n / (time.time() - t0) * 60
                    print(f"labeled {n}/{len(todo)}  ({rate:.0f}/min)", flush=True)
    out.close()
    print("done, new labels:", n)


if __name__ == "__main__":
    main()
