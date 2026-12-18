#!/usr/bin/env python3
"""Synthetic trace set in the production schema (no real data).

Writes data/turns.db (the 24-column `turns` table used by every script in pipeline/) and
data/synthetic_traces.json (output text per turn, served by pipeline/lf_client.py in offline mode).
Users, sessions, duty names, numbers and texts are all generated; no record comes from the deployment.
Rates are set to roughly match the paper's population (about half its size): per-attempt failure ~1.6%,
failed-with-output ~80% of failures, recovery illusions ~90% of output-bearing failures, a small share of
silent failures behind success flags, daily scheduled duties with occasional missed windows, and sub-agent
records without a success flag. The hidden ground-truth label of each turn is stored under "_truth" in the
traces file; synthetic/make_synthetic_labels.py turns it into annotation files after sampling.

Usage (from the release root): python3 synthetic/make_synthetic.py [--scale 0.5] [--seed 2026]"""
import argparse, json, os, random, sqlite3, uuid
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCHEMA = """CREATE TABLE turns(
    id TEXT PRIMARY KEY, ts TEXT, epoch REAL, date TEXT, hour INT,
    kind TEXT, userId TEXT, sender TEXT, sessionId TEXT,
    grp TEXT, isGroup INT, q TEXT, success INT, latency REAL,
    tok_in INT, tok_out INT, cron_name TEXT, error TEXT, has_out INT,
    llm_calls INT, llm_ms REAL, msg_count INT, hist_chars INT, truncated INT)"""
START = datetime(2026, 5, 28, tzinfo=timezone.utc) - timedelta(hours=8)   # 00:00 UTC+8
DAYS = 49
CN = timezone(timedelta(hours=8))
ERRORS = [("LLM idle timeout (180s): no response from model", .63), ("aborted", .30),
          ("request timed out", .05), ("This operation was aborted", .02)]
SITES = ["站点A", "站点B", "站点C", "站点D", "站点E", "片区F", "片区G"]
METRICS = ["损坏率", "遗失率", "客诉率", "时效达成率", "揽收率"]
ASKS = ["查一下{s}昨天的{m}", "{s}本周{m}环比怎么样", "帮我分析{s}上月的{m}", "生成{s}的{m}日报",
        "{s}的{m}为什么上升了", "列出{s}{m}最差的五个网点"]


def pick(rng, pairs):
    x = rng.random(); acc = 0
    for v, p in pairs:
        acc += p
        if x < acc:
            return v
    return pairs[-1][0]


def text_for(rng, truth, q):
    s, m = rng.choice(SITES), rng.choice(METRICS)
    v = round(rng.uniform(0.05, 3.0), 4)
    if truth in ("ok", "recovery_full"):
        return f"{s} {m}为 {v}%，环比 {round(rng.uniform(-20, 20), 1)}%。主要原因：{rng.choice(['夜间分拣量上升', '新线路切换', '天气影响'])}。"
    if truth == "degraded_honest":
        return f"{s} 的明细系统暂时查不到，以下仅基于汇总数据：{m} {v}%。"
    if truth == "recovery_partial":
        return f"已查到 {s} 的 {m} 为 {v}%，其余指标查询超时，稍后补发。"
    if truth == "recovery_illusion":
        return rng.choice(["现在我来查询数据：", "好的，我先获取相关指标，然后生成报告。", "数据已返回，现在开始生成报告："])
    if truth == "silent_incomplete":
        return "报告已生成并发送给您 ✅"
    if truth == "silent_misread":
        return f"{rng.choice(SITES)} 上周的 {rng.choice(METRICS)} 为 {v}%。"
    if truth in ("fail_visible", "none"):
        return ""
    return "HEARTBEAT_OK"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--scale", type=float, default=0.5); ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args(); rng = random.Random(a.seed)
    n_user, n_sys = int(120000 * a.scale), int(9600 * a.scale)
    n_duties = int(300 * a.scale)
    rows, traces = [], {}

    def add(epoch, kind, uid, sess, q, success, has_out, err, truth, cron_name="", isgroup=0, rid=None):
        rid = rid or str(uuid.UUID(int=rng.getrandbits(128)))
        t = datetime.fromtimestamp(epoch, timezone.utc); lt = t.astimezone(CN)
        lat = round(rng.uniform(180, 600) if err.startswith("LLM idle") else rng.lognormvariate(4.2, 0.8), 3)
        calls = 1 if truth in ("recovery_illusion", "silent_incomplete") and rng.random() < .5 else max(1, int(rng.lognormvariate(1.8, .7)))
        out = text_for(rng, truth, q)
        rows.append((rid, t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), epoch, lt.strftime("%Y-%m-%d"), lt.hour, kind, uid,
                     None, sess, None, isgroup, q, success, lat, rng.randint(5000, 90000), rng.randint(50, 4000),
                     cron_name, err, has_out, calls, lat * 800, rng.randint(1, 40), rng.randint(500, 20000), 0))
        traces[rid] = {"output": out, "_truth": truth,
                       "n_generations": calls if success is not None else 0}
        return rid

    def outcome(fail_p, noout_p, silent_mix):
        if rng.random() < fail_p:
            err = pick(rng, ERRORS)
            if rng.random() < noout_p:
                return 0, 0, err, "fail_visible"
            return 0, 1, err, pick(rng, [("recovery_illusion", .90), ("recovery_partial", .08), ("recovery_full", .02)])
        return 1, 1, "", pick(rng, silent_mix)

    users = [f"U{i:05d}" for i in range(int(16000 * a.scale))]
    groups = [f"G{i:04d}" for i in range(int(2200 * a.scale))]
    user_mix = [("ok", .975), ("degraded_honest", .02), ("silent_incomplete", .003), ("silent_misread", .002)]
    for _ in range(n_user):
        u = rng.choice(users); grp = rng.random() < .34
        sess = f"agent:main:dingtalk:group:{rng.choice(groups)}" if grp else f"agent:main:dingtalk:default:direct:{u}"
        day = rng.randrange(DAYS); ep = (START + timedelta(days=day, hours=rng.uniform(8, 21))).timestamp()
        q = rng.choice(ASKS).format(s=rng.choice(SITES), m=rng.choice(METRICS))
        s, o, e, tr = outcome(.0114, .22, user_mix)
        add(ep, "user", u, sess, q, s, o, e, tr, isgroup=int(grp))
        if s == 0 and rng.random() < .5:                       # automatic re-run on a fallback model ~3 s later
            s2, o2, e2, tr2 = outcome(.15, .2, user_mix)
            add(ep + (rows[-1][13] or 0) + 3, "user", u, sess, q, s2, o2, e2, tr2, isgroup=int(grp))

    cron_mix = [("ok", .96), ("degraded_honest", .015), ("silent_incomplete", .02), ("silent_misread", .005)]
    for d in range(n_duties):
        owner = rng.choice(users); job = str(uuid.UUID(int=rng.getrandbits(128)))
        name = f"[{owner}] 每日{rng.choice(SITES)}{rng.choice(METRICS)}推送"
        hh, mm = rng.choice([8, 9, 10, 12, 14, 15, 18]), rng.choice([0, 0, 0, 30])
        first = rng.randrange(0, 30); last = DAYS if rng.random() > .25 else rng.randrange(first + 6, DAYS)
        gaps = set()
        if rng.random() < .3:                                   # a missed window of 1-3 days
            g0 = rng.randrange(first + 5, max(first + 6, last - 1)); gaps |= set(range(g0, g0 + rng.randint(1, 3)))
        prompt = f"查询{rng.choice(SITES)}昨天的{rng.choice(METRICS)}并推送"
        for day in range(first, last):
            if day in gaps:
                continue
            ep = (START + timedelta(days=day, hours=hh, minutes=mm, seconds=rng.uniform(0, 40))).timestamp()
            s, o, e, tr = outcome(.062, .11, cron_mix)
            add(ep, "cron", owner, f"agent:main:cron:{job}", f"[cron:{job} {name}] {prompt}", s, o, e, tr, cron_name=name)

    sys_mix = [("ok", .93), ("silent_misread", .05), ("silent_incomplete", .02)]
    for _ in range(n_sys):
        u = rng.choice(users); day = rng.randrange(DAYS)
        ep = (START + timedelta(days=day, hours=rng.uniform(0, 24))).timestamp()
        if rng.random() < .32:                                  # sub-agent task records: no success flag, 32-hex id
            add(ep, "system", None, None, "", None, 0, "", "none", rid=uuid.UUID(int=rng.getrandbits(128)).hex)
            continue
        q = rng.choice(["Read HEARTBEAT.md if it exists. If nothing needs attention, reply HEARTBEAT_OK.",
                        "System (untrusted): Exec completed (job, code 0). Handle the result internally."])
        s, o, e, tr = outcome(.006, .7, sys_mix)
        add(ep, "system", u, f"agent:main:dingtalk:default:direct:{u}", q, s, o, e, tr)

    for d in ("data", "annotation", "analysis"):
        os.makedirs(os.path.join(ROOT, d), exist_ok=True)
    p = os.path.join(ROOT, "data", "turns.db")
    if os.path.exists(p):
        os.remove(p)
    db = sqlite3.connect(p); db.execute(SCHEMA)
    db.executemany("INSERT INTO turns VALUES (" + ",".join("?" * 24) + ")", rows); db.commit()
    json.dump(traces, open(os.path.join(ROOT, "data", "synthetic_traces.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(f"turns: {len(rows)}  -> {p}")


if __name__ == "__main__":
    main()
