# -*- coding: utf-8 -*-
"""构建守卫自测：两个"坏了也不会在规则文本里显形"的地方。

1. **订阅页的反馈链接**：页面上的三个入口必须指向 GitHub 仓库的 Issues，
   而不是 Pages 站点。基址拼错不会让构建失败，只会让用户点进 404。
2. **许可证准入**：`enabled` 只是人的意图，代码必须自己验证
   `license_verified` / `license_note_status` / `isolated_sources`，
   并且必须在**任何抓取与产物生成之前**就失败。

用法：
    python tests/build_guards.py              # 只跑纯逻辑（不需要 dist）
    python tests/build_guards.py --dist dist  # 额外核对真实生成的 index.html
退出码非 0 表示有一项守卫已失效，CI 会因此停止发布。
"""

import argparse
import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "build")
sys.path.insert(0, BUILD)

import license_guard   # noqa: E402


def _load_site_module():
    """按路径加载 build/site.py。

    不能写 `import site`：那是解释器启动时就已经导入的标准库模块，
    会被 sys.modules 直接命中，拿到的是标准库而非本项目的订阅页生成器。
    """
    spec = importlib.util.spec_from_file_location(
        "lucent_site", os.path.join(BUILD, "site.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


site = _load_site_module()

SOURCES = os.path.join(BUILD, "sources.json")
PROJECT = os.path.join(BUILD, "project.json")

# 必须能拦住的两个"看起来像普通源"的例子：一个许可未闭环、一个许可未知，
# 两者都在隔离名单里，当前都是 enabled=false。
FORBIDDEN = ("cjx-annoyance", "xinggsf")

TEMPLATES = ("false-positive.yml", "missed-block.yml", "compatibility.yml")

fails = []
passes = 0


def check(cond, label, detail=""):
    global passes
    if cond:
        passes += 1
        print(f"  [ok]   {label}")
    else:
        fails.append(f"{label}{('：' + detail) if detail else ''}")
        print(f"  [FAIL] {label}{('：' + detail) if detail else ''}")


def fake_release(version="20270102141434"):
    return {
        "project": "LucentDNS",
        "version": version,
        "generated_at": "2027-01-02T14:14:34+08:00",
        "homepage": "https://lucentdns.github.io/LucentDNS/",
        "license": "GPL-3.0-only",
        "counts": {"dns_rules": 1, "allow_domains": 1, "plain_domains": 1},
        "gates": {"ok": True, "canary_passed": 31, "canary_total": 31},
        "files": {},
        "sources": [],
    }


def feedback_links(page, repo):
    """从页面里抠出所有 /issues/new?template=... 的 href（去重保序）。"""
    found = re.findall(r'href="([^"]*/issues/new\?template=[^"]*)"', page)
    out = []
    for u in found:
        if u not in out:
            out.append(u)
    return out


def test_site_links():
    print("\n[1] 订阅页反馈链接")
    with io.open(PROJECT, encoding="utf-8") as f:
        cfg = json.load(f)

    repo = str(cfg.get("repository_url", "")).rstrip("/")
    check(bool(repo), "project.json 声明了 repository_url")
    check(repo.startswith("https://github.com/"), "repository_url 是 GitHub 仓库地址",
          repo)
    check(not repo.split("//")[-1].split("/")[0].lower().endswith(".github.io"),
          "repository_url 不是 Pages 域名", repo)
    check(cfg.get("homepage") != repo, "homepage（Pages）与 repository_url 是两个不同地址")

    page = site.render(fake_release(), None, cfg["homepage"], cfg)
    links = feedback_links(page, repo)
    check(len(links) == 3, f"页面给出 3 个反馈入口（实际 {len(links)}）")
    for tpl in TEMPLATES:
        hit = [u for u in links if u.endswith("template=" + tpl)]
        check(len(hit) == 1, f"存在且仅存在一个 {tpl} 链接",
              f"实际 {hit}")
        check(bool(hit) and hit[0].startswith(repo + "/issues/new?"),
              f"{tpl} 链接指向 GitHub 仓库 Issues",
              hit[0] if hit else "缺失")
    check(all("/issues" not in u for u in
              [x for x in page.split('"') if "lucentdns.github.io" in x and "issues" in x]),
          "页面没有任何指向 Pages 的 issues 链接")
    check("新加坡时间 UTC+08:00" in page, "构建时间标注为新加坡时间（UTC+08:00）")
    check("北京时间" not in page, "页面不再出现“北京时间”字样")

    # 负向对照：缺 repository_url、或把它错填成 Pages 地址，都必须直接失败
    bad = copy.deepcopy(cfg)
    bad.pop("repository_url", None)
    try:
        site.render(fake_release(), None, cfg["homepage"], bad)
        check(False, "缺少 repository_url 时拒绝生成页面")
    except SystemExit:
        check(True, "缺少 repository_url 时拒绝生成页面")

    bad2 = copy.deepcopy(cfg)
    bad2["repository_url"] = "https://lucentdns.github.io/LucentDNS"
    try:
        site.render(fake_release(), None, cfg["homepage"], bad2)
        check(False, "repository_url 误填 Pages 地址时拒绝生成页面")
    except SystemExit:
        check(True, "repository_url 误填 Pages 地址时拒绝生成页面")

    # 模板文件必须真实存在，否则链接照样是死的
    for tpl in TEMPLATES:
        p = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", tpl)
        check(os.path.exists(p), f"Issue 模板文件存在：{tpl}")


def test_license_guard():
    print("\n[2] 许可证准入")
    with io.open(SOURCES, encoding="utf-8") as f:
        real = json.load(f)

    ok, problems = license_guard.admission(real)
    check(ok, "当前 sources.json 准入通过")
    if not ok:
        for p in problems:
            print(f"         {p}")

    enabled_ids = [s["id"] for s in real["sources"] if s.get("enabled", True)]
    for sid in FORBIDDEN:
        check(sid not in enabled_ids, f"{sid} 当前为禁用状态")

    # 逐个开启禁用的源 → 准入必须失败
    cfg = copy.deepcopy(real)
    for src in cfg["sources"]:
        if src["id"] in FORBIDDEN:
            src["enabled"] = True
    ok, problems = license_guard.admission(cfg)
    check(not ok, "启用 cjx-annoyance / xinggsf 后准入失败")
    text = "\n".join(problems)
    check("cjx-annoyance" in text, "失败原因点名 cjx-annoyance")
    check("xinggsf" in text, "失败原因点名 xinggsf")
    check("isolated_sources" in text, "失败原因说明命中隔离名单")
    check("unresolved" in text, "失败原因说明许可未闭环")
    check("license_verified" in text, "失败原因说明 license_verified 不为 true")

    # 单独造一个"仅有一项不合格"的源，确认每一道检查都真的生效
    cases = [
        ("license_verified", {"license_verified": False}),
        ("license_note_status", {"license_note_status": "unresolved"}),
        ("license", {"license": ""}),
    ]
    for name, patch in cases:
        single = copy.deepcopy(real)
        probe = {"id": "probe-src", "name": "probe", "role": "allow",
                 "category": "x", "url": "local:local/own-allow.txt",
                 "enabled": True, "license": "MIT", "license_verified": True}
        probe.update(patch)
        single["sources"].append(probe)
        ok, problems = license_guard.admission(single)
        hit = [p for p in problems if p.startswith("probe-src")]
        check(not ok and bool(hit), f"{name} 不合格时准入失败", "；".join(hit))

    # 隔离名单与清单脱钩（名单里的源从清单里消失）也必须报出来
    orphan = copy.deepcopy(real)
    orphan["license_audit"]["isolated_sources"] = list(
        orphan["license_audit"]["isolated_sources"]) + ["ghost-source"]
    ok, problems = license_guard.admission(orphan)
    check(not ok and any("ghost-source" in p for p in problems),
          "隔离名单里出现清单外源时准入失败")


def test_build_aborts_before_fetch():
    print("\n[3] 构建在抓取之前终止（不联网、不出产物）")
    import build as B   # build/build.py

    with io.open(SOURCES, encoding="utf-8") as f:
        real = json.load(f)
    cfg = copy.deepcopy(real)
    for src in cfg["sources"]:
        if src["id"] in FORBIDDEN:
            src["enabled"] = True

    tmpdir = tempfile.mkdtemp(prefix="lucent-guard-")
    bad_sources = os.path.join(tmpdir, "sources.json")
    with io.open(bad_sources, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)

    dist = os.path.join(ROOT, "dist")
    tmp_dist = os.path.join(ROOT, "dist.tmp")
    dist_before = sorted(os.listdir(dist)) if os.path.exists(dist) else None
    tmp_before = os.path.exists(tmp_dist)

    # 抓取函数换成"一调用就炸"：只要许可证检查没拦住，测试就会看到 fetch 被调用
    original = B.fetch.fetch_all
    called = {"n": 0}

    def bomb(*a, **k):
        called["n"] += 1
        raise AssertionError("许可证准入失效：抓取被调用了")

    B.fetch.fetch_all = bomb
    argv = sys.argv
    try:
        for extra in (["--offline"], ["--offline", "--allow-missing"]):
            called["n"] = 0
            buf = io.StringIO()
            sys.argv = ["build.py", "--sources", bad_sources, "--no-promote"] + extra
            with contextlib.redirect_stdout(buf):
                rc = B.main()
            out = buf.getvalue()
            tag = " ".join(extra)
            check(rc != 0, f"启用隔离源时构建失败（{tag}）", f"rc={rc}")
            check(called["n"] == 0, f"抓取未被调用（{tag}）")
            check("许可证准入" in out, f"日志说明是许可证准入拦下的（{tag}）")
            check("未抓取任何上游" in out, f"日志说明未抓取任何上游（{tag}）")
            check("cjx-annoyance" in out and "xinggsf" in out,
                  f"日志点名两个隔离源（{tag}）")
    finally:
        B.fetch.fetch_all = original
        sys.argv = argv

    check(not os.path.exists(tmp_dist) or tmp_before,
          "未生成新的 dist.tmp 候选产物")
    dist_after = sorted(os.listdir(dist)) if os.path.exists(dist) else None
    check(dist_after == dist_before, "已有 dist/ 未被改动")

    # 临时清单里只有 cjx/xinggsf 被改，其余原样 —— 证明失败原因是许可而非抓取
    check(os.path.exists(bad_sources), "负面测试清单只写在临时目录")
    os.remove(bad_sources)
    os.rmdir(tmpdir)


def test_promote_rollback():
    print("\n[4] dist/ 安全替换与失败回滚")
    import build as B

    base = tempfile.mkdtemp(prefix="lucent-promote-")
    dist = os.path.join(base, "dist")
    tmp = os.path.join(base, "dist.tmp")
    rej = os.path.join(base, "dist.rejected")
    bak = os.path.join(base, "dist.prev")

    def mk(path, name):
        os.makedirs(path)
        with io.open(os.path.join(path, name), "w", encoding="utf-8") as f:
            f.write(name + "\n")

    mk(dist, "old.txt")
    mk(tmp, "new.txt")

    real = os.rename
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:      # 第二次 rename 就是"候选 → dist/"，这里模拟失败
            raise OSError("simulated rename failure")
        return real(src, dst)

    os.rename = flaky
    raised = False
    try:
        B.promote(tmp, dist, rej, bak)
    except OSError:
        raised = True
    finally:
        os.rename = real

    check(raised, "rename 失败时 promote 抛出异常（不静默）")
    check(os.path.exists(os.path.join(dist, "old.txt")),
          "失败后旧 dist/ 已回滚复原（old.txt 还在）")
    check(not os.path.exists(os.path.join(dist, "new.txt")),
          "失败后新产物没有被当作正式版本")
    check(os.path.exists(os.path.join(tmp, "new.txt")),
          "失败后候选产物仍在 dist.tmp/，可用于排查")
    check(not os.path.exists(bak), "失败后不残留空备份目录")

    # 正常路径：备份用完即清，dist/ 换成新内容
    B.promote(tmp, dist, rej, bak)
    check(os.path.exists(os.path.join(dist, "new.txt")) and
          not os.path.exists(os.path.join(dist, "old.txt")),
          "正常替换后 dist/ 是全新产物")
    check(not os.path.exists(bak), "成功替换后不残留备份目录")
    check(not os.path.exists(tmp), "成功替换后 dist.tmp/ 不再存在")

    for d in (dist,):
        if os.path.exists(d):
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
            os.rmdir(d)
    os.rmdir(base)


def test_generated_page(dist):
    if not dist:
        print("\n[5] 真实 index.html 核对：跳过（未提供 --dist）")
        return
    print("\n[5] 真实 index.html 核对")
    path = os.path.join(dist, "index.html")
    if not os.path.exists(path):
        check(False, f"{path} 存在（先把 site.py 跑起来）")
        return
    with io.open(path, encoding="utf-8") as f:
        page = f.read()
    with io.open(PROJECT, encoding="utf-8") as f:
        cfg = json.load(f)
    repo = cfg["repository_url"].rstrip("/")
    links = feedback_links(page, repo)
    check(len(links) == 3, f"真实页面有 3 个反馈入口（实际 {len(links)}）")
    for tpl in TEMPLATES:
        check(any(u == f"{repo}/issues/new?template={tpl}" for u in links),
              f"真实页面含 {tpl} 链接")
    check(all(u.startswith(repo) for u in links),
          "真实页面的反馈链接都在 GitHub 仓库域下")
    check("https://lucentdns.github.io/LucentDNS/issues" not in page,
          "真实页面没有 Pages 域的 issues 链接")
    check("新加坡时间 UTC+08:00" in page, "真实页面标注新加坡时间（UTC+08:00）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=None, help="额外核对这个发布目录里的 index.html")
    args = ap.parse_args()

    test_site_links()
    test_license_guard()
    test_build_aborts_before_fetch()
    test_promote_rollback()
    test_generated_page(args.dist)

    print("\n" + "-" * 52)
    print(f"合计 {passes + len(fails)} 项，通过 {passes}，失败 {len(fails)}")
    if fails:
        print("\n失败明细：")
        for f in fails:
            print(f"  [FAIL] {f}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
