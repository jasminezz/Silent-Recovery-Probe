#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内部复现 II (T10b): illusion 率 I 是否只是某一个 bug 的产物?

论文 Q2 的 I=0.914 是全体有输出失败轮的合并值。若它由单一故障(如 180s idle 墙)
主导, 那 4.9x 就是"一个 bug 的推论"而非现象。这里按互斥的错误族和流量类别
分层重算 I, 检验它在每个分层里是否独立成立。

标签合并口径与 silence_detector.py 完全一致(07-20 修正版):
  batch1 终判 → batch2/3 Tier-1 打底 → adjudication_* 仲裁覆盖。
失败群标签: recovery_full / recovery_partial / recovery_illusion / fail_visible
  I = illusion / (full + partial + illusion)   # 分母 = 有输出的失败轮
"""
import csv
import json
import math
import os
import sqlite3

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DB = os.path.join(BASE, "data", "turns.db")
ANN = os.path.join(BASE, "annotation")
OUT = os.path.join(BASE, "analysis", "replication_illusion.json")

Z = 1.959963984540054


def wilson(k, n, z=Z):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def _rd(f):
    return list(csv.DictReader(open(f, encoding="utf-8-sig")))


def _gid(r):
    return r.get("id") or r.get("﻿id")


# --- 标签合并(同 silence_detector.py) ---
labels = {}
for r in _rd(f"{ANN}/labels_final.csv"):
    labels[_gid(r)] = r.get("final") or r.get("label")
for f in ("labels_llm_ext.csv", "labels_llm_ext3.csv"):
    for r in _rd(f"{ANN}/{f}"):
        labels.setdefault(_gid(r), r["label"])
for f in ("adjudication_ext.csv", "adjudication_ext3.csv"):
    for r in _rd(f"{ANN}/{f}"):
        labels[_gid(r)] = r["final"]

REC = ("recovery_full", "recovery_partial", "recovery_illusion")
fail_labels = {i: l for i, l in labels.items() if l in REC or l == "fail_visible"}

# --- 从 turns 取每条的分层键 ---
db = sqlite3.connect(DB)
ERR_CLS = ("CASE WHEN error LIKE '%idle%' OR error LIKE '%timeout%' THEN 'idle_timeout' "
           "WHEN error LIKE '%abort%' THEN 'aborted' "
           "WHEN error LIKE '%E2BIG%' OR error LIKE '%context%' OR error LIKE '%too long%' "
           "THEN 'context' WHEN error IS NULL OR error='' THEN '(empty)' ELSE 'other' END")
meta = {}
for tid, kind, ecls, has_out, wk in db.execute(
        f"SELECT id, kind, {ERR_CLS}, has_out, strftime('%Y-%W', date) FROM turns"):
    meta[tid] = {"kind": kind, "err": ecls, "has_out": has_out, "week": wk}


def stratum_I(keyfn):
    """按 keyfn 分层, 每层算 I = illusion/(full+partial+illusion)。"""
    buckets = {}
    for tid, lab in fail_labels.items():
        m = meta.get(tid)
        if not m or lab not in REC:      # 只看有输出的失败轮
            continue
        k = keyfn(m)
        if k is None:
            continue
        b = buckets.setdefault(k, {"n": 0, "illusion": 0, "partial": 0, "full": 0})
        b["n"] += 1
        b[lab.replace("recovery_", "")] += 1
    for k, b in buckets.items():
        lo, hi = wilson(b["illusion"], b["n"])
        b["I"] = b["illusion"] / b["n"] if b["n"] else None
        b["I_ci"] = [lo, hi]
    return buckets


r = {
    "_definition": "I = recovery_illusion / (full + partial + illusion); "
                   "denominator = annotated failure turns WITH output",
    "_label_source": "labels_final + labels_llm_ext{,3} floor + adjudication_ext{,3} override",
    "pooled": None,
    "by_error_class": stratum_I(lambda m: m["err"]),
    "by_traffic_class": stratum_I(lambda m: m["kind"]),
    "by_iso_week": {k: v for k, v in stratum_I(lambda m: m["week"]).items() if v["n"] >= 30},
}

# pooled(对齐论文 0.914)
allb = stratum_I(lambda m: "ALL")["ALL"]
r["pooled"] = allb

# 复现判据
cells = [(p, c, b["I"], b["I_ci"][0], b["n"])
         for p in ("by_error_class", "by_traffic_class", "by_iso_week")
         for c, b in r[p].items() if b["n"] >= 30]
r["_replication_check"] = {
    "n_cells_n>=30": len(cells),
    "min_I": min(c[2] for c in cells) if cells else None,
    "max_I": max(c[2] for c in cells) if cells else None,
    "n_cells_ci_lower_above_50pct": sum(1 for c in cells if c[3] and c[3] > 0.5),
    "n_cells_ci_lower_above_75pct": sum(1 for c in cells if c[3] and c[3] > 0.75),
    "argmin": min(cells, key=lambda c: c[2])[:2] if cells else None,
}

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(r, f, ensure_ascii=False, indent=2)

print(f"pooled: I = {allb['I']:.3f}  ({allb['illusion']}/{allb['n']})  "
      f"CI [{allb['I_ci'][0]:.3f}, {allb['I_ci'][1]:.3f}]")
print(f"{'stratum':<22}{'cell':<16}{'n':>6}{'illus':>7}{'I':>8}{'95% CI':>18}")
print("-" * 78)
for p in ("by_error_class", "by_traffic_class", "by_iso_week"):
    for c, b in sorted(r[p].items(), key=lambda kv: -kv[1]["n"]):
        if b["n"] < 10:
            continue
        lo, hi = b["I_ci"]
        print(f"{p:<22}{c:<16}{b['n']:>6}{b['illusion']:>7}{b['I']:>8.3f}"
              f"{f'[{lo:.2f}, {hi:.2f}]':>18}")
print("-" * 78)
chk = r["_replication_check"]
print(f"cells (n>=30): {chk['n_cells_n>=30']}  |  I range "
      f"{chk['min_I']:.3f} – {chk['max_I']:.3f}")
print(f"CI lower > 0.50: {chk['n_cells_ci_lower_above_50pct']}/{chk['n_cells_n>=30']}"
      f"   > 0.75: {chk['n_cells_ci_lower_above_75pct']}/{chk['n_cells_n>=30']}")
print(f"weakest cell: {chk['argmin']}\n→ {OUT}")
