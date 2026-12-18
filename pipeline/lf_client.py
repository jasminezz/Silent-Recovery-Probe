#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Langfuse REST client.
Online: set LF_HOST, LF_PK, LF_SK (and optionally LF_PROXY) to read traces from your own Langfuse.
Offline (default when LF_HOST is unset): serves traces from data/synthetic_traces.json, written by
synthetic/make_synthetic.py, so the sampling scripts run without any external system."""
import base64
import json
import os
import urllib.parse
import urllib.request

HOST = os.environ.get("LF_HOST", "")
PK = os.environ.get("LF_PK", "")
SK = os.environ.get("LF_SK", "")
PROXY = os.environ.get("LF_PROXY", "")
OFFLINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "synthetic_traces.json")
_store = None


def _offline(path, params):
    global _store
    if _store is None:
        _store = json.load(open(OFFLINE, encoding="utf-8"))
    if path.startswith("/api/public/traces/"):
        t = _store[path.rsplit("/", 1)[1]]
        return {"output": t["output"]}
    if path == "/api/public/observations":
        n = _store[params["traceId"]].get("n_generations", 0)
        return {"data": [{"type": "GENERATION", "model": "synthetic-model"}] * n}
    raise KeyError("offline mode serves only traces/<id> and observations?traceId=")


def api(path, **params):
    if not HOST:
        return _offline(path, params)
    url = HOST.rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
    auth = base64.b64encode(("%s:%s" % (PK, SK)).encode()).decode()
    handler = urllib.request.ProxyHandler({"http": PROXY, "https": PROXY} if PROXY else {})
    req = urllib.request.Request(url, headers={"Authorization": "Basic " + auth})
    with urllib.request.build_opener(handler).open(req, timeout=60) as r:
        return json.loads(r.read().decode())
