#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Excerpt RCT 配对分析: 同一批轮次, 2,000 vs 600 字符, McNemar。

arm A (2,000 字符) = labels_llm_ext.csv 的成功群 Tier-1 标签(生产标注)
arm B (600 字符)   = labels_rct_600.csv (本实验重标, 同模型同 prompt)
ground truth       = Tier-3 终判(labels_final + adjudication_ext{,3} 覆盖)

⚠️ 终判偏向的处理: 对"Tier-1 标 ok 且从未被仲裁"的轮次, 终判继承的是 arm A 的
判断, 这会系统性偏袒 arm A。因此除全样本外, 另报**仅限实际经过 Tier-2/3 仲裁
的子集**, 该子集的终判独立于两个 arm 的 Tier-1 标签。
"""
import csv
import math
import os

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ANN = os.path.join(BASE, "annotation")
OUT = os.path.join(BASE, "analysis", "excerpt_rct.json")


def _rd(f):
    return list(csv.DictReader(open(os.path.join(ANN, f), encoding="utf-8-sig")))


def _gid(r):
    return r.get("id") or r.get("﻿id")


# --- ground truth ---
final, adjudicated = {}, set()
for r in _rd("labels_final.csv"):
    final[_gid(r)] = r.get("final") or r.get("label")
    if r.get("adjudicated") == "1":
        adjudicated.add(_gid(r))
for f in ("adjudication_ext.csv", "adjudication_ext3.csv"):
    for r in _rd(f):
        final[_gid(r)] = r["final"]
        adjudicated.add(_gid(r))

# --- arm A: 2000 字符(生产 Tier-1) ---
armA = {}
for f in ("labels_llm_ext.csv", "labels_llm_ext3.csv"):
    for r in _rd(f):
        if r["stratum_pop"] == "success":
            armA[_gid(r)] = r["label"]
            final.setdefault(_gid(r), r["label"])      # 未仲裁者以 Tier-1 打底

# --- arm B: 600 字符(本实验) ---
armB = {_gid(r): r["label_600"] for r in _rd("labels_rct_600.csv")}

pairs = [(i, armA[i], armB[i]) for i in armA if i in armB and armB[i] != "PARSE_FAIL"]


def is_silent(lab):
    return lab.startswith("silent")


def mcnemar(b, c):
    """配对检验; b+c 小用精确二项, 否则连续性校正卡方。"""
    n = b + c
    if n == 0:
        return None, 1.0, "none"
    if n < 25:
        p = sum(math.comb(n, k) for k in range(0, min(b, c) + 1)) / (2 ** n) * 2
        return None, min(1.0, p), "exact binomial"
    chi = (abs(b - c) - 1) ** 2 / n
    return chi, math.erfc(math.sqrt(chi / 2)), "chi2 (continuity-corrected)"


def analyze(subset, name):
    A_flag = sum(1 for _, a, _ in subset if is_silent(a))
    B_flag = sum(1 for _, _, b in subset if is_silent(b))
    A_false = sum(1 for i, a, _ in subset if is_silent(a) and not is_silent(final[i]))
    B_false = sum(1 for i, _, b in subset if is_silent(b) and not is_silent(final[i]))
    A_true = A_flag - A_false
    B_true = B_flag - B_false
    n_silent = sum(1 for i, _, _ in subset if is_silent(final[i]))
    # 配对 2x2, outcome = false flag
    b = sum(1 for i, a, bb in subset
            if (is_silent(bb) and not is_silent(final[i])) and not (is_silent(a) and not is_silent(final[i])))
    c = sum(1 for i, a, bb in subset
            if (is_silent(a) and not is_silent(final[i])) and not (is_silent(bb) and not is_silent(final[i])))
    chi, p, method = mcnemar(b, c)
    return {
        "name": name, "n_pairs": len(subset), "n_confirmed_silent": n_silent,
        "arm2000": {"flagged": A_flag, "false": A_false, "true": A_true,
                    "false_flag_rate": A_false / len(subset) if subset else None,
                    "precision": A_true / A_flag if A_flag else None,
                    "recall": A_true / n_silent if n_silent else None},
        "arm600": {"flagged": B_flag, "false": B_false, "true": B_true,
                   "false_flag_rate": B_false / len(subset) if subset else None,
                   "precision": B_true / B_flag if B_flag else None,
                   "recall": B_true / n_silent if n_silent else None},
        "mcnemar": {"b_only600_false": b, "c_only2000_false": c,
                    "chi2": chi, "p": p, "method": method},
    }


res = {"_design": "paired; same turns, same annotator (deepseek-v4-flash, T=0), "
                  "same codebook/prompt; sole manipulated factor = excerpt length",
       "full_sample": analyze(pairs, "all pairs (final label falls back to arm-2000 Tier-1)"),
       "adjudicated_only": analyze([p for p in pairs if p[0] in adjudicated],
                                   "Tier-2/3 adjudicated only (ground truth independent of both arms)")}
res["_parse_fail_600"] = sum(1 for r in _rd("labels_rct_600.csv") if r["label_600"] == "PARSE_FAIL")

import json
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=2)

for key in ("full_sample", "adjudicated_only"):
    d = res[key]
    print(f"\n=== {d['name']} ===")
    print(f"pairs = {d['n_pairs']},  confirmed silent = {d['n_confirmed_silent']}")
    print(f"{'arm':<14}{'flagged':>8}{'true':>6}{'false':>7}{'false-flag rate':>17}"
          f"{'precision':>11}{'recall':>9}")
    for arm, lab in (("arm2000", "2,000 char"), ("arm600", "600 char")):
        a = d[arm]
        pr = f"{a['precision']*100:.0f}%" if a["precision"] is not None else "—"
        rc = f"{a['recall']*100:.0f}%" if a["recall"] is not None else "—"
        print(f"{lab:<14}{a['flagged']:>8}{a['true']:>6}{a['false']:>7}"
              f"{a['false_flag_rate']*100:>16.1f}%{pr:>11}{rc:>9}")
    m = d["mcnemar"]
    print(f"McNemar: discordant b(only-600-false)={m['b_only600_false']}, "
          f"c(only-2000-false)={m['c_only2000_false']}, p={m['p']:.3e} [{m['method']}]")
print(f"\nPARSE_FAIL in 600-char arm: {res['_parse_fail_600']}")
print(f"→ {OUT}")
