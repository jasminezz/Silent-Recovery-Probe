#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内部复现 (T10): masking factor 在每个可独立划分的子总体里是否复现。

回答的问题不是"5.3x 准不准"(精度), 而是"换一个渠道/一段时间/一种会话形态,
这个现象还在不在"(泛化). 前者 bootstrap 也答不了新东西, 后者才是 external
validity 的直接证据。

口径与 stats.py 完全一致:
- 分母 = success IS NOT NULL (无 flag 的行剔除, 全部 3,039 行落在 kind=system)
- F_exec  = success==0
- F_naive = success==0 AND has_out==0
- masking factor = F_exec / F_naive = n_fail / final_fail

masking factor 的精确 CI (不需要 bootstrap):
  令 p = final_fail / n_fail = Pr[has_out=0 | success=0], 这是一个二项比例,
  分母 n_fail, 事件"失败且无输出"。而 factor = F_exec/F_naive = 1/p 恰好是它的
  单调变换。所以对 p 取 Wilson 区间 [pL, pU], factor 的区间就是 [1/pU, 1/pL],
  精确、封闭形式。F_naive 的事件是 F_exec 事件的子集, 两者不独立, 因此任何把
  它们当独立比率再重抽的做法(包括对全量普查值做 bootstrap)都是错的模型。
"""
import json
import math
import os
import sqlite3

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DB_PATH = os.path.join(BASE, "data", "turns.db")
OUT_JSON = os.path.join(BASE, "analysis", "replication.json")

Z = 1.959963984540054  # 95%


def wilson(k, n, z=Z):
    """二项比例的 Wilson score 区间。"""
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def cell(db, where, params=()):
    """单个子总体的三个量 + factor 的精确 CI。"""
    q = (f"SELECT COUNT(*), "
         f"SUM(CASE WHEN success=0 THEN 1 ELSE 0 END), "
         f"SUM(CASE WHEN success=0 AND has_out=0 THEN 1 ELSE 0 END) "
         f"FROM turns WHERE success IS NOT NULL AND ({where})")
    n, n_fail, final_fail = db.execute(q, params).fetchone()
    n_fail = n_fail or 0
    final_fail = final_fail or 0
    # 无 flag 的行数(仅作披露, 不进分母)
    n_noflag = db.execute(
        f"SELECT COUNT(*) FROM turns WHERE success IS NULL AND ({where})", params
    ).fetchone()[0]

    out = {
        "n": n, "n_noflag": n_noflag, "n_fail": n_fail, "final_fail": final_fail,
        "F_exec": n_fail / n if n else None,
        "F_naive": final_fail / n if n else None,
        "factor": (n_fail / final_fail) if final_fail else None,
    }
    # factor = 1/p, p = final_fail/n_fail 的 Wilson 变换
    if n_fail and final_fail:
        pL, pU = wilson(final_fail, n_fail)
        out["factor_ci"] = [1 / pU, 1 / pL]
        out["p_noout_given_fail"] = final_fail / n_fail
    else:
        out["factor_ci"] = [None, None]
        out["p_noout_given_fail"] = None
    return out


def main():
    db = sqlite3.connect(DB_PATH)
    r = {"_definition": "factor = F_exec/F_naive = n_fail/final_fail; "
                        "CI = Wilson on p=final_fail/n_fail, inverted",
         "partitions": {}}

    # --- P0: 全窗口基线(对齐论文 5.3x) ---
    r["partitions"]["window_all"] = {"ALL": cell(db, "1=1")}

    # --- P1: 流量类别 ---
    p1 = {}
    for k in ("user", "cron", "system"):
        p1[k] = cell(db, "kind=?", (k,))
    r["partitions"]["by_traffic_class"] = p1

    # --- P2: ISO 周 ---
    p2 = {}
    for (wk,) in db.execute("SELECT DISTINCT strftime('%Y-%W', date) FROM turns ORDER BY 1"):
        c = cell(db, "strftime('%Y-%W', date)=?", (wk,))
        if c["n"] >= 500:  # 与 Figure 4 的日阈值同精神, 剔除 pilot 尾巴
            p2[wk] = c
    r["partitions"]["by_iso_week"] = p2

    # --- P3: 会话形态 ---
    r["partitions"]["by_session_form"] = {
        "group": cell(db, "isGroup=1"),
        "direct": cell(db, "isGroup=0"),
    }

    # --- P4: 窗口前后半(部署规模差一个量级) ---
    mid = db.execute("SELECT MIN(date), MAX(date) FROM turns").fetchone()
    r["partitions"]["by_window_half"] = {
        "first_half": cell(db, "date < '2026-06-21'"),
        "second_half": cell(db, "date >= '2026-06-21'"),
    }
    r["_window"] = {"min_date": mid[0], "max_date": mid[1], "split": "2026-06-21"}

    # --- P5: 用户轮内, 按每日负载分位(高峰 vs 平峰) ---
    daily = dict(db.execute(
        "SELECT date, COUNT(*) FROM turns WHERE kind='user' GROUP BY date").fetchall())
    if daily:
        vals = sorted(daily.values())
        med = vals[len(vals) // 2]
        hi = [d for d, v in daily.items() if v >= med]
        lo = [d for d, v in daily.items() if v < med]
        ph = {}
        for name, days in (("high_load_days", hi), ("low_load_days", lo)):
            marks = ",".join("?" * len(days))
            ph[name] = cell(db, f"kind='user' AND date IN ({marks})", tuple(days))
            ph[name]["n_days"] = len(days)
        ph["_median_daily_user_turns"] = med
        r["partitions"]["by_daily_load_user_turns"] = ph

    # --- P6: leave-one-fault-out ---
    # 渠道/周之间的差异是不是某一个故障撑起来的? 剔除 §4.8 的 aborted 再算一遍。
    # 这是对"渠道梯度是机制"这一读法的反事实检验 —— 检验结果否定了它。
    NOAB = "(error IS NULL OR error NOT LIKE '%abort%')"
    p6 = {}
    for label, where in (("user", "kind='user'"), ("scheduled", "kind='cron'"),
                         ("system", "kind='system'"), ("ALL", "1=1")):
        full = cell(db, where)
        excl = cell(db, f"{where} AND {NOAB}")
        p6[label] = {
            "factor_all": full["factor"], "factor_excl_aborted": excl["factor"],
            "n_aborted_failures": db.execute(
                f"SELECT COUNT(*) FROM turns WHERE success=0 AND error LIKE '%abort%' "
                f"AND ({where})").fetchone()[0],
        }
    # 逐周同样做一遍(论文 §3.4 引用 W27 的 12.2x -> 5.8x)
    p6w = {}
    for (wk,) in db.execute("SELECT DISTINCT strftime('%Y-%W', date) FROM turns ORDER BY 1"):
        full = cell(db, "strftime('%Y-%W', date)=?", (wk,))
        if full["n"] < 500:
            continue
        excl = cell(db, f"strftime('%Y-%W', date)=? AND {NOAB}", (wk,))
        p6w[wk] = {"factor_all": full["factor"], "factor_excl_aborted": excl["factor"]}
    p6["_by_week"] = p6w

    r["partitions_note_p6"] = (
        "leave-one-fault-out: removing the aborted line of F8 drops the scheduled-duty "
        "factor below the user-turn factor, so the channel gradient is driven by one "
        "undiagnosed fault, not by channel attendance")
    r["leave_one_fault_out"] = p6

    # --- 复现判据 ---
    cells = []
    for pname, group in r["partitions"].items():
        for cname, c in group.items():
            if cname.startswith("_") or not isinstance(c, dict):
                continue
            if c.get("factor") and c["n"] >= 500:
                cells.append((pname, cname, c["factor"], c["factor_ci"][0]))
    r["_replication_check"] = {
        "n_cells": len(cells),
        "min_factor": min(c[2] for c in cells) if cells else None,
        "max_factor": max(c[2] for c in cells) if cells else None,
        "n_cells_ci_lower_above_1": sum(1 for c in cells if c[3] and c[3] > 1.0),
        "n_cells_ci_lower_above_2": sum(1 for c in cells if c[3] and c[3] > 2.0),
        "argmin": min(cells, key=lambda c: c[2])[:2] if cells else None,
        "argmax": max(cells, key=lambda c: c[2])[:2] if cells else None,
    }

    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)

    # --- 控制台表 ---
    print(f"{'partition':<28}{'cell':<14}{'n':>9}{'F_exec':>9}{'F_naive':>9}"
          f"{'factor':>9}{'95% CI':>18}")
    print("-" * 96)
    for pname, group in r["partitions"].items():
        for cname, c in group.items():
            if cname.startswith("_") or not isinstance(c, dict) or not c.get("factor"):
                continue
            lo, hi_ = c["factor_ci"]
            ci = f"[{lo:.1f}, {hi_:.1f}]" if lo else "—"
            print(f"{pname:<28}{cname:<14}{c['n']:>9,}{c['F_exec']*100:>8.3f}%"
                  f"{c['F_naive']*100:>8.3f}%{c['factor']:>8.1f}x{ci:>18}")
    print("-" * 96)
    print("\n--- leave-one-fault-out (F8 aborted removed) ---")
    for k, v in r["leave_one_fault_out"].items():
        if k.startswith("_"):
            continue
        fa, fe = v["factor_all"], v["factor_excl_aborted"]
        print(f"{k:<12}{fa:>6.2f}x  ->  {fe:>6.2f}x   (aborted failures: {v['n_aborted_failures']:,})")
    for wk, v in r["leave_one_fault_out"]["_by_week"].items():
        fa, fe = v["factor_all"], v["factor_excl_aborted"]
        fas = f"{fa:.1f}x" if fa else "n/a"
        fes = f"{fe:.1f}x" if fe else "n/a"
        print(f"  {wk:<10}{fas:>7}  ->  {fes:>7}")
    chk = r["_replication_check"]
    print(f"cells (n>=500): {chk['n_cells']}  |  factor range "
          f"{chk['min_factor']:.1f}x – {chk['max_factor']:.1f}x")
    print(f"cells with CI lower bound > 1.0: {chk['n_cells_ci_lower_above_1']}/{chk['n_cells']}"
          f"   > 2.0: {chk['n_cells_ci_lower_above_2']}/{chk['n_cells']}")
    print(f"min cell: {chk['argmin']}   max cell: {chk['argmax']}")
    print(f"\n→ {OUT_JSON}")


if __name__ == "__main__":
    main()
