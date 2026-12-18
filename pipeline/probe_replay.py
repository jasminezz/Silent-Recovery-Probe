#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Probe reconciliation retrospective replay (M1 / §5.1).

把 §4.4 的 expected-vs-actual 探针对账当作"每天 00:30 跑一次的日对账"在历史
trace 上回放:每个 miss-window 在其结束次日即被标记(检出延迟 ≤1 天),与实际
发现方式对比 —— 实际上这些漏发是论文分析期取证才发现的(探针分析完成于
2026-07-14, 见 FREEZE)。输出各 miss 的两种检出延迟分布。

诚实边界: 这是 retrospective replay(回放式评估), 不是上线实验; 论文文本须
明确 "had the reconciliation been running daily"。
"""
import json
import os
from datetime import date, datetime, timedelta

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SRC = os.path.join(BASE, "analysis", "probe_availability.json")
OUT = os.path.join(BASE, "analysis", "probe_replay.json")

# 实际发现日: 探针 v3 分析完成 (FREEZE_2026-07-15.md / 进度存证 07-14)
FORENSIC_DATE = date(2026, 7, 14)

data = json.load(open(SRC))
mw = data["miss_windows"]
if isinstance(mw, str):  # 兼容字符串化存储
    mw = eval(mw)  # noqa: S307 - 自家生成的 json 字段

per_day = {}
lags = []
for w in mw:
    end = datetime.fromisoformat(w["to_iso"]).date()
    n = int(w.get("missed", 1))
    per_day[str(end)] = per_day.get(str(end), 0) + n
    # replay: 次日日对账即标记; actual: 取证日才发现
    actual_lag = (FORENSIC_DATE - end).days
    lags += [max(actual_lag, 0)] * n

lags.sort()
med = lags[len(lags) // 2]
result = {
    "n_miss_firings": sum(per_day.values()),
    "n_miss_windows": len(mw),
    "replay_detection_lag_days": "<=1 (daily reconciliation, next-morning flag)",
    "actual_discovery": str(FORENSIC_DATE) + " (forensic analysis, not monitoring)",
    "actual_lag_days": {"median": med, "min": lags[0], "max": lags[-1]},
    "miss_firings_by_end_day": dict(sorted(per_day.items())),
}
json.dump(result, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(result, ensure_ascii=False, indent=1))
