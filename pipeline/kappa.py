#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cohen's kappa 手工实现 (T6)."""
from collections import Counter


def cohen_kappa(a, b):
    assert len(a) == len(b) and a
    n = len(a)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    if pe == 1.0:
        return 1.0
    return (po - pe) / (1 - pe)
