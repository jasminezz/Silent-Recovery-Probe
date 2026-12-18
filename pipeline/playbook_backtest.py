#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playbook item backtests (§5.1 Table 4).

对 8 条 playbook 逐条在冻结语料上回测其检测器/统计量。三类证据严格区分:
  deployed  — 窗口内真实发生的干预或事件
  backtest  — 检测器在历史 trace 上回放(明确非上线实验)
  population— 全语料统计量, 说明该条针对的失败面确实存在且可测

诚实边界: backtest 只回答"当时会标记什么", 不回答"标记后修复效果如何"。
"""
import json
import os
import sqlite3

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DB = os.path.join(BASE, "data", "turns.db")
OUT = os.path.join(BASE, "analysis", "playbook_backtest.json")

db = sqlite3.connect(DB)
q = lambda s, *a: db.execute(s, a).fetchall()
one = lambda s, *a: q(s, *a)[0]

r = {}

# item 1 — 掩盖倍数随时间漂移 => 必须持续追踪而非一次标定
wk = q("SELECT strftime('%W',date), round(100.0*sum(success=0)/count(*),2),"
       " round(100.0*sum(success=0 AND has_out=0)/count(*),2),"
       " round(1.0*sum(success=0)/nullif(sum(success=0 AND has_out=0),0),1)"
       " FROM turns WHERE date>='2026-06-09' GROUP BY 1 ORDER BY 1")
r["item1_masking_drift"] = {
    "class": "backtest",
    "weekly_exec_vs_naive_ratio": {w: ratio for w, _e, _n, ratio in wk},
    "range": [min(x[3] for x in wk), max(x[3] for x in wk)],
    "reading": "masking factor is not a constant; a one-off calibration would be "
               "off by 3x within six weeks",
}

# item 2 — 静默通道的"过快完成"检测器
susp, tot = one("SELECT sum(latency<3 AND llm_calls<=1), count(*) FROM turns"
                " WHERE kind IN ('cron','system') AND success=1")
r["item2_fast_noop_detector"] = {
    "class": "backtest",
    "flagged": susp, "population": tot, "rate_pct": round(100.0 * susp / tot, 2),
    "recall_on_adjudicated_silent": "3/13",
    "reading": "a two-field rule flags ~1% of silent-channel successes for review "
               "and catches 3 of the 13 adjudicated silent failures; cheap partial "
               "coverage, not a complete instrument",
}

# item 3 — 探针对账(回放见 probe_replay.py)+ 与未诊断故障线的重合
ab = dict(q("SELECT date, sum(error='aborted') FROM turns WHERE kind='cron'"
            " AND date>='2026-07-07' GROUP BY 1"))
r["item3_probe_reconciliation"] = {
    "class": "backtest",
    "missed_firings": 172, "miss_windows": 135,
    "actual_discovery_lag_days": [1, 13],
    "replay_flag": "next morning",
    "aborted_by_day": ab,
    "reading": "the miss cluster (Jul 8-13) coincides with an undiagnosed cron "
               "abort line; reconciliation would have pointed at it on Jul 9",
}

# item 4 — context telemetry: F5 真实 episode
r["item4_context_telemetry"] = {
    "class": "deployed",
    "detection_days_without": 5, "fix_days_once_seen": 1,
    "user_turn_failure_pre_vs_post": [0.73, 0.18],
    "context_pre_vs_post_msgs": [128, 30],
    "reading": "patch removed the user-visible symptom but never restored "
               "capacity; telemetry closes detection, not causation",
}

# item 5 — turn budget: 撞墙轮烧掉的 token
n, calls, mtok, pct = one(
    "SELECT count(*), cast(avg(llm_calls) as int), cast(sum(tok_in+tok_out)/1e6 as int),"
    " round(100.0*sum(tok_in+tok_out)/(SELECT sum(tok_in+tok_out) FROM turns),2)"
    " FROM turns WHERE success=0 AND latency>=185")
heavy = one("SELECT count(*), cast(sum(tok_in+tok_out)/1e6 as int) FROM turns"
            " WHERE success=0 AND latency>=185 AND llm_calls>20")
r["item5_turn_budget"] = {
    "class": "backtest",
    "wall_turns": n, "mean_llm_calls": calls, "tokens_Mtok": mtok,
    "share_of_all_tokens_pct": pct,
    "heavy_tail_over_20_calls": {"turns": heavy[0], "Mtok": heavy[1]},
    "reading": "turns that ended at the wall burned %s%% of all tokens spent in the "
               "window; %s of them made >20 calls before dying" % (pct, heavy[0]),
}

# item 6 — 定时任务身份: trace 层身份缺失是全量事实
cn, cnull = one("SELECT count(*), sum(userId IS NULL OR userId='') FROM turns WHERE kind='cron'")
un, unull, uids = one("SELECT count(*), sum(userId IS NULL OR userId=''), count(DISTINCT userId)"
                      " FROM turns WHERE kind='user'")
r["item6_identity_at_registration"] = {
    "class": "population",
    "cron_fires": cn, "cron_without_identity": cnull,
    "user_turns": un, "user_without_identity": unull, "user_identities": uids,
    "adjudicated_identity_specimens": 26,
    "reading": "100%% of %s scheduled firings carry no user identity at the trace "
               "layer, against %s identities on interactive turns" % (cn, uids),
}

# item 7 / item 8 — 已在 F7 / §3.2 各自量化, 此处仅登记类别
r["item7_billing_reconciliation"] = {
    "class": "deployed",
    "reading": "cross-check of ledger against traced usage caught a 2x cached-token "
               "double count; corrected unit price fell 42% overnight (F7)",
}
r["item8_llm_annotation_human_anchor"] = {
    "class": "deployed",
    "reading": "LLM-only auditing over-flagged silent failures ~6x; excerpt length "
               "halved the false rate; human anchor moved kappa 0.02 -> 0.78 (Table 2)",
}

json.dump(r, open(OUT, "w"), ensure_ascii=False, indent=1)
for k, v in r.items():
    print(k, "|", v["class"], "|", v["reading"][:90])
