#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扩展批次抽样 (batch 2, 2026-07-16): 在冻结库上补抽 +560 success / +240 fail.

与 batch 1 (sample_400.csv, seed=42) 的差异, 均如实写入论文:
- seed=43, 排除 batch 1 已抽中的 400 条 id
- 输出摘录 600 → 2000 字符 (batch 1 的 17× silent 高估中截断自致的部分, 在源头消除)
其余分层设计与 batch 1 完全一致 (success: kind×ISO周; fail: error类×has_out)。
"""
import csv
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_annotation as s1

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OLD_CSV = os.path.join(BASE, "annotation", "sample_400.csv")
OUT_CSV = os.path.join(BASE, "annotation", "sample_ext800.csv")
EXCERPT = 2000


def stratified_sample_excl(db, exclude, n_success, n_fail, seed):
    import random
    rng = random.Random(seed)
    cols = "id, ts, date, kind, q, error, has_out, latency, llm_calls, success"
    succ, fail = {}, {}
    for row in db.execute(f"SELECT {cols}, strftime('%Y-%W', date) FROM turns WHERE success=1"):
        if row[0] in exclude:
            continue
        succ.setdefault(f"{row[3]}|{row[10]}", []).append(row)
    for row in db.execute(f"SELECT {cols}, '' FROM turns WHERE success=0"):
        if row[0] in exclude:
            continue
        fail.setdefault(f"{s1.norm_error(row[5])}|out={row[6]}", []).append(row)
    rows = []
    for pop, strata, n in (("success", succ, n_success), ("fail", fail, n_fail)):
        for stratum, picked in s1._allocate(strata, n, rng).items():
            for r in picked:
                rows.append({"id": r[0], "ts": r[1], "date": r[2], "kind": r[3],
                             "q_trunc": (r[4] or "")[:300], "error": r[5], "has_out": r[6],
                             "latency": r[7], "llm_calls": r[8],
                             "stratum_pop": pop, "stratum": stratum})
    rng.shuffle(rows)
    return rows


def attach_outputs(rows, api):
    for i, r in enumerate(rows):
        try:
            t = api("/api/public/traces/" + r["id"])
            out = t.get("output")
            r["output_trunc"] = (out if isinstance(out, str) else str(out) or "")[:EXCERPT]
        except Exception as e:
            r["output_trunc"] = f"<FETCH_FAIL {e}>"
        if (i + 1) % 50 == 0:
            print(f"outputs {i+1}/{len(rows)}", flush=True)
    return rows


def main():
    from lf_client import api
    exclude = {r["﻿id"] if "﻿id" in r else r["id"]
               for r in csv.DictReader(open(OLD_CSV, encoding="utf-8"))}
    print("excluding batch-1 ids:", len(exclude))
    db = sqlite3.connect("file:" + s1.DB_PATH + "?mode=ro", uri=True)
    rows = stratified_sample_excl(db, exclude, n_success=560, n_fail=240, seed=43)
    print(f"sampled: {len(rows)} (success={sum(1 for r in rows if r['stratum_pop']=='success')}, "
          f"fail={sum(1 for r in rows if r['stratum_pop']=='fail')})")
    attach_outputs(rows, api)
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
