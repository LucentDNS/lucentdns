# -*- coding: utf-8 -*-
"""README 计数回填。

GOODBYEADS 的老办法是 sed 's/^拦截规则数量.*/'，而 README 那行开头有个 emoji，
锚点永远匹配不上，于是三个数字一直停在 2026-10-24。这里改成标记块替换：
只认 <!-- STATS:BEGIN --> 与 <!-- STATS:END --> 之间，数字一律来自 release.json。
"""

import json
import os
import re

BEGIN = "<!-- STATS:BEGIN -->"
END = "<!-- STATS:END -->"


def render(release):
    c = release["counts"]
    g = release["gates"]
    canary = f"{g['canary_passed']}/{g['canary_total']}"
    gate = "PASS" if g["ok"] else "FAIL"
    files = release["files"]

    rows = [
        (f"清单版本", release["version"]),
        ("生成时间", release["generated_at"]),
        ("DNS 拦截规则", f"{c['dns_rules']:,}"),
        ("纯域名（供 Pi-hole 等）", f"{c['plain_domains']:,}"),
        ("例外规则", f"{c['allow_domains']:,}"),
        ("扩展用网络规则", f"{c['abp_network_rules']:,}"),
        ("元素隐藏规则", f"{c['cosmetic_rules']:,}"),
        ("隔离待裁规则", f"{c['quarantined']:,}"),
        ("canary 断言", canary),
        ("出厂闸门", gate),
    ]

    out = [BEGIN, "", "| 指标 | 数值 |", "|---|---|"]
    for k, v in rows:
        out.append(f"| {k} | {v} |")
    out += ["", "| 文件 | 大小 | sha256（前 16 位） |", "|---|---|---|"]
    for name in sorted(files):
        m = files[name]
        out.append(f"| `{name}` | {m['bytes'] / 1024:.0f} KB | `{m['sha256'][:16]}` |")
    out += ["", END]
    return "\n".join(out)


def update(readme_path, release):
    with open(readme_path, "r", encoding="utf-8") as f:
        text = f.read()
    if BEGIN not in text or END not in text:
        raise RuntimeError("README 缺少 STATS 标记块")
    new = re.sub(
        re.escape(BEGIN) + r".*?" + re.escape(END),
        lambda _m: render(release),
        text, flags=re.S)
    with open(readme_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)
    return new != text
