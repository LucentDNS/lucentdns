# -*- coding: utf-8 -*-
"""产物层：把裁决结果写成四种格式 + 发布锁。

表头只用六项英文元数据（Title / Description / Version / Expires / Homepage /
License），不放统计数字；所有数字进 release.json，README 从那里读。
这样就不再出现 GOODBYEADS 那种"README 数字冻结、表头计数差 1"的问题。
"""

import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def header(project, desc, version, abp_header=True):
    """产物表头。abp_header=False 时不写 [Adblock Plus 2.0]。

    DNS 过滤器（dns.txt、allow.txt）不需要 ABP 头：该行对 DNS 引擎没有语义，
    而且 AdGuard Home 会把它当作一条规则计数，导致"引擎载入数 = 产物规则数 + 1"
    这种持续的口径困惑。adblock.txt 是 ABP 格式，必须保留。
    """
    lines = [
        f"! Title: {project['name']}",
        f"! Description: {desc}",
        f"! Version: {version}",
        f"! Expires: {project['expires']}",
        f"! Homepage: {project['homepage']}",
        f"! License: {project['license_url']}",
    ]
    if abp_header:
        lines.insert(0, "[Adblock Plus 2.0]")
    return "\n".join(lines) + "\n"


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = text.encode("utf-8")
    with open(path, "wb") as f:
        f.write(data)
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "lines": text.count("\n"),
    }


def emit(dist_dir, project, version, resolved, buckets, subsumption_sections=True):
    block = resolved["block"]
    allow = resolved["allow"]

    dns_rules = [f"||{d}^" for d in sorted(block)]
    allow_rules = [f"@@||{d}^" for d in sorted(allow)]
    dns_body = "\n".join(dns_rules) + "\n"
    allow_body = "\n".join(allow_rules) + "\n"

    files = {}

    files["dns.txt"] = _write(
        os.path.join(dist_dir, "dns.txt"),
        header(project, project["description"]["dns"], version,
               abp_header=False) + dns_body)

    files["allow.txt"] = _write(
        os.path.join(dist_dir, "allow.txt"),
        header(project, project["description"]["allow"], version,
               abp_header=False) + allow_body)

    # ---------- adblock.txt：域名规则 + 网络规则 + 元素隐藏 + 例外
    abp_block = sorted(buckets["abp_block"])
    cosmetic = sorted(buckets["cosmetic"])
    abp_allow = sorted(buckets["abp_allow"])

    parts = [header(project, project["description"]["adblock"], version)]
    parts.append("! --- domain rules ---\n")
    parts.append(dns_body)
    if abp_block:
        parts.append("! --- network rules ---\n")
        parts.append("\n".join(abp_block) + "\n")
    if cosmetic:
        parts.append("! --- cosmetic rules ---\n")
        parts.append("\n".join(cosmetic) + "\n")
    if allow_rules or abp_allow:
        parts.append("! --- exceptions ---\n")
        parts.append(allow_body)
        if abp_allow:
            parts.append("\n".join(abp_allow) + "\n")
    files["adblock.txt"] = _write(
        os.path.join(dist_dir, "adblock.txt"), "".join(parts))

    # ---------- domains.txt：纯域名，喂 Pi-hole / SmartDNS / Diversion
    plain = [d for d in sorted(block) if "*" not in d]
    dom_text = "\n".join([
        f"# {project['name']} domain list",
        f"# Version: {version}",
        f"# Homepage: {project['homepage']}",
        f"# License: {project['license_url']}",
        "",
    ]) + "\n".join(plain) + "\n"
    files["domains.txt"] = _write(os.path.join(dist_dir, "domains.txt"), dom_text)

    return files, {"dns": len(dns_rules), "allow": len(allow_rules),
                   "plain": len(plain)}


def write_release(dist_dir, project, version, generated_at, files, counts,
                  sources_meta, gates):
    """发布锁 release.json：**只放稳定元数据**。

    可复现性口径要求 release.json 在"同一输入 + 同一 version"下逐字节一致，
    所以抓取态（downloaded / not-modified / stale-cache）这种每跑一次就变的
    字段一律不进这里，改由 build.report.json 承载（见 write_build_report）。
    """
    data = {
        "project": project["name"],
        "version": version,
        "generated_at": generated_at,
        "homepage": project["homepage"],
        "license": project["license_name"],
        "counts": counts,
        "gates": gates,
        "files": files,
        "sources": sources_meta,
    }
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    meta = _write(os.path.join(dist_dir, "release.json"), text)
    return meta


def write_build_report(path, payload):
    """构建运行日志（易变字段都放这里）：不属于发布产物，可随时覆盖。"""
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    data = text.encode("utf-8")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
