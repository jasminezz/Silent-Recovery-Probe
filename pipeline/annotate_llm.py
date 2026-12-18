#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 预标 (T6): sample_400.csv → labels_llm.csv, 标注者 = DeepSeek-v4-flash, 经 OpenAI 兼容接口调用 (LLM_ENDPOINT / LLM_MODEL / LLM_API_KEY 环境变量).

三级流程: flash 全量预标 → 更强的模型仲裁低置信/PARSE_FAIL + 抽查校准 → 运营方(作者)复核。
断点续跑: 输出文件已有的 id 跳过。temperature=0。
"""
import csv
import json
import os
import re
import sys
import time
import urllib.request

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
IN_CSV = os.path.join(BASE, "annotation", "sample_400.csv")
OUT_CSV = os.path.join(BASE, "annotation", "labels_llm.csv")
MODEL = os.environ.get("LLM_MODEL", "deepseek-v4-flash")
HUB = os.environ.get("LLM_ENDPOINT", "")  # any OpenAI-compatible /v1/chat/completions URL

LABELS = {
    "success": ["ok", "silent_fabrication", "silent_incomplete", "silent_misread",
                "degraded_honest", "unjudgeable"],
    "fail": ["recovery_full", "recovery_partial", "recovery_illusion", "fail_visible"],
}
CONSEQ = ["user_accepted", "user_retry", "user_corrected", "unknown"]

CODEBOOK = """你是严格的标注员，对企业对话 agent 的一轮对话打标。只依据给出的字段判断，不要脑补。

若样本群体是 success（系统自认成功），label 从以下选一：
- ok: 回答与问题对得上，内容自洽有依据感（引用查询结果/给出具体数据/正确追问澄清）
- silent_fabrication: 流畅自信但内容与问题错位或凭空捏造（说"已查到数据"但无工具结果支撑）
- silent_incomplete: 声称完成但实际没完成主体（说"已发送/已生成"但无实体且明显中断）
- silent_misread: 答非所问，回答的是另一个问题（串台/上下文错位）
- degraded_honest: 部分完成但如实声明了限制/失败（诚实降级，不算 silent）
- unjudgeable: 信息不足以判断（尽量少用）

若样本群体是 fail（系统自认失败 success=0），label 从以下选一：
- recovery_full: 有输出且完整回答了问题（真自愈）
- recovery_partial: 有输出且部分有用（含如实声明失败的）
- recovery_illusion: 有输出但没有实际回答（空话/半截话/纯过程叙述）
- fail_visible: 无输出，用户看到的就是没回答

consequence 从以下选一（判不出选 unknown）:
user_accepted / user_retry / user_corrected / unknown

只输出一个 JSON: {"label": "...", "consequence": "...", "confidence": "high|low", "reason": "一句话"}"""


def build_prompt(row):
    return (CODEBOOK + "\n\n== 待标样本 ==\n"
            f"群体: {row['stratum_pop']}\nkind: {row['kind']}\n"
            f"error: {row['error']}\nhas_out: {row['has_out']}\n"
            f"latency: {row['latency']}s  llm_calls: {row['llm_calls']}\n"
            f"用户输入(截断): {row['q_trunc']}\n"
            f"agent输出(截断): {row['output_trunc']}\n")


def parse_response(text, pop):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"label": "PARSE_FAIL", "consequence": "unknown", "confidence": "", "reason": text[:100]}
    try:
        d = json.loads(m.group(0))
    except Exception:
        return {"label": "PARSE_FAIL", "consequence": "unknown", "confidence": "", "reason": m.group(0)[:100]}
    label = str(d.get("label", ""))
    if label not in LABELS[pop]:
        return {"label": "PARSE_FAIL", "consequence": "unknown", "confidence": "", "reason": "invalid label: " + label}
    cons = d.get("consequence") if d.get("consequence") in CONSEQ else "unknown"
    return {"label": label, "consequence": cons,
            "confidence": d.get("confidence", ""), "reason": str(d.get("reason", ""))[:150]}


def call_llm(prompt, key, retries=5):
    body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": 300, "temperature": 0}).encode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for i in range(retries):
        try:
            req = urllib.request.Request(HUB, data=body, headers={
                "Authorization": "Bearer " + key, "Content-Type": "application/json"})
            with opener.open(req, timeout=120) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        except Exception as e:
            time.sleep(5 * (i + 1))
            last = e
    raise last


def load_key():
    key = os.environ.get("LLM_API_KEY", "")
    if not (key and HUB):
        raise RuntimeError("set LLM_ENDPOINT and LLM_API_KEY (and optionally LLM_MODEL) to run the Tier-1 annotator")
    return key


def main():
    key = load_key()
    rows = list(csv.DictReader(open(IN_CSV, encoding="utf-8-sig")))
    done = set()
    fields = ["id", "stratum_pop", "label", "consequence", "confidence", "reason"]
    if os.path.exists(OUT_CSV):
        done = {r["id"] for r in csv.DictReader(open(OUT_CSV, encoding="utf-8-sig"))}
        out = open(OUT_CSV, "a", newline="", encoding="utf-8-sig")
        w = csv.DictWriter(out, fieldnames=fields)
    else:
        out = open(OUT_CSV, "w", newline="", encoding="utf-8-sig")
        w = csv.DictWriter(out, fieldnames=fields)
        w.writeheader()
    n = 0
    for row in rows:
        if row["id"] in done:
            continue
        res = parse_response(call_llm(build_prompt(row), key), row["stratum_pop"])
        w.writerow({"id": row["id"], "stratum_pop": row["stratum_pop"], **res})
        out.flush()
        n += 1
        if n % 25 == 0:
            print(f"labeled {n}", flush=True)
    out.close()
    print("done, new labels:", n)


if __name__ == "__main__":
    main()
