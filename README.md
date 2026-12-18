# Silent-Recovery-Probe: code, prompts and a synthetic trace set

Companion release for *What the Success Rate Hides* (KDD 2027, ADS track). It contains everything needed to rerun
the measurement on a deployment of your own, and to run it end to end on a synthetic trace set that has the
production schema but no production data. Raw traces of the studied deployment are not released.

## Contents
- `pipeline/`: the scripts behind the paper's numbers. `stats.py` (dashboard, execution and output rates),
  `replication.py` (masking factor per disjoint cell, inverted Wilson score intervals), `cron_probe.py` and
  `probe_replay.py` (schedule inference and legacy retrospective summary), `playbook_backtest.py`,
  `sample_annotation.py`, `sample_ext.py`, `sample_ext3.py` (the three stratified sampling batches, seeds 42/43/44),
  `annotate_llm.py`, `annotate_ext*.py` (Tier-1 LLM annotator), `excerpt_rct*.py` (600 vs 2,000-character excerpt
  experiment), `replication_illusion.py` (illusion share per cell), `silence_detector.py`, `saturation.py`
  (saturation stopping rule), `kappa.py`, `parse.py` (trace to row), `lf_client.py` (Langfuse client with an
  offline mode).
- Camera-ready additions (all read-only on `data/turns.db` and `annotation/`): `q1_design_weighted.py` (Q1 primary
  estimate, design-weighted over the traffic class x calendar-week strata, with its standard error),
  `q1_poststratified.py` (Q1 sensitivity analysis by input provenance), `request_level.py` (collapsing automatic
  re-runs into requests), `request_boot.py` (per-request factor with day-block bootstrap intervals),
  `dashboard_share.py` (request-level shares relative to the dashboard rule), `probe_forward_replay.py` (strictly
  forward-in-time probe replay: recall, alerts, detection delay).
- `checks/fab_detect_v2.py`: the number-provenance check that compares each reported number with the turn's tool
  outputs (deterministic; no LLM).
- `codebook/`: Appendix A (English), the delivery-line clarification and the original codebook (Chinese), and
  Appendix E (probe schedule inference).
- `prompts/`: the Tier-1 annotator prompt and the rules and label definitions given to the independent experts
  (Chinese, as used).
- `synthetic/`: `make_synthetic.py` writes a synthetic `data/turns.db` (about 70K turns over 49 days) and the
  matching trace outputs; `make_synthetic_labels.py` writes annotation files for the sampled batches that follow
  the three-tier protocol.
- `tables/`: per-cell tables from the studied deployment (aggregates only): masking factor per cell, illusion share
  per cell, and the Q1 strata by input provenance.

## Run on synthetic data
Python 3.8+, standard library only.

    mkdir -p analysis && python3 synthetic/make_synthetic.py
    cd pipeline
    python3 stats.py > ../analysis/stats.json
    python3 replication.py && python3 cron_probe.py && python3 probe_replay.py && python3 playbook_backtest.py
    python3 sample_annotation.py && python3 sample_ext.py && python3 sample_ext3.py
    cd .. && python3 synthetic/make_synthetic_labels.py && cd pipeline
    python3 replication_illusion.py && python3 silence_detector.py && python3 saturation.py
    python3 q1_design_weighted.py && python3 q1_poststratified.py
    python3 request_level.py && python3 request_boot.py && python3 dashboard_share.py
    python3 probe_forward_replay.py

Results are written to `analysis/`. The synthetic rates are set near the paper's, not equal to them.

For Table 3 use pipeline/probe_forward_replay.py. The median per check includes zero-alert dates. The conditional median covers only checks with alerts. The legacy probe_replay.py uses hindsight windows. Its lag is measured from window closure. Week keys named by_iso_week use %W (Monday-based, week 00 before the first Monday).

## Run on your own deployment
Build `data/turns.db` with the 24-column schema in `pipeline/parse.py`. To sample from Langfuse, set `LF_HOST`,
`LF_PK`, `LF_SK`. To run the Tier-1 annotator, set `LLM_ENDPOINT` (any OpenAI-compatible chat-completions URL),
`LLM_API_KEY` and `LLM_MODEL`.
