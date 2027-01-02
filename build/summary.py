# -*- coding: utf-8 -*-
"""在 CI 日志里打印本次发布的摘要（版本、计数、逐文件哈希）。

纯粹给人看，不写文件、不改状态。
"""

import argparse
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=os.path.join(ROOT, "dist"))
    args = ap.parse_args()
    with io.open(os.path.join(args.dist, "release.json"), encoding="utf-8") as f:
        r = json.load(f)
    print(f"version    {r['version']}")
    print(f"generated  {r['generated_at']}")
    print(f"gates      {'PASS' if r['gates']['ok'] else 'FAIL'}"
          f"  canary {r['gates']['canary_passed']}/{r['gates']['canary_total']}")
    print(f"counts     {json.dumps(r['counts'], ensure_ascii=False)}")
    print(f"sources    {len(r['sources'])}")
    for name, m in sorted(r["files"].items()):
        print(f"  {name:14s} {m['bytes']:>10d} B  {m['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
