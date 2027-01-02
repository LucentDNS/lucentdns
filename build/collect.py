# -*- coding: utf-8 -*-
"""归集层：把每个源的行解析后装桶，并保留逐条溯源。"""

import collections

import fetch
import rules

BUCKET_KEYS = ("block", "allow", "abp_block", "abp_allow", "cosmetic")


def empty_buckets():
    b = {k: {} for k in BUCKET_KEYS}
    b["quarantine"] = []
    b["per_source"] = collections.OrderedDict()
    return b


def collect(sources, fetched):
    buckets = empty_buckets()

    for src in sources:
        sid = src["id"]
        role = src["role"]
        path = fetched[sid]["path"]
        text = fetch.read_text(path)
        stat = collections.Counter()

        for raw in text.splitlines():
            rec = rules.parse_line(raw, sid)
            kind = rec["kind"]

            if kind in ("blank", "comment"):
                stat["comment"] += 1
                continue

            if kind == "dns":
                dom = rec["domain"]
                entry = {"wildcard": rec["wildcard"], "sources": set()}
                if role == "allow" or rec["allow"]:
                    if rec["wildcard"]:
                        buckets["quarantine"].append(
                            dict(rec, reason="wildcard-in-allow"))
                        stat["quarantined"] += 1
                        continue
                    buckets["allow"].setdefault(dom, entry)["sources"].add(sid)
                    stat["allow"] += 1
                else:
                    buckets["block"].setdefault(dom, entry)["sources"].add(sid)
                    stat["block"] += 1
                continue

            if kind == "cosmetic":
                buckets["cosmetic"].setdefault(raw.strip(), set()).add(sid)
                stat["cosmetic"] += 1
                continue

            if kind == "abp":
                line = raw.strip()
                if line.startswith("$"):
                    buckets["quarantine"].append(dict(rec, reason="modifier-only"))
                    stat["quarantined"] += 1
                    continue
                if not rules.is_valid_abp(line):
                    buckets["quarantine"].append(dict(rec, reason="bad-abp-line"))
                    stat["quarantined"] += 1
                    continue
                key = "abp_allow" if line.startswith("@@") else "abp_block"
                buckets[key].setdefault(line, set()).add(sid)
                stat[key] += 1
                continue

            # invalid
            buckets["quarantine"].append(rec)
            stat["quarantined"] += 1

        buckets["per_source"][sid] = {
            "name": src["name"], "role": role, "category": src["category"],
            "stats": dict(stat),
        }

    return buckets
