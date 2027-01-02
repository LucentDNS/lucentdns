# -*- coding: utf-8 -*-
"""裁决层：拦截库与例外库对撞。

三条规则，全部基于 AdGuard 的真实语义：
  1. 例外永远优先于拦截（与规则顺序无关）→ 所以被例外覆盖的拦截规则是**死规则**，
     留着只会让计数虚高、让用户以为自己被保护了。这里直接摘掉并记账。
  2. @@||a.com^ 放行的是 a.com **及其全部子域**（不是单主机）→ 必须统计它吞掉了
     多少条拦截规则，吞太多的标成 wide-allow 交人复核。
  3. ||a.com^ 拦截 a.com 及其全部子域 → 子域规则是冗余的，默认只统计不删，
     由 --subsumption 显式开启才合并。
"""

import collections


def _suffix_map(domains):
    idx = collections.defaultdict(set)
    for d in domains:
        parts = d.split(".")
        for i in range(len(parts) - 1):
            idx[".".join(parts[i:])].add(d)
    return idx


def resolve(buckets, wide_allow_threshold=20, subsumption=False):
    block = dict(buckets["block"])
    allow = dict(buckets["allow"])
    audit = {
        "exact_conflict": [],
        "covered_by_exception": [],
        "wide_allow": [],
        "subsumption_removable": 0,
        "subsumption_examples": [],
        "subsumption_removed": 0,
    }

    # ---- 1/2 例外优先：把被例外覆盖的拦截规则全部摘掉
    block_idx = _suffix_map(block.keys())
    covered = collections.defaultdict(list)
    for a in sorted(allow):
        victims = block_idx.get(a, set())
        if not victims:
            continue
        covered[a] = sorted(victims)
        if len(victims) >= wide_allow_threshold:
            audit["wide_allow"].append((a, len(victims)))
        for v in victims:
            audit["exact_conflict" if v == a else "covered_by_exception"].append(
                (v, a, v.count(".") - a.count(".")))

    for a, victims in covered.items():
        for v in victims:
            block.pop(v, None)

    # ---- 3 子域冗余
    block_idx = _suffix_map(block.keys())
    removable = []
    for d in sorted(block):
        if "*" in d:
            continue
        parts = d.split(".")
        for i in range(1, len(parts) - 1):
            parent = ".".join(parts[i:])
            if parent in block and "*" not in parent:
                removable.append((d, parent))
                break
    audit["subsumption_removable"] = len(removable)
    audit["subsumption_examples"] = removable[:30]
    if subsumption:
        for d, _p in removable:
            block.pop(d, None)
        audit["subsumption_removed"] = len(removable)

    return {"block": block, "allow": allow, "audit": audit}
