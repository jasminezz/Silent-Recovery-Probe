#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""batch 3 抽样 (2026-07-16): 仅补失败群 +400, 用于饱和判据收敛验证.

设计依据 (saturation.py 首轮结果): 成功群 800 已把 silent CI 收窄至够用, 且 ok 占 90%
纯陪跑; 而失败群的 Chao1 在 f2=1 时不稳定、斜率尾部仍有 0.04 跳点 → 只加失败群。
累计失败样本 400+400=800 条, 约占失败总体的三分之一。
seed=44, 排除 batch1+batch2 已抽 id; 摘录 2000 字符 (同 batch2)。
"""
import csv
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_annotation as s1
import sample_ext as s2

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT_CSV = os.path.join(BASE, "annotation", "sample_ext3_fail400.csv")


def main():
    from lf_client import api
    exclude = set()
    for f in ("sample_400.csv", "sample_ext800.csv"):
        for r in csv.DictReader(open(os.path.join(BASE, "annotation", f), encoding="utf-8-sig")):
            exclude.add(r.get("id") or r.get("﻿id"))
    print("excluding prior ids:", len(exclude))
    db = sqlite3.connect("file:" + s1.DB_PATH + "?mode=ro", uri=True)
    rows = s2.stratified_sample_excl(db, exclude, n_success=0, n_fail=400, seed=44)
    rows = [r for r in rows if r["stratum_pop"] == "fail"]
    print(f"sampled fail: {len(rows)}")
    s2.attach_outputs(rows, api)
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
