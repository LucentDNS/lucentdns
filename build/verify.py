# -*- coding: utf-8 -*-
"""发布前最后一道核对：release.json 说的，和磁盘上真正存在的，必须是同一个东西。

闸门（gate.py）管的是"规则语义对不对"，这里管的是"发布锁与产物是否对得上"：
  * 每个文件的 sha256 / bytes / lines 现算现比；
  * 计数与文件实际规则行数一致；
  * 必需文件齐全、没有多余的可疑产物。

用法：
    python build/verify.py --dist dist
退出码非 0 时不得部署。
"""

import argparse
import hashlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

REQUIRED = ("dns.txt", "adblock.txt", "allow.txt", "domains.txt", "release.json")
# 发布目录里允许出现的"非发布锁文件"：订阅站首页与构建运行记录。
# 其余任何文件都视为不该留在发布目录里的残留（例如上一次部署忘记清掉的旧产物）。
ALLOWED_EXTRA = ("index.html", "build-report.json")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=os.path.join(ROOT, "dist"))
    args = ap.parse_args()
    dist = os.path.abspath(args.dist)

    problems = []
    for name in REQUIRED:
        if not os.path.exists(os.path.join(dist, name)):
            problems.append(f"{name}: 缺失")
    if problems:
        for p in problems:
            print(f"[FAIL] {p}")
        return 2

    with io.open(os.path.join(dist, "release.json"), encoding="utf-8") as f:
        rel = json.load(f)

    files = rel.get("files", {})
    for name, meta in files.items():
        p = os.path.join(dist, name)
        if not os.path.exists(p):
            problems.append(f"{name}: release.json 里有记录但文件不存在")
            continue
        real_sha, real_bytes = sha(p), os.path.getsize(p)
        if real_sha != meta.get("sha256"):
            problems.append(f"{name}: sha256 不一致（锁 {meta.get('sha256')[:16]}… / 实 {real_sha[:16]}…）")
        if real_bytes != meta.get("bytes"):
            problems.append(f"{name}: bytes 不一致（锁 {meta.get('bytes')} / 实 {real_bytes}）")
        with io.open(p, encoding="utf-8") as f:
            lines = f.read().count("\n")
        if lines != meta.get("lines"):
            problems.append(f"{name}: 行数不一致（锁 {meta.get('lines')} / 实 {lines}）")

    # 计数自洽：dns.txt 的有效行 = counts.dns
    counts = rel.get("counts", {})
    with io.open(os.path.join(dist, "dns.txt"), encoding="utf-8") as f:
        dns_rules = [l for l in f.read().splitlines() if l and not l.startswith(("!", "["))]
    if len(dns_rules) != counts.get("dns_rules"):
        problems.append(f"dns.txt 实际 {len(dns_rules)} 条 ≠ release.json {counts.get('dns_rules')}")
    with io.open(os.path.join(dist, "allow.txt"), encoding="utf-8") as f:
        allow_rules = [l for l in f.read().splitlines() if l and not l.startswith(("!", "["))]
    if len(allow_rules) != counts.get("allow_domains"):
        problems.append(f"allow.txt 实际 {len(allow_rules)} 条 ≠ release.json {counts.get('allow_domains')}")

    gates = rel.get("gates", {})
    if not gates.get("ok"):
        problems.append("release.json 记录闸门未通过，不应部署")

    # 发布目录必须是"干净的"：只允许锁里登记的文件 + 首页 + 运行记录，
    # 防止上一版残留（旧文件名、临时下载件、本地调试文件）被一起部署上去。
    allowed = set(files) | set(REQUIRED) | set(ALLOWED_EXTRA)
    extra = sorted(set(os.listdir(dist)) - allowed)
    if extra:
        problems.append(f"发布目录存在未登记的额外文件 {len(extra)} 个，例 {extra[:5]}")

    print(f"release.json 版本 {rel.get('version')}，{len(files)} 个文件，"
          f"dns {counts.get('dns_rules')} 条 / allow {counts.get('allow_domains')} 条")
    if problems:
        print("\n核对失败：")
        for p in problems:
            print(f"  [FAIL] {p}")
        return 1
    print("核对通过：发布锁与产物逐项一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
