#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心统计 (T4): turns.db → results JSON。论文 §4/§6/§7 的数字唯一来源。

口径:
- 失败 = success==0（分母 = success 非 NULL 的行）
- 未答出 final_fail = success==0 且 has_out==0
- 自愈 recovered = success==0 且 has_out==1
- 分位数 = 排序取位法 sorted[int(q*(n-1))]
"""
import json
import sqlite3
import sys
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "turns.db")


def pctile(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    return s[int(q * (len(s) - 1))]


def compute_stats(db):
    r = {}
    r["total"] = db.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
    r["by_kind"] = dict(db.execute("SELECT kind, COUNT(*) FROM turns GROUP BY kind").fetchall())
    r["dates"] = {"min": db.execute("SELECT MIN(date) FROM turns").fetchone()[0],
                  "max": db.execute("SELECT MAX(date) FROM turns").fetchone()[0]}

    # --- 失败/自愈 ---
    denom = db.execute("SELECT COUNT(*) FROM turns WHERE success IS NOT NULL").fetchone()[0]
    n_fail = db.execute("SELECT COUNT(*) FROM turns WHERE success=0").fetchone()[0]
    final_fail = db.execute("SELECT COUNT(*) FROM turns WHERE success=0 AND has_out=0").fetchone()[0]
    recovered = db.execute("SELECT COUNT(*) FROM turns WHERE success=0 AND has_out=1").fetchone()[0]
    r["fail"] = {
        "denominator": denom, "n_fail": n_fail,
        "final_fail": final_fail, "recovered": recovered,
        "rate_fail": n_fail / denom if denom else None,
        "rate_final_fail": final_fail / denom if denom else None,
        "rate_recovered_among_fail": recovered / n_fail if n_fail else None,
    }

    # --- 周趋势 (CN 日期按 ISO 周) ---
    weekly = {}
    for wk, tot, nf, ff in db.execute(
            "SELECT strftime('%Y-%W', date), COUNT(*), "
            "SUM(CASE WHEN success=0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN success=0 AND has_out=0 THEN 1 ELSE 0 END) "
            "FROM turns WHERE success IS NOT NULL GROUP BY 1 ORDER BY 1"):
        weekly[wk] = {"n": tot, "fail": nf, "final_fail": ff,
                      "rate_fail": nf / tot if tot else None}
    r["weekly"] = weekly

    # --- 延迟 ---
    lat_all = [x[0] for x in db.execute("SELECT latency FROM turns WHERE latency IS NOT NULL")]
    r["latency"] = {"n": len(lat_all), "p50": pctile(lat_all, 0.50),
                    "p95": pctile(lat_all, 0.95), "p99": pctile(lat_all, 0.99)}
    for kind in ("user", "cron", "system"):
        v = [x[0] for x in db.execute("SELECT latency FROM turns WHERE latency IS NOT NULL AND kind=?", (kind,))]
        r["latency"]["by_kind_" + kind] = {"n": len(v), "p50": pctile(v, 0.50), "p95": pctile(v, 0.95), "p99": pctile(v, 0.99)}
    v = [x[0] for x in db.execute("SELECT latency FROM turns WHERE latency IS NOT NULL AND success=0")]
    r["latency"]["fails_only"] = {"n": len(v), "p50": pctile(v, 0.50), "p95": pctile(v, 0.95),
                                  "over_185s": sum(1 for x in v if x >= 185)}

    # --- error 归并 Top ---
    r["error_top"] = [{"error": e, "n": n} for e, n in db.execute(
        "SELECT error, COUNT(*) FROM turns WHERE error != '' GROUP BY error ORDER BY 2 DESC LIMIT 40")]

    # --- 负载 ---
    daily = dict(db.execute("SELECT date, COUNT(*) FROM turns GROUP BY date ORDER BY date").fetchall())
    r["load"] = {"daily": daily, "peak": max(daily.values()) if daily else 0}

    # --- llm_calls 分布 (recovery masking 证据) ---
    dist = {str(k): v for k, v in db.execute(
        "SELECT llm_calls, COUNT(*) FROM turns WHERE llm_calls IS NOT NULL GROUP BY llm_calls ORDER BY 1")}
    mean_row = db.execute("SELECT AVG(llm_calls) FROM turns WHERE llm_calls IS NOT NULL").fetchone()
    by_outcome = {}
    for label, cond in (("ok", "success=1"), ("recovered", "success=0 AND has_out=1"), ("final_fail", "success=0 AND has_out=0")):
        row = db.execute("SELECT AVG(llm_calls), COUNT(*) FROM turns WHERE llm_calls IS NOT NULL AND " + cond).fetchone()
        by_outcome[label] = {"mean_calls": row[0], "n": row[1]}
    r["llm_calls"] = {"dist": dist, "mean": mean_row[0], "by_outcome": by_outcome}

    # --- 上下文压力 ---
    row = db.execute("SELECT SUM(truncated), COUNT(*) FROM turns WHERE truncated IS NOT NULL").fetchone()
    r["context"] = {"truncated": row[0] or 0, "n": row[1],
                    "truncated_rate": (row[0] or 0) / row[1] if row[1] else None}

    return r


if __name__ == "__main__":
    db = sqlite3.connect("file:" + DB_PATH + "?mode=ro", uri=True)
    print(json.dumps(compute_stats(db), ensure_ascii=False, indent=1))
