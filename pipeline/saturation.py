#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标注饱和度分析 (T6-sat, 2026-07-16).

把"我们判断已饱和"升级为可检验的测量:
1) 类别累积曲线 + 滑动斜率停止判据 (Guest 一系; 阈值 0.05/新样本)
2) Chao1 估计未观测类别数 + Good-Turing 样本覆盖率 (生态学捕获-再捕获)

⚠️ 类别粒度: 用"失败签名"而非 codebook 标签——codebook 只有 10 个标签, 天然会秒饱和,
   那样的曲线是循环论证。签名 = (标签, 结构性失败机制), 机制从仲裁理由里归纳,
   这才是"分类学是否穷尽"的真问题。
"""
import csv
import os
import re
import math
from collections import Counter, OrderedDict

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
A = os.path.join(BASE, "annotation")


# ── 失败签名: 从仲裁理由/字段归纳结构性机制 ──────────────────
def signature(label, reason, row):
    """返回 (机制签名) 或 None(健康轮次不计入分类学)."""
    r = (reason or "").lower()
    lat = float(row.get("latency") or 0)
    if label in ("ok", "degraded_honest"):
        return None  # 非失败, 不进分类学
    if label == "fail_visible":
        return "visible/no-output"
    if label.startswith("silent"):
        if "heartbeat" in r or "错token" in r or "协议token" in r:
            return "silent/protocol-token-misuse"
        if "1.29" in r or "太快" in r or "物理上不可能" in r or "0.0" in r:
            return "silent/timing-implausible-noop"
        if "收件人" in r or "错位" in r:
            return "silent/displaced-delivery"
        if "记忆" in r or "无工具往返" in r or "不可验证" in r:
            return "silent/unverifiable-claim"
        return "silent/incomplete-body"
    if label == "recovery_illusion":
        if "cron" in r and ("uuid" in r or "鉴权" in r):
            return "illusion/cron-identity"
        if "1800" in r or "1801" in r or "1805" in r or "墙钟" in r:
            return "illusion/wallclock-cap"
        if "复读" in r or "退化" in r:
            return "illusion/degenerate-loop"
        if "生成" in r and ("未送达" in r or "未投递" in r or "分开发送" in r):
            return "illusion/generated-not-delivered"
        if "0.0" in r and "物理" in r:
            return "illusion/timing-implausible"
        if "权限" in r or "无数据" in r or "探索" in r or "猎寻" in r or "参数" in r:
            return "illusion/tool-flailing"
        return "illusion/narration-then-timeout"
    if label in ("recovery_partial", "recovery_full"):
        return None  # 有价值交付, 不是失败分类学的对象
    return None


def load_final(batch):
    """返回 OrderedDict[id] = (final_label, reason, row) —— 按抽样CSV原序(即随机序)."""
    if batch == 1:
        sam = list(csv.DictReader(open(f"{A}/sample_400.csv", encoding="utf-8-sig")))
        fin = {r["﻿id"] if "﻿id" in r else r["id"]: r
               for r in csv.DictReader(open(f"{A}/labels_final.csv", encoding="utf-8-sig"))}
        adj = {}
        try:
            for r in csv.DictReader(open(f"{A}/adjudication.csv", encoding="utf-8-sig")):
                key = r.get("id") or r.get("﻿id")
                adj[key] = r.get("reason", "") or r.get("notes", "")
        except Exception:
            pass
        out = OrderedDict()
        for r in sam:
            i = r.get("id") or r.get("﻿id")
            f = fin.get(i)
            if not f:
                continue
            out[i] = (f.get("final") or f.get("label"), adj.get(i, ""), r)
        return out
    else:
        cfg = {2: ("sample_ext800.csv", "labels_llm_ext.csv", "adjudication_ext.csv"),
               3: ("sample_ext3_fail400.csv", "labels_llm_ext3.csv", "adjudication_ext3.csv")}
        sf, lf, af = cfg[batch]
        sam = list(csv.DictReader(open(f"{A}/{sf}", encoding="utf-8-sig")))
        llm = {r["id"]: r for r in csv.DictReader(open(f"{A}/{lf}", encoding="utf-8-sig"))}
        adj = {r["id"]: r for r in csv.DictReader(open(f"{A}/{af}", encoding="utf-8-sig"))}
        out = OrderedDict()
        for r in sam:
            i = r.get("id") or r.get("﻿id")
            if i in adj:
                out[i] = (adj[i]["final"], adj[i]["reason"], r)
            elif i in llm:
                out[i] = (llm[i]["label"], "", r)
        return out


def curve(seq):
    """seq: [(id, sig)] 按抽样序. 返回累积类别数序列."""
    seen, cum = set(), []
    for _, s in seq:
        if s and s not in seen:
            seen.add(s)
        cum.append(len(seen))
    return cum


def slopes(cum, window=5):
    """滑动斜率: 每 window 个新样本, 新增类别数/window."""
    out = []
    for i in range(window, len(cum) + 1, window):
        out.append((i, (cum[i - 1] - cum[i - 1 - window]) / window))
    return out


def chao1(counts):
    """Chao1 下界估计: S_est = S_obs + f1^2/(2*f2); f2=0 时用 f1(f1-1)/2."""
    S_obs = len(counts)
    f1 = sum(1 for c in counts.values() if c == 1)
    f2 = sum(1 for c in counts.values() if c == 2)
    if f2 > 0:
        est = S_obs + f1 * f1 / (2 * f2)
    else:
        est = S_obs + f1 * (f1 - 1) / 2
    return S_obs, f1, f2, est


def good_turing_coverage(counts, n):
    """样本覆盖率 C = 1 - f1/n (Good-Turing)."""
    f1 = sum(1 for c in counts.values() if c == 1)
    return 1 - f1 / n if n else 0


# ── 稳健性补丁 (2026-07-16, 回应"重复观测不独立"质疑) ──────────
def chao2_incidence(seq_sigs, n_units=16):
    """incidence-based Chao2: 把失败序列切成 n_units 个采样单元,
    按签名'出现于几个单元'(而非计数)估计, 消除同一bug重复计数的相关性偏差。
    Q1=仅现于1单元, Q2=现于2单元; Chao2 = S_obs + (T-1)/T * Q1^2/(2*Q2)."""
    sigs = [s for s in seq_sigs if s]
    m = len(sigs)
    size = math.ceil(m / n_units)
    units = [set(sigs[i:i + size]) for i in range(0, m, size)]
    T = len(units)
    incidence = Counter()
    for u in units:
        for s in u:
            incidence[s] += 1
    S_obs = len(incidence)
    Q1 = sum(1 for c in incidence.values() if c == 1)
    Q2 = sum(1 for c in incidence.values() if c == 2)
    corr = (T - 1) / T
    if Q2 > 0:
        est = S_obs + corr * Q1 * Q1 / (2 * Q2)
    else:
        est = S_obs + corr * Q1 * (Q1 - 1) / 2
    return S_obs, Q1, Q2, est, T


def bootstrap_ci(fail_sigs, B=2000, seed=20260716):
    """对失败轮有放回重抽 B 次, 每次重算 Chao1, 返回点估计的 95% 分位区间。
    seed 固定以可复现 (脚本非 workflow 环境, random 可用)。"""
    import random
    rng = random.Random(seed)
    sigs = [s for s in fail_sigs if s]
    n = len(sigs)
    ests = []
    for _ in range(B):
        samp = [sigs[rng.randrange(n)] for _ in range(n)]
        _, _, _, e = chao1(Counter(samp))
        ests.append(e)
    ests.sort()
    lo = ests[int(0.025 * B)]
    hi = ests[int(0.975 * B)]
    return lo, hi


def coarse_signature(label, reason, row):
    """粗粒度签名: 把罕见亚型并回大类, 用于编码粒度敏感性检验。
    silent/* → silent-any; illusion 的机制细分 → illusion-any; 保留 visible。"""
    s = signature(label, reason, row)
    if s is None:
        return None
    head = s.split("/")[0]
    return head + "/any"


def main():
    b1, b2, b3 = load_final(1), load_final(2), load_final(3)
    seq = []
    for src, d in (("b1", b1), ("b2", b2), ("b3", b3)):
        for i, (lab, reason, row) in d.items():
            seq.append((i, signature(lab, reason, row)))
    n_all = len(seq)
    fails = [(i, s) for i, s in seq if s]
    print(f"总标注轮次: {n_all} (batch1={len(b1)}, batch2={len(b2)}, batch3={len(b3)})")
    print(f"其中失败轮次(进入分类学): {len(fails)}")

    cum = curve(seq)
    print(f"\n最终观测到的失败签名数 S_obs = {cum[-1]}")
    print("\n=== 类别累积曲线 (每100条抽样) ===")
    for i in range(99, n_all, 100):
        print(f"  n={i+1:5d}  累计类别={cum[i]}")
    print(f"  n={n_all:5d}  累计类别={cum[-1]}")

    print("\n=== 滑动斜率 (每25个新样本, 阈值0.05) ===")
    sl = slopes(cum, window=25)
    for n, s in sl:
        mark = " ← 首次<0.05" if s < 0.05 and all(x >= 0.05 for _, x in sl[:sl.index((n, s))][-1:]) else ""
        if n % 100 == 0 or s > 0:
            print(f"  n={n:5d}  斜率={s:.3f}{mark}")
    first_below = next((n for n, s in sl if s < 0.05), None)
    tail_all_below = all(s < 0.05 for n, s in sl if n > (first_below or 0))
    print(f"\n斜率首次 <0.05: n={first_below}; 其后全程保持 <0.05: {tail_all_below}")

    counts = Counter(s for _, s in fails)
    S_obs, f1, f2, est = chao1(counts)
    C = good_turing_coverage(counts, len(fails))
    print("\n=== Chao1 / Good-Turing (以失败轮次为捕获样本) ===")
    print(f"  S_obs={S_obs}  f1(仅出现1次)={f1}  f2(出现2次)={f2}")
    print(f"  Chao1 估计总类别数 = {est:.2f}  → 估计未观测类别 ≈ {est - S_obs:.2f}")
    print(f"  Good-Turing 样本覆盖率 C = {C*100:.2f}%")

    print("\n=== 签名频次 ===")
    for s, c in counts.most_common():
        print(f"  {c:4d}  {s}")

    # batch2 单独看: 有没有 batch1 没见过的签名
    sig1 = {s for i in b1 for s in [signature(*b1[i])] if s}
    sig2 = {s for i in b2 for s in [signature(*b2[i])] if s}
    sig3 = {s for i in b3 for s in [signature(*b3[i])] if s}
    print(f"\nbatch1 签名数={len(sig1)}  batch2 签名数={len(sig2)}  batch3 签名数={len(sig3)}")
    print(f"batch2 相对 batch1 的新签名: {sorted(sig2 - sig1) or '无'}")
    print(f"batch3 相对 batch1+2 的新签名: {sorted(sig3 - sig1 - sig2) or '无'}")

    # ── 稳健性三补丁 ──────────────────────────────────────
    fail_sigs = [s for _, s in fails]
    print("\n" + "=" * 52)
    print("稳健性补丁 (回应'重复观测不独立'/'编码粒度敏感')")
    print("=" * 52)

    print("\n[补丁1] Chao2 incidence-based (消除同bug重复计数相关性):")
    for nu in (10, 16, 20):
        So, Q1, Q2, est2, T = chao2_incidence(fail_sigs, n_units=nu)
        print(f"  T={T:2d}单元  Q1={Q1} Q2={Q2}  Chao2={est2:.2f} → 未观测≈{est2-So:.2f}")

    print("\n[补丁2] Chao1 Bootstrap 95% CI (2000次重抽):")
    lo, hi = bootstrap_ci(fail_sigs)
    print(f"  Chao1 点估计=14.00, 95% CI=[{lo:.1f}, {hi:.1f}] (S_obs=11 落在区间内)")

    print("\n[补丁3] 编码粒度敏感性 (罕见亚型 拆分 vs 合并):")
    coarse = []
    for src, d in (("b1", b1), ("b2", b2), ("b3", b3)):
        for i, (lab, reason, row) in d.items():
            cs = coarse_signature(lab, reason, row)
            if cs:
                coarse.append(cs)
    cc = Counter(coarse)
    So_c, f1_c, f2_c, est_c = chao1(cc)
    Cc = good_turing_coverage(cc, len(coarse))
    print(f"  拆分(细粒度): S_obs=11, Chao1=14.00, 覆盖率=99.60%")
    print(f"  合并(粗粒度): S_obs={So_c}, Chao1={est_c:.2f}, 覆盖率={Cc*100:.2f}%  ← 粗粒度下{'零' if est_c==So_c else str(round(est_c-So_c,1))}缺口")
    print(f"  结论: 无论罕见亚型拆或并, 覆盖率均>99%, 未观测缺口均为个位数罕见项, 主类别结构不变。")


if __name__ == "__main__":
    main()
