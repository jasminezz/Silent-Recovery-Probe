#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playbook item 2 — "silence with receipts" 检测器评估 (v1 朴素 vs v2 分通道).

v1 (原): kind in (cron,system) AND latency<3s AND llm_calls<=1  —— 只抓"快得不可能"
v2: 按输入通道分类 + 无工具往返(llm_calls<=2), 因为 13 例 silent 中 10 例
    的共同结构是"协议/调度输入被一次模型调用打发掉", 而非单纯的快。

精确率在全部 799 条成功群标注样本上估计(含未被仲裁的 Tier-1 ok); 召回率对 13 例终判 silent 计。
诚实边界: 3 例真实用户请求(32.7s/59.3s/182.8s, 有真实工具工作)任何元数据规则
都抓不到 —— 报告为该检测器的固有盲区。
"""
import csv
import glob
import json
import os
import sqlite3
from collections import Counter

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DB = os.path.join(BASE, "data", "turns.db")
ANN = os.path.join(BASE, "annotation")
OUT = os.path.join(BASE, "analysis", "silence_detector.json")

db = sqlite3.connect(DB)

# ⚠️ 分母必须是全部 799 条成功群标注样本 —— batch2/3 的"LLM判ok且未被仲裁"
# 那部分正是潜在误报, 只读 adjudication_* 会漏掉它们并高估精确率(07-20 修正)。
labels = {}
def _rd(f):
    return list(csv.DictReader(open(f, encoding="utf-8-sig")))
def _gid(r):
    return r.get("id") or r.get("﻿id")
for r in _rd(f"{ANN}/labels_final.csv"):          # batch1 终判
    labels[_gid(r)] = r.get("final") or r.get("label")
for f in ("labels_llm_ext.csv", "labels_llm_ext3.csv"):  # batch2/3 Tier-1 打底
    for r in _rd(f"{ANN}/{f}"):
        labels.setdefault(_gid(r), r["label"])
for f in ("adjudication_ext.csv", "adjudication_ext3.csv"):  # 仲裁覆盖
    for r in _rd(f"{ANN}/{f}"):
        labels[_gid(r)] = r["final"]
succ = {i: l for i, l in labels.items()
        if l in ("ok", "degraded_honest") or l.startswith("silent")}
silent_ids = {i for i, l in succ.items() if l.startswith("silent")}


def channel(q):
    """按输入来源分通道 —— 决定这一轮'沉默'是否合法的关键上下文."""
    q = q or ""
    if q.startswith("System:"):
        return "D_system_reminder"
    if "Exec failed" in q or "Exec completed" in q:
        return "A_exec_notice"
    if "HEARTBEAT" in q:
        return "B_heartbeat"
    if q.startswith("[cron:"):
        return "C_scheduled"
    return "-"


NO_ROUNDTRIP = 2  # llm_calls <= 2 视为没有真正的工具往返

# ---- 全语料标记量(复核成本) ----
volume = {}
for ch, cond in [
    ("A_exec_notice", "(q LIKE '%Exec failed%' OR q LIKE '%Exec completed%')"),
    ("B_heartbeat", "q LIKE '%HEARTBEAT%'"),
    ("C_scheduled", "q LIKE '[cron:%'"),
    ("D_system_reminder", "q LIKE 'System:%'"),
]:
    volume[ch] = db.execute(
        f"SELECT count(*) FROM turns WHERE success=1 AND {cond} AND llm_calls<={NO_ROUNDTRIP}"
    ).fetchone()[0]
total_success = db.execute("SELECT count(*) FROM turns WHERE success=1").fetchone()[0]

# ---- 标注样本上的精确率/召回率 ----
ph = ",".join("?" * len(succ))
rows = db.execute(f"SELECT id,q,llm_calls,latency,kind FROM turns WHERE id IN ({ph})",
                  list(succ)).fetchall()
flagged, hits = Counter(), Counter()
v1_hits = 0
missed = []
for i, q, c, lat, kind in rows:
    ch = channel(q)
    if ch != "-" and (c or 9) <= NO_ROUNDTRIP:
        flagged[ch] += 1
        if i in silent_ids:
            hits[ch] += 1
    if i in silent_ids:
        if kind in ("cron", "system") and (lat or 99) < 3 and (c or 9) <= 1:
            v1_hits += 1
        elif ch == "-" or (c or 9) > NO_ROUNDTRIP:
            missed.append({"latency": lat, "llm_calls": c, "kind": kind,
                           "q": (q or "")[:60]})

res = {
    "v1_naive": {"rule": "cron/system AND latency<3s AND llm_calls<=1",
                 "recall": f"{v1_hits}/13", "flagged_corpus_wide": 195},
    "v2_by_channel": {
        "rule": f"protocol/scheduled input AND llm_calls<={NO_ROUNDTRIP}",
        "recall": f"{sum(hits.values())}/13",
        "per_channel": {ch: {"sample_flagged": flagged[ch], "sample_true_silent": hits[ch],
                             "precision_pct": round(100.0 * hits[ch] / flagged[ch]) if flagged[ch] else None,
                             "corpus_flagged": volume[ch],
                             "corpus_flagged_pct_of_success": round(100.0 * volume[ch] / total_success, 2)}
                        for ch in ("A_exec_notice", "B_heartbeat", "C_scheduled", "D_system_reminder")},
    },
    "blind_spot": {"n": len(missed), "cases": missed,
                   "note": "genuine user requests with real tool work; no metadata rule reaches them"},
}
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False, indent=1))
