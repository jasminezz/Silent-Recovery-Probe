#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe-derived availability (支柱3): 定时任务当免费合成探针 (T-probe).

原理: 每个 cron 任务有稳定节律 (median inter-arrival gap)。任务活跃期内
(首次执行→末次执行) 出现 gap > TOL×median 的空洞 = 漏发 = 系统不可用窗口。
只做回溯分析, 不触生产。

保守假设 (论文如实写):
- 只统计活跃期内的空洞 (任务上线前/退订后不算) → availability 偏乐观上界
- 任务需 >=MIN_RUNS 次执行且 median gap 稳定才纳入
"""
import json
import sqlite3
import os
import sys
from datetime import datetime

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DB_PATH = os.path.join(BASE, "data", "turns.db")
OUT = os.path.join(BASE, "analysis", "probe_availability.json")

MIN_RUNS = 5
TOL = 1.8  # gap 超过 median 的 1.8 倍视为漏发洞
BURST = 1800.0  # 30 分钟内的连发合并为一次"调度点火"(一次任务可发多条消息)

import re as _re


def task_name_from_q(q):
    """从 q 重提任务名 (贪婪到最后一个']', 修复内层[工号]截断 parse.py 的问题)."""
    m = _re.match(r"\[cron:[0-9a-f-]+\s+(.*)\]", (q or "")[:200])
    return m.group(1).strip() if m else ""


def collapse_bursts(epochs, window=BURST):
    """同一 window 内的执行合并为一次点火, 取首个时刻."""
    es = sorted(epochs)
    out = []
    for e in es:
        if not out or e - out[-1] > window:
            out.append(e)
    return out


CLUSTER_FACTOR = 1.45   # gap 聚类的相对宽度
MIN_CLASS = 3           # 间隔类出现 >=3 次才算调度结构
GAP_CAP = 7 * 86400.0   # 超过 7 天的空洞按任务生命周期变化处理, 不计漏发


def _median(v):
    s = sorted(v)
    return s[len(s) // 2]


MIN_COVERAGE = 0.10     # 调度类还需覆盖 >=10% 的总间隔时间 (踢掉试跑爆发类)


def _gap_classes(gaps):
    """排序后贪心聚类; 返回 [(median, count, coverage)], 按 median 升序."""
    total = sum(gaps) or 1.0
    clusters = []
    for g in sorted(gaps):
        if clusters and g <= _median(clusters[-1]) * CLUSTER_FACTOR:
            clusters[-1].append(g)
        else:
            clusters.append([g])
    return [(_median(c), len(c), sum(c) / total) for c in clusters]


def analyze_task(epochs):
    """epochs: 该任务全部执行时刻(秒) → 节律与漏发分析; 点火次数不足返回 None.

    模型: 重复出现(>=MIN_CLASS 次)的间隔类 = 调度结构(自动吸收夜间/周末/多时段休息与试跑期);
    不属于任何调度类的长 gap = 疑似不可用, 按最近的调度类折算漏发次数。
    """
    es = collapse_bursts(epochs)
    if len(es) < 3:
        return None
    gaps = [b - a for a, b in zip(es, es[1:])]
    classes = _gap_classes(gaps)
    schedule = [c for c in classes if c[1] >= MIN_CLASS and c[2] >= MIN_COVERAGE]
    if not schedule:  # 历史太短: 退化为时间覆盖最大的类
        schedule = [max(classes, key=lambda c: c[2])]
    base = schedule[0][0]  # 最小调度间隔 = 基础节律

    def in_schedule(g):
        return any(m / CLUSTER_FACTOR <= g <= m * CLUSTER_FACTOR for m, _, _ in schedule)

    missed, windows = 0, []
    for a, b in zip(es, es[1:]):
        gap = b - a
        if in_schedule(gap) or gap > GAP_CAP:
            continue
        cands = [m for m, _, _ in schedule if m <= gap * CLUSTER_FACTOR]
        c = max(cands) if cands else base
        k = int(round(gap / c)) - 1
        if k > 0:
            missed += k
            windows.append({"from": a, "to": b, "missed": k})
    observed = len(es)
    expected = observed + missed
    return {"runs": observed, "median_gap": base,
            "schedule_classes": [[round(m, 1), n, round(cov, 3)] for m, n, cov in schedule],
            "missed": missed, "expected": expected,
            "availability": observed / expected,
            "miss_windows": windows,
            "span_days": (es[-1] - es[0]) / 86400.0}


def main():
    db = sqlite3.connect("file:" + DB_PATH + "?mode=ro", uri=True)
    tasks = {}
    for q, epoch, suc in db.execute(
            "SELECT q, epoch, success FROM turns WHERE kind='cron'"):
        name = task_name_from_q(q)
        if not name:
            continue
        tasks.setdefault(name, {"epochs": [], "fail": 0, "n": 0})
        tasks[name]["epochs"].append(epoch)
        tasks[name]["n"] += 1
        if suc == 0:
            tasks[name]["fail"] += 1

    per_task, agg_obs, agg_exp, all_windows = {}, 0, 0, []
    for name, t in tasks.items():
        r = analyze_task(t["epochs"])
        if not r or r["runs"] < MIN_RUNS or r["span_days"] < 3:
            continue  # 点火次数(合并爆发后)不足或活跃期太短
        r["exec_fail"] = t["fail"]  # 探针执行了但 success=0 (执行级失败, 另一层信号)
        per_task[name] = r
        agg_obs += r["runs"]
        agg_exp += r["expected"]
        for w in r["miss_windows"]:
            all_windows.append({"task": name, **w})

    # 漏发窗口按时间聚合 (多任务同时漏发 = 强不可用信号)
    all_windows.sort(key=lambda w: w["from"])
    for w in all_windows:
        w["from_iso"] = datetime.utcfromtimestamp(w["from"]).strftime("%Y-%m-%d %H:%M")
        w["to_iso"] = datetime.utcfromtimestamp(w["to"]).strftime("%Y-%m-%d %H:%M")

    naive_ok = db.execute("SELECT COUNT(*) FROM turns WHERE kind='cron' AND success=1").fetchone()[0]
    naive_all = db.execute("SELECT COUNT(*) FROM turns WHERE kind='cron' AND success IS NOT NULL").fetchone()[0]

    result = {
        "params": {"MIN_RUNS": MIN_RUNS, "TOL": TOL},
        "tasks_analyzed": len(per_task),
        "aggregate": {"observed": agg_obs, "expected": agg_exp,
                      "missed": agg_exp - agg_obs,
                      "probe_availability": agg_obs / agg_exp if agg_exp else None},
        "naive_baseline": {"cron_success_rate": naive_ok / naive_all if naive_all else None,
                           "note": "naive=只看已执行探针的报错率, 看不见漏发"},
        "miss_windows": all_windows,
        "per_task": per_task,
    }
    with open(OUT, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    a = result["aggregate"]
    print(f"tasks: {len(per_task)} | observed {a['observed']} / expected {a['expected']} "
          f"| probe availability = {a['probe_availability']*100:.2f}%")
    print(f"naive cron success rate = {result['naive_baseline']['cron_success_rate']*100:.2f}%")
    print(f"miss windows: {len(all_windows)}")
    print("written:", OUT)


if __name__ == "__main__":
    main()
