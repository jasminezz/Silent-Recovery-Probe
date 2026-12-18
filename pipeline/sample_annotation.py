#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标注样本分层抽样 (T5, v2 设计).

设计 (2026-07-14 修正): silent failure 按定义在 success=1 轮次中, 只抽失败样本找不到它。
- success 群体 (n_success=240): 层 = kind × ISO周 → 猎 silent failure
- fail 群体 (n_fail=160):   层 = error 归一类 × has_out → 标自愈质量 + 用户后果
层内按比例分配 (每层至少1), seed 固定可复现。输出 CSV 时按 id 回查 API 补 output 原文。
"""
import csv
import random
import sqlite3
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "turns.db")
OUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "annotation", "sample_400.csv")


def norm_error(e):
    e = (e or "").lower()
    if "idle timeout" in e:
        return "idle_timeout"
    if "abort" in e:
        return "aborted"
    if "timed out" in e:
        return "request_timeout"
    if "overflow" in e or "too large" in e:
        return "context_overflow"
    return "other"


def _allocate(strata, n, rng):
    """按比例分配 n 到各层(每层至少1, 不超过层容量), 返回 {层: 抽中行list}."""
    total = sum(len(v) for v in strata.values())
    n = min(n, total)
    alloc = {}
    for k, v in sorted(strata.items()):
        alloc[k] = min(len(v), max(1, int(n * len(v) / total)))
    # 修正到恰好 n
    while sum(alloc.values()) > n:
        k = max(alloc, key=lambda x: alloc[x])
        alloc[k] -= 1
    while sum(alloc.values()) < n:
        grow = [k for k in alloc if alloc[k] < len(strata[k])]
        if not grow:
            break
        k = max(grow, key=lambda x: len(strata[x]) - alloc[x])
        alloc[k] += 1
    out = {}
    for k, cnt in alloc.items():
        rows = sorted(strata[k], key=lambda r: r[0])  # 按 id 排序保证确定性
        out[k] = rng.sample(rows, cnt)
    return out


def stratified_sample(db, n_success=240, n_fail=160, seed=42):
    rng = random.Random(seed)
    cols = "id, ts, date, kind, q, error, has_out, latency, llm_calls, success"

    succ = {}
    for row in db.execute(f"SELECT {cols}, strftime('%Y-%W', date) FROM turns WHERE success=1"):
        succ.setdefault(f"{row[3]}|{row[10]}", []).append(row)
    fail = {}
    for row in db.execute(f"SELECT {cols}, '' FROM turns WHERE success=0"):
        fail.setdefault(f"{norm_error(row[5])}|out={row[6]}", []).append(row)

    rows = []
    for pop, strata, n in (("success", succ, n_success), ("fail", fail, n_fail)):
        for stratum, picked in _allocate(strata, n, rng).items():
            for r in picked:
                rows.append({"id": r[0], "ts": r[1], "date": r[2], "kind": r[3],
                             "q_trunc": (r[4] or "")[:300], "error": r[5], "has_out": r[6],
                             "latency": r[7], "llm_calls": r[8],
                             "stratum_pop": pop, "stratum": stratum})
    rng.shuffle(rows)  # 打乱顺序, 标注时不知层归属
    return rows


def attach_outputs(rows, api):
    for i, r in enumerate(rows):
        try:
            t = api("/api/public/traces/" + r["id"])
            out = t.get("output")
            r["output_trunc"] = (out if isinstance(out, str) else str(out) or "")[:600]
        except Exception as e:
            r["output_trunc"] = f"<FETCH_FAIL {e}>"
        if (i + 1) % 50 == 0:
            print(f"outputs {i+1}/{len(rows)}", flush=True)
    return rows


def main():
    from lf_client import api
    db = sqlite3.connect("file:" + DB_PATH + "?mode=ro", uri=True)
    rows = stratified_sample(db)
    print(f"sampled: {len(rows)} (success={sum(1 for r in rows if r['stratum_pop']=='success')}, "
          f"fail={sum(1 for r in rows if r['stratum_pop']=='fail')})")
    attach_outputs(rows, api)
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    fields = ["id", "ts", "date", "kind", "stratum_pop", "stratum", "q_trunc", "output_trunc",
              "error", "has_out", "latency", "llm_calls", "label", "consequence", "notes"]
    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            r.setdefault("label", "")
            r.setdefault("consequence", "")
            r.setdefault("notes", "")
            w.writerow(r)
    print("written:", OUT_CSV)


if __name__ == "__main__":
    main()
