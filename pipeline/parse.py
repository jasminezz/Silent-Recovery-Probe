#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace → 24 元组行解析。前 19 列口径与运营看板的采集口径一致，不得改动语义。
后 5 列为本研究新增（2026-07-14 字段审计发现，看板未采集）: llm_calls / llm_ms / msg_count / hist_chars / truncated。

列序: id, ts, epoch, date, hour, kind, userId, sender, sessionId,
      grp, isGroup, q, success, latency, tok_in, tok_out, cron_name, error, has_out,
      llm_calls, llm_ms, msg_count, hist_chars, truncated
"""
import json
import re
from datetime import datetime, timedelta

SCHEMA = """CREATE TABLE IF NOT EXISTS turns(
    id TEXT PRIMARY KEY, ts TEXT, epoch REAL, date TEXT, hour INT,
    kind TEXT, userId TEXT, sender TEXT, sessionId TEXT,
    grp TEXT, isGroup INT, q TEXT, success INT, latency REAL,
    tok_in INT, tok_out INT, cron_name TEXT, error TEXT, has_out INT,
    llm_calls INT, llm_ms REAL, msg_count INT, hist_chars INT, truncated INT)"""

NCOLS = 24


def parse_ts(ts):
    """ISO8601 UTC → epoch 秒."""
    ts = ts.split(".")[0].rstrip("Z")
    return (datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S") - datetime(1970, 1, 1)).total_seconds()


def cn_date_hour(ts):
    """UTC 时间戳 → 中国时区 (UTC+8) 的日期与小时（看板口径）."""
    dt = datetime.strptime(ts.split(".")[0].rstrip("Z"), "%Y-%m-%dT%H:%M:%S") + timedelta(hours=8)
    return dt.strftime("%Y-%m-%d"), dt.hour


def extract_q(inp):
    if not isinstance(inp, str):
        return ""
    parts = inp.split("```")
    tail = parts[-1].strip() if len(parts) > 1 else inp.strip()
    return re.sub(r"\s+", " ", tail)[:400]


def conv_info(inp):
    if not isinstance(inp, str):
        return {}
    m = re.search(r"```json\s*(\{.*?\})\s*```", inp, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            return {}
    return {}


def classify(session_id, user_id, sender):
    if ":cron:" in (session_id or ""):
        return "cron"
    if not user_id and not sender:
        return "system"
    return "user"


def row_from_trace(t):
    ts = t.get("timestamp", "")
    if not ts:
        return None
    md = t.get("metadata") or {}
    u = md.get("usage") or {}
    inp = t.get("input") or ""
    ci = conv_info(inp)
    user_id, sender = t.get("userId"), ci.get("sender")
    sid = t.get("sessionId") or ""
    kind = classify(sid, user_id, sender)
    q = extract_q(inp)
    cron_name = ""
    if kind == "cron":
        m = re.match(r"\[cron:[0-9a-f-]+\s+(.*?)\]", q)
        cron_name = m.group(1) if m else ""
    d, h = cn_date_hour(ts)
    suc = md.get("success")
    err = md.get("error") or ""
    if err:
        err = err.split(" | ")[0][:200]
    out = t.get("output")
    has_out = 1 if (isinstance(out, str) and out.strip()) else 0
    hs = md.get("historyStats") or {}
    return (t.get("id"), ts, parse_ts(ts), d, h, kind, user_id, sender, sid,
            ci.get("group_subject"), 1 if ci.get("is_group_chat") else 0, q,
            None if suc is None else (1 if suc else 0), t.get("latency"),
            u.get("input"), u.get("output"), cron_name, err, has_out,
            md.get("llmCallCount"), md.get("llmDurationMs"), md.get("messageCount"),
            hs.get("totalChars"), 1 if hs.get("truncated") else 0)
