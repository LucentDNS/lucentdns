# -*- coding: utf-8 -*-
"""闸门层：产物出厂前的自检。

critical 不通过 → 构建失败、不进 dist、不允许发布。
warning 只记账，进 release.json 的 gates 字段，供人看。
"""

import fnmatch
import json
import os
import re

import rules

RE_DNS_LINE = re.compile(r"^\|\|[a-z0-9.*_\-]+\^$")
RE_ALLOW_LINE = re.compile(r"^@@\|\|[a-z0-9.\-]+\^$")


def _read_lines(path):
    with open(path, "r", encoding="utf-8") as f:
        return [l.rstrip("\n") for l in f]


def suffixes(domain):
    parts = domain.split(".")
    return [".".join(parts[i:]) for i in range(len(parts))]


def match_domain(domain, block_set, allow_set, block_wild=(), allow_wild=()):
    """按 AdGuard 语义判定一个域名的最终去向：例外优先。"""
    cands = suffixes(domain)
    for c in cands:
        if c in allow_set:
            return "allow", c
    for c in cands:
        for w in allow_wild:
            if fnmatch.fnmatchcase(c, w):
                return "allow", w
    for c in cands:
        if c in block_set:
            return "block", c
    for c in cands:
        for w in block_wild:
            if fnmatch.fnmatchcase(c, w):
                return "block", w
    return "pass", None


def run(dist_dir, project, resolved, counts, files, canary):
    critical, warnings = [], []
    block = resolved["block"]
    allow = resolved["allow"]

    # ---------- 1 文件存在性 + 表头
    for name in ("dns.txt", "allow.txt", "adblock.txt", "domains.txt"):
        p = os.path.join(dist_dir, name)
        if not os.path.exists(p) or os.path.getsize(p) == 0:
            critical.append(f"{name}: 缺失或为空")
            continue
        lines = _read_lines(p)
        if name != "domains.txt":
            has_abp = lines[0].startswith("[Adblock Plus 2.0]")
            if name in ("dns.txt", "allow.txt"):
                # DNS 过滤器不应带 ABP 头：该行对 DNS 引擎无意义，
                # 且会被 AdGuard Home 计入规则数，造成口径 +1
                if has_abp:
                    critical.append(f"{name}: 不应包含 ABP 表头（会造成引擎计数 +1）")
            elif not has_abp:
                critical.append(f"{name}: 缺少 ABP 表头")
            if sum(1 for l in lines if l.startswith("! Title:")) != 1:
                critical.append(f"{name}: Title 行数量不为 1")
        if len(set(lines)) != len(lines):
            dup = len(lines) - len(set(lines))
            critical.append(f"{name}: 存在 {dup} 行重复")

    # ---------- 2 dns.txt 逐行合法
    dns_lines = [l for l in _read_lines(os.path.join(dist_dir, "dns.txt"))
                 if l and not l.startswith(("!", "["))]
    bad = []
    for l in dns_lines:
        if not RE_DNS_LINE.match(l):
            bad.append(l)
            continue
        body = l[2:-1]
        probe = body.replace("*", "a")
        if not rules.RE_DOMAIN.match(probe):
            bad.append(l)
        elif probe in rules.PUBLIC_SUFFIX_2:
            bad.append(l)
    if bad:
        critical.append(f"dns.txt: {len(bad)} 条非法/公共后缀规则，例 {bad[:5]}")

    allow_lines = [l for l in _read_lines(os.path.join(dist_dir, "allow.txt"))
                   if l and not l.startswith(("!", "["))]
    bad_allow = [l for l in allow_lines if not RE_ALLOW_LINE.match(l)]
    if bad_allow:
        critical.append(f"allow.txt: {len(bad_allow)} 条非法例外，例 {bad_allow[:5]}")

    # ---------- 3 计数一致
    if len(dns_lines) != counts["dns_rules"]:
        critical.append(f"dns.txt 实际 {len(dns_lines)} 条 ≠ 统计 {counts['dns_rules']}")
    if len(allow_lines) != counts["allow_domains"]:
        critical.append(f"allow.txt 实际 {len(allow_lines)} 条 ≠ 统计 {counts['allow_domains']}")

    # ---------- 4 拦截/例外不得有交集
    inter = set(block) & set(allow)
    if inter:
        critical.append(f"拦截与例外精确冲突 {len(inter)} 条，例 {sorted(inter)[:5]}")

    # ---------- 5 公共后缀
    ps = [d for d in allow if d in rules.PUBLIC_SUFFIX_2]
    if ps:
        critical.append(f"例外库出现公共后缀 {ps[:5]}")

    # ---------- 6 canary 语义
    block_set = {d for d in block if "*" not in d}
    allow_set = set(allow)
    block_wild = [d for d in block if "*" in d]
    allow_wild = [d for d in allow if "*" in d]

    canary_rows = []
    for item in canary.get("must_block", []):
        got, why = match_domain(item["domain"], block_set, allow_set,
                                block_wild, allow_wild)
        ok = got == "block"
        canary_rows.append({"domain": item["domain"], "expect": "block",
                            "got": got, "by": why, "ok": ok,
                            "critical": item.get("critical", False),
                            "why": item.get("why", "")})
        if not ok and item.get("critical"):
            critical.append(f"canary 未拦住：{item['domain']}（{got}）")
        elif not ok:
            warnings.append(f"canary 未拦住：{item['domain']}（{got}）")

    for item in canary.get("must_allow", []):
        got, why = match_domain(item["domain"], block_set, allow_set,
                                block_wild, allow_wild)
        ok = got != "block"
        canary_rows.append({"domain": item["domain"], "expect": "allow",
                            "got": got, "by": why, "ok": ok,
                            "critical": item.get("critical", False),
                            "why": item.get("why", "")})
        if not ok and item.get("critical"):
            critical.append(f"canary 被误杀：{item['domain']}（被 {why} 拦）")
        elif not ok:
            warnings.append(f"canary 被误杀：{item['domain']}（被 {why} 拦）")

    return {
        "critical": critical,
        "warnings": warnings,
        "canary": canary_rows,
        "ok": not critical,
    }
