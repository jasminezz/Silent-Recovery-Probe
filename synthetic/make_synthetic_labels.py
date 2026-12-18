#!/usr/bin/env python3
"""Synthetic annotation files for the three sampled batches (run after the pipeline/sample_*.py scripts).

Mimics the paper's three-tier protocol on synthetic data: a Tier-1 label (the hidden truth with the error
pattern the paper reports: over-flagging silent failures among successes and crediting narration as partial
value among failures), Tier-2 adjudication of every flagged or low-confidence item (restores the truth), and a
human-reviewed subset. Writes the same files, with the same columns, as the study:
  batch 1: labels_llm.csv, adjudication.csv, labels_final.csv
  batch 2: labels_llm_ext.csv, adjudication_ext.csv
  batch 3: labels_llm_ext3.csv, adjudication_ext3.csv
Usage (from the release root): python3 synthetic/make_synthetic_labels.py [--seed 2026]"""
import argparse, csv, json, os, random

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ANN = os.path.join(ROOT, "annotation")


def rd(f):
    return list(csv.DictReader(open(os.path.join(ANN, f), encoding="utf-8-sig")))


def wr(f, fields, rows):
    with open(os.path.join(ANN, f), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader(); w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=int, default=2026); a = ap.parse_args()
    rng = random.Random(a.seed)
    truth = {k: v["_truth"] for k, v in json.load(open(os.path.join(ROOT, "data", "synthetic_traces.json"), encoding="utf-8")).items()}

    def tier1(t):
        if t == "ok" and rng.random() < .08:
            return "silent_incomplete", "low"
        if t == "recovery_illusion" and rng.random() < .30:
            return "recovery_partial", "high"
        return t, ("low" if rng.random() < .1 else "high")

    def flagged(lab, conf):
        return conf == "low" or lab.startswith("silent") or lab in ("recovery_partial", "recovery_full", "degraded_honest")

    for batch, (sf, lf, af) in enumerate([("sample_400.csv", "labels_llm.csv", "adjudication.csv"),
                                         ("sample_ext800.csv", "labels_llm_ext.csv", "adjudication_ext.csv"),
                                         ("sample_ext3_fail400.csv", "labels_llm_ext3.csv", "adjudication_ext3.csv")], 1):
        sam = rd(sf); llm, adj, fin = [], [], []
        for r in sam:
            i = r.get("id") or r.get("﻿id"); t = truth[i]; lab, conf = tier1(t)
            llm.append({"id": i, "stratum_pop": r["stratum_pop"], "label": lab, "consequence": "unknown", "confidence": conf, "reason": "synthetic"})
            if flagged(lab, conf):
                if batch == 1:
                    adj.append({"id": i, "flash_label": lab, "final_label": t, "changed": int(lab != t), "adj_note": "synthetic"})
                else:
                    adj.append({"id": i, "flash_label": lab, "final": t, "adj_conf": "high", "human_flag": int(rng.random() < .2), "reason": "synthetic"})
            if batch == 1:
                fin.append({"id": i, "stratum_pop": r["stratum_pop"], "flash": lab, "final": t if flagged(lab, conf) else lab,
                            "adjudicated": int(flagged(lab, conf)), "human_reviewed": int(rng.random() < .15)})
        wr(lf, ["id", "stratum_pop", "label", "consequence", "confidence", "reason"], llm)
        if batch == 1:
            wr(af, ["id", "flash_label", "final_label", "changed", "adj_note"], adj)
            wr("labels_final.csv", ["id", "stratum_pop", "flash", "final", "adjudicated", "human_reviewed"], fin)
        else:
            wr(af, ["id", "flash_label", "final", "adj_conf", "human_flag", "reason"], adj)
        print(f"batch {batch}: {len(sam)} sampled, {len(adj)} adjudicated")


if __name__ == "__main__":
    main()
