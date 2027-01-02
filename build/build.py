# -*- coding: utf-8 -*-
"""LucentDNS 构建入口。

    python build/build.py                # 全量：抓取 → 裁决 → 产物 → 闸门 → promote
    python build/build.py --offline      # 只用本地缓存（离线调试）
    python build/build.py --no-promote   # 只出到 dist.tmp，方便看
    python build/build.py --subsumption  # 额外合并"父域已覆盖的子域规则"

产物目录 dist/ 只在闸门全过之后才被替换，失败不会污染上一版。

构建过程**不修改仓库里的任何跟踪文件**（README 也由人维护）：所有数字都在
dist/release.json 与订阅站首页（build/site.py 每次从 release.json 现算）里，
避免"文档里的数字停在上一次手动构建"这类问题。
"""

import argparse
import csv
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import collect          # noqa: E402
import emit             # noqa: E402
import fetch            # noqa: E402
import gate             # noqa: E402
import license_guard    # noqa: E402
import resolve          # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def load_json(name):
    with open(os.path.join(HERE, name), "r", encoding="utf-8") as f:
        return json.load(f)


def write_csv(path, head, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)


def sgt_now():
    """新加坡时间（UTC+08:00）的 ISO 时间串。产物的时间标注一律用这个时区。"""
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00",
                         time.gmtime(time.time() + 8 * 3600))


def promote(tmp_dir, dist_dir, rejected_dir, backup_dir):
    """把候选目录换成正式 dist/，**失败可回滚**。

    顺序：先把现有 dist/ 整体改名成备份 → 再把候选改名成 dist/。
    第二步失败时（Windows 上文件被占用、杀软扫描、权限变化都可能），
    立刻把备份改回 dist/，再抛异常；这样最坏情况是"这一版没发出去"，
    而不是"旧产物被删掉、新产物没换上来、dist/ 空着"。
    备份目录在一次成功发布后被清理，不长期占用磁盘。
    """
    had_old = os.path.exists(dist_dir)
    if os.path.exists(backup_dir):
        shutil.rmtree(backup_dir)
    if had_old:
        os.rename(dist_dir, backup_dir)
    try:
        os.rename(tmp_dir, dist_dir)
    except Exception:
        # 回滚：候选还在 tmp_dir，把备份恢复成 dist/
        if had_old and not os.path.exists(dist_dir):
            os.rename(backup_dir, dist_dir)
        raise
    if os.path.exists(rejected_dir):
        shutil.rmtree(rejected_dir)
    if os.path.exists(backup_dir):
        shutil.rmtree(backup_dir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default=os.path.join(HERE, "sources.json"),
                    help="上游源清单（默认 build/sources.json；仅测试用）")
    ap.add_argument("--offline", action="store_true", help="只读缓存，不联网")
    ap.add_argument("--allow-missing", action="store_true", help="允许缺源继续")
    ap.add_argument("--subsumption", action="store_true", help="合并父域已覆盖的子域规则")
    ap.add_argument("--no-promote", action="store_true", help="不替换 dist/")
    ap.add_argument("--version", default=None,
                    help="固定 version（仅用于可复现性比对，正常构建不要传）")
    ap.add_argument("--generated-at", default=None,
                    help="固定 generated_at（仅用于可复现性比对）")
    args = ap.parse_args()

    t0 = time.time()
    project = load_json("project.json")
    with open(args.sources, "r", encoding="utf-8") as f:
        src_cfg = json.load(f)
    canary = load_json("canary.json")

    # ---------- [0/6] 许可证准入：必须在任何抓取与产物生成之前
    # 没有降级开关：--offline / --allow-missing / stale-cache 都绕不过这里。
    ok, problems = license_guard.admission(src_cfg)
    print(f"[0/6] 许可证准入 ... {license_guard.describe(src_cfg)}")
    if not ok:
        for p in problems:
            print(f"      [FAIL] {p}")
        print("      许可证准入未通过：构建终止（未抓取任何上游、未生成任何产物）")
        return 2

    sources = [s for s in src_cfg["sources"] if s.get("enabled", True)]

    dist_dir = os.path.join(ROOT, "dist")
    tmp_dir = os.path.join(ROOT, "dist.tmp")
    audit_dir = os.path.join(ROOT, "audit")

    print(f"[1/6] 抓取 {len(sources)} 个源 ...")
    fetched = fetch.fetch_all(sources, allow_missing=args.allow_missing,
                              offline=args.offline)
    stale = [k for k, v in fetched.items() if v["status"] == "stale-cache"]
    if stale:
        print(f"      [warn] 使用旧缓存：{stale}")
    print(f"      总计 {sum(v['bytes'] for v in fetched.values()) / 1048576:.1f} MB")

    print("[2/6] 解析与归集 ...")
    buckets = collect.collect(sources, fetched)

    print("[3/6] 裁决（例外优先）...")
    resolved = resolve.resolve(buckets, subsumption=args.subsumption)

    version = args.version or time.strftime(
        "%Y%m%d%H%M%S", time.gmtime(time.time() + 8 * 3600))
    print(f"[4/6] 生成产物 version={version} ...")
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)
    files, counts = emit.emit(tmp_dir, project, version, resolved, buckets)

    q = buckets["quarantine"]
    # 计数键即发布锁里的 counts 字段，一套口径、不留同义重复键：
    #   dns_rules / plain_domains / allow_domains / abp_network_rules /
    #   abp_exceptions / cosmetic_rules / quarantined
    counts.update({
        "abp_network_rules": len(buckets["abp_block"]),
        "abp_exceptions": len(buckets["abp_allow"]),
        "cosmetic_rules": len(buckets["cosmetic"]),
        "quarantined": len(q),
    })

    sources_meta = []
    status_map = {}
    for s in sources:
        f = fetched[s["id"]]
        st = buckets["per_source"].get(s["id"], {}).get("stats", {})
        status_map[s["id"]] = f["status"]
        sources_meta.append({
            "id": s["id"], "name": s["name"], "role": s["role"],
            "category": s["category"], "url": s["url"],
            "license": s["license"], "license_verified": s["license_verified"],
            "sha256": f["sha256"], "bytes": f["bytes"],
            "contributed": {k: st.get(k, 0) for k in
                            ("block", "allow", "abp_block", "abp_allow",
                             "cosmetic", "quarantined")},
        })

    print("[5/6] 闸门 ...")
    g = gate.run(tmp_dir, project, resolved, counts, files, canary)
    for w in g["warnings"]:
        print(f"      [warn] {w}")
    for c in g["critical"]:
        print(f"      [FAIL] {c}")

    generated_at = args.generated_at or sgt_now()
    emit.write_release(tmp_dir, project, version, generated_at, files,
                       counts, sources_meta, {
                           "ok": g["ok"],
                           "critical": g["critical"],
                           "warnings": g["warnings"],
                           "canary_passed": sum(1 for r in g["canary"] if r["ok"]),
                           "canary_total": len(g["canary"]),
                       })

    print("[6/6] 审计与 promote ...")
    _write_audit(audit_dir, buckets, resolved, g, sources_meta, counts,
                 version, generated_at, status_map)

    # 构建运行日志：易变字段（抓取态、耗时、失败原因）只进这里，
    # 不污染发布锁 dist/release.json，从而让"同输入同 version"可逐字节复现
    build_report = {
        "version": version,
        "generated_at": generated_at,
        "mode": {
            "offline": bool(args.offline),
            "allow_missing": bool(args.allow_missing),
            "subsumption": bool(args.subsumption),
            "no_promote": bool(args.no_promote),
            "pinned_version": bool(args.version),
            "pinned_generated_at": bool(args.generated_at),
        },
        "gates_ok": g["ok"],
        "canary": {"passed": sum(1 for r in g["canary"] if r["ok"]),
                   "total": len(g["canary"])},
        "counts": counts,
        "files": files,
        "fetch": [{"id": s["id"], "status": status_map[s["id"]],
                   "sha256": s["sha256"], "bytes": s["bytes"]}
                  for s in sources_meta],
    }
    emit.write_build_report(os.path.join(audit_dir, "build.report.json"),
                            build_report)

    rejected_dir = os.path.join(ROOT, "dist.rejected")
    backup_dir = os.path.join(ROOT, "dist.prev")
    if g["ok"] and not args.no_promote:
        # 先备份旧 dist/ 再换新，rename 失败时回滚旧产物（见 promote()）
        promote(tmp_dir, dist_dir, rejected_dir, backup_dir)
        print(f"      dist/ 已更新（{version}）")
    else:
        if os.path.exists(rejected_dir):
            shutil.rmtree(rejected_dir)
        os.rename(tmp_dir, rejected_dir)
        print(f"      产物留在 dist.rejected/，未替换 dist/")

    print("\n===== 汇总 =====")
    for k in ("dns_rules", "plain_domains", "allow_domains", "abp_network_rules",
              "cosmetic_rules", "abp_exceptions", "quarantined"):
        print(f"  {k:20s} {counts[k]}")
    print(f"  {'canary':20s} {sum(1 for r in g['canary'] if r['ok'])}/{len(g['canary'])}")
    print(f"  {'闸门':20s} {'PASS' if g['ok'] else 'FAIL'}")
    print(f"  {'耗时':20s} {time.time() - t0:.1f}s")

    return 0 if g["ok"] else 1


def _write_audit(audit_dir, buckets, resolved, g, sources_meta, counts,
                 version, generated_at, status_map=None):
    a = resolved["audit"]
    status_map = status_map or {}

    write_csv(os.path.join(audit_dir, "sources.csv"),
              ["id", "name", "role", "category", "license", "license_verified",
               "bytes", "status", "block", "allow", "abp_block", "cosmetic",
               "quarantined"],
              [[s["id"], s["name"], s["role"], s["category"], s["license"],
                s["license_verified"], s["bytes"], status_map.get(s["id"], ""),
                s["contributed"]["block"], s["contributed"]["allow"],
                s["contributed"]["abp_block"], s["contributed"]["cosmetic"],
                s["contributed"]["quarantined"]] for s in sources_meta])

    write_csv(os.path.join(audit_dir, "conflicts.csv"),
              ["被例外覆盖的拦截规则", "覆盖它的例外", "高出的域层级"],
              a["exact_conflict"] + [x for x in a["covered_by_exception"]])

    write_csv(os.path.join(audit_dir, "wide_allow.csv"),
              ["例外域名", "它每个周期吞掉的拦截规则数"],
              a["wide_allow"])

    write_csv(os.path.join(audit_dir, "quarantine.csv"),
              ["来源", "原因", "原始行"],
              [[r["source"], r.get("reason"), r["raw"].strip()]
               for r in buckets["quarantine"]])

    write_csv(os.path.join(audit_dir, "canary.csv"),
              ["域名", "期望", "实际", "被谁决定", "critical", "说明", "通过"],
              [[r["domain"], r["expect"], r["got"], r["by"] or "",
                r["critical"], r["why"], r["ok"]] for r in g["canary"]])

    lines = [
        f"# LucentDNS 构建报告（{version}）",
        "",
        f"- 生成时间：{generated_at}",
        f"- 闸门：**{'PASS' if g['ok'] else 'FAIL'}**",
        f"- canary：{sum(1 for r in g['canary'] if r['ok'])}/{len(g['canary'])}",
        "",
        "## 产物计数",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
    ]
    for k, v in counts.items():
        lines.append(f"| {k} | {v:,} |")

    lines += ["", "## 逐源贡献", "",
              "| 源 | 角色 | 许可 | DNS 拦截 | DNS 例外 | 网络规则 | 元素隐藏 | 隔离 |",
              "|---|---|---|---|---|---|---|---|"]
    for s in sources_meta:
        c = s["contributed"]
        lines.append(f"| {s['name']} | {s['role']} | {s['license']} | {c['block']:,} "
                     f"| {c['allow']:,} | {c['abp_block']:,} | {c['cosmetic']:,} "
                     f"| {c['quarantined']:,} |")

    lines += ["", "## 裁决记账", "",
              f"- 被例外吃掉的拦截规则：**{len(a['exact_conflict']) + len(a['covered_by_exception']):,}** 条",
              f"- 其中宽放行（≥20 条）例外：**{len(a['wide_allow'])}** 个",
              f"- 子域冗余（父域已覆盖）：**{a['subsumption_removable']:,}** 条"
              f"，已合并 {a['subsumption_removed']:,} 条",
              f"- 隔离待裁规则：**{len(buckets['quarantine']):,}** 条",
              "",
              "## 闸门明细", ""]
    for c in g["critical"]:
        lines.append(f"- ❌ {c}")
    for w in g["warnings"]:
        lines.append(f"- ⚠️ {w}")
    if not g["critical"] and not g["warnings"]:
        lines.append("- 无")

    with open(os.path.join(audit_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
