#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Excerpt-length 受控实验 (T11b): 同一批轮次, 600 vs 2,000 字符, 配对比较。

excerpt_ab.py 是准实验(三批抽的是不同轮次, 样本构成随之变化)。本脚本把它
升级成受控实验: 取 batch 2 的成功群样本(已有 2,000 字符摘录), 把同一条轮次的
摘录截到 600 字符重标一遍。

  - 同一批轮次(配对)          - 同一标注器 deepseek-v4-flash, T=0
  - 同一 codebook/prompt      - 唯一变量: output_trunc 截断长度
  → McNemar 配对检验, ground truth = Tier-3 终判标签

方向与 batch1→batch2 的历史顺序相反(那是 600→2,000, 这里是 2,000→600),
但对照的是同一个因子, 且配对设计消除了样本构成这个 confound。

复用 annotate_llm 的 CODEBOOK/build_prompt/parse_response/call_llm —— 与生产
标注完全同一套代码路径(annotate_ext.py 亦如此)。
"""
import csv
import json
import os
import sys
import threading
import time
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import annotate_llm as a

# 与 annotate_llm.call_llm 逐字相同(同 MODEL / max_tokens=300 / temperature=0 / retries=5),
# 唯一差别是可经 HUB_PROXY 指定的代理访问模型接口。请求体不变 → 实验条件不变。
PROXY = os.environ.get("HUB_PROXY", "")


def call_llm_via_proxy(prompt, key, retries=5):
    body = json.dumps({"model": a.MODEL,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": 300, "temperature": 0}).encode()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY} if PROXY else {}))
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(a.HUB, data=body, headers={
                "Authorization": "Bearer " + key, "Content-Type": "application/json"})
            with opener.open(req, timeout=120) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        except Exception as e:
            last = e
            time.sleep(5 * (i + 1))
    raise last

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
IN_CSV = os.path.join(BASE, "annotation", "sample_ext800.csv")
OUT_CSV = os.path.join(BASE, "annotation", "labels_rct_600.csv")
EXCERPT_SHORT = 600          # 复刻 batch 1 的截断
WORKERS = 10
QPM = 95

_lock = threading.Lock()
_times = deque()


def _throttle():
    while True:
        with _lock:
            now = time.time()
            while _times and now - _times[0] > 60:
                _times.popleft()
            if len(_times) < QPM:
                _times.append(now)
                return
        time.sleep(0.5)


def main():
    key = a.load_key()
    rows = [r for r in csv.DictReader(open(IN_CSV, encoding="utf-8-sig"))
            if r["stratum_pop"] == "success"]

    done = set()
    if os.path.exists(OUT_CSV):
        for r in csv.DictReader(open(OUT_CSV, encoding="utf-8-sig")):
            done.add(r.get("id") or r.get("﻿id"))
    todo = [r for r in rows if (r.get("id") or r.get("﻿id")) not in done]
    print(f"success-stratum rows: {len(rows)}  already done: {len(done)}  todo: {len(todo)}",
          flush=True)

    new = not os.path.exists(OUT_CSV)
    fh = open(OUT_CSV, "a", newline="", encoding="utf-8")
    w = csv.writer(fh)
    if new:
        w.writerow(["id", "stratum_pop", "label_600", "confidence", "reason",
                    "len_2000", "len_600"])

    def work(r):
        rid = r.get("id") or r.get("﻿id")
        full = r["output_trunc"] or ""
        short = full[:EXCERPT_SHORT]
        row600 = dict(r, output_trunc=short)
        _throttle()
        try:
            txt = call_llm_via_proxy(a.build_prompt(row600), key)
            d = a.parse_response(txt, r["stratum_pop"])
            lab, conf, reason = d["label"], d["confidence"], d["reason"]
        except Exception as e:
            lab, conf, reason = "CALL_FAIL", "low", f"{type(e).__name__}: {e}"[:200]
        return [rid, r["stratum_pop"], lab, conf, reason, len(full), len(short)]

    ok = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(work, r): r for r in todo}
        for i, f in enumerate(as_completed(futs)):
            row = f.result()
            with _lock:
                w.writerow(row)
                fh.flush()
            ok += 1
            if (i + 1) % 50 == 0:
                print(f"  {i+1}/{len(todo)}", flush=True)
    fh.close()
    print(f"done: {ok} rows → {OUT_CSV}", flush=True)


if __name__ == "__main__":
    main()
