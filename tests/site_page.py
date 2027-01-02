# -*- coding: utf-8 -*-
"""订阅页（index.html）测试：地址正确、结构分层、离线自足、复制交互可用。

为什么单独测页面：
  * 订阅地址拼错、复制按钮点了没反应、反馈链接指到 Pages，这些都不会让构建失败，
    只会在用户那侧变成"用不了"，所以必须有测试盯着；
  * "复制"这件事只有真的执行那段内联脚本才能验证，因此这里用 Node 起一个
    伪 DOM（结构取自真实生成的 HTML）跑真实脚本，覆盖成功、剪贴板被拒、
    剪贴板不存在、两者都失败四条路径。

用法：
    python tests/site_page.py                # 纯渲染 + 复制交互探针
    python tests/site_page.py --dist dist    # 额外核对真实生成的 index.html
退出码非 0 表示页面有问题，CI 会因此停止发布。
"""

import argparse
import copy
import html
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "build")
sys.path.insert(0, BUILD)

PROJECT = os.path.join(BUILD, "project.json")
PROBE = os.path.join(HERE, "site_copy_probe.js")
BASE = "https://lucentdns.github.io/LucentDNS/"
SUBS = ("dns.txt", "adblock.txt", "allow.txt", "domains.txt")

fails = []
passes = 0


def _load_site():
    spec = importlib.util.spec_from_file_location(
        "lucent_site", os.path.join(BUILD, "site.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


site = _load_site()


def check(cond, label, detail=""):
    global passes
    if cond:
        passes += 1
        print(f"  [ok]   {label}")
    else:
        fails.append(f"{label}{('：' + detail) if detail else ''}")
        print(f"  [FAIL] {label}{('：' + detail) if detail else ''}")


def fake_release(version="20270102141434", dns=134492, allow=90):
    return {
        "project": "LucentDNS",
        "version": version,
        "generated_at": "2027-01-02T14:29:39+08:00",
        "homepage": BASE,
        "license": "GPL-3.0-only",
        "counts": {"dns_rules": dns, "allow_domains": allow, "plain_domains": dns - 79},
        "gates": {"ok": True, "canary_passed": 31, "canary_total": 31},
        "files": {
            "dns.txt": {"bytes": 3165145, "sha256": "e39ccc8a0ab578a4ff9f48b1d2c11e3d" + "0" * 32},
            "adblock.txt": {"bytes": 9403411, "sha256": "83f7062cd624c7e372a850f34f1186a3" + "0" * 32},
            "allow.txt": {"bytes": 2446, "sha256": "6a3ec61c2e3ee44cc6eb1aa42689bcdb" + "0" * 32},
            "domains.txt": {"bytes": 2759841, "sha256": "59d4fbbbdfa7f94800f4161839e350ab" + "0" * 32},
        },
        "sources": [{"id": "x", "name": "Src", "license": "GPL-3.0", "contributed": {"block": 12}}],
    }


FAKE_REPORT = {"fetch": [{"id": "x", "status": "downloaded", "bytes": 1000}]}


def project_cfg():
    with io.open(PROJECT, encoding="utf-8") as f:
        return json.load(f)


def copy_urls(page):
    return [html.unescape(u) for u in
            re.findall(r'data-copy="([^"]*)"', page)]


def structural_checks(page, label):
    """对一份 index.html 文本做结构性核对。"""
    cfg = project_cfg()
    repo = cfg["repository_url"].rstrip("/")

    # ---- 1 四个订阅地址：按钮、展示、打开链接三处一致，且都由 base 拼
    got = copy_urls(page)
    check(len(got) == 4, f"{label}：恰有 4 个复制按钮（实际 {len(got)}）")
    expected = {BASE + n for n in SUBS}
    check(set(got) == expected, f"{label}：四个复制地址与固定 URL 完全一致",
          f"实得 {sorted(set(got) ^ expected) or '集合相同但顺序/数量不同'}")

    for name in SUBS:
        url = BASE + name
        check(url in page, f"{label}：页面展示了 {name} 的地址")
        check(f'<a class="btn" href="{url}">' in page,
              f"{label}：{name} 的「打开规则文件」指向同一地址")

    # ---- 2 主次结构：dns.txt 是首选卡，allow.txt 在“高级用途”区块
    hero = re.search(r'<article[^>]*hero-card[\s\S]*?</article>', page)
    check(hero is not None, f"{label}：存在首选（hero）卡片")
    primary_idx = page.find('data-copy="' + BASE + 'dns.txt"')
    if hero:
        check('data-copy="' + BASE + 'dns.txt"' in hero.group(0),
              f"{label}：dns.txt 出现在首选卡片里")
    check('class="tag primary">推荐' in page, f"{label}：首选卡带「推荐」标记")
    allow_head = page.find("高级用途：例外放行")
    allow_idx = page.find('data-copy="' + BASE + 'allow.txt"')
    check(0 < allow_head < allow_idx, f"{label}：allow.txt 归在「高级用途」区块")
    check("不是</b>广告拦截订阅" in page, f"{label}：allow.txt 明确说明不是拦截订阅")

    other_head = page.find("其他订阅格式")
    adblock_idx = page.find('data-copy="' + BASE + 'adblock.txt"')
    domains_idx = page.find('data-copy="' + BASE + 'domains.txt"')
    check(0 < other_head < adblock_idx and 0 < other_head < domains_idx,
          f"{label}：adblock.txt 与 domains.txt 归在「其他订阅格式」")

    # ---- 3 三个反馈入口指向 GitHub 仓库 Issues
    issue_links = re.findall(r'href="([^"]*/issues/new\?template=[^"]*)"', page)
    check(len(issue_links) == 3, f"{label}：恰有 3 个反馈入口（实际 {len(issue_links)}）")
    for tpl in ("false-positive.yml", "missed-block.yml", "compatibility.yml"):
        want = f"{repo}/issues/new?template={tpl}"
        check(want in issue_links, f"{label}：存在 {tpl} 入口且指向仓库 {repo}")
    check(all(u.startswith(repo + "/") for u in issue_links),
          f"{label}：所有反馈链接都在仓库域下")
    check("/LucentDNS/LucentDNS/issues" in page and
          "lucentdns.github.io/LucentDNS/issues" not in page,
          f"{label}：没有把 Pages 域名当仓库用")

    # ---- 4 离线自足：无外部脚本 / 样式 / 字体 / 统计
    check("<script src" not in page, f"{label}：没有外链脚本")
    check("<link" not in page, f"{label}：没有外链样式表")
    check("@import" not in page, f"{label}：没有 CSS @import")
    hosts = set(re.findall(r"https?://([A-Za-z0-9.\-]+)", page))
    allowed_hosts = {"lucentdns.github.io", "github.com"}
    check(hosts <= allowed_hosts, f"{label}：页面只引用本站与 GitHub",
          f"多出 {sorted(hosts - allowed_hosts)}")
    check(page.count("<script>") == 1, f"{label}：只有一段内联脚本")

    # ---- 5 无脚本时也能拿到地址
    check("<noscript>" in page, f"{label}：提供 <noscript> 说明")
    check("Ctrl" in page and "⌘" in page, f"{label}：手动复制明示了快捷键")
    check(page.count('class="fallback" data-fallback hidden') == 4,
          f"{label}：每张订阅卡都有兜底输入框",
          f"实际 {page.count('class=\"fallback\" data-fallback hidden')}")

    # ---- 6 时间标注
    check("新加坡时间 UTC+08:00" in page, f"{label}：构建时间标注为新加坡时间")
    check("北京时间" not in page, f"{label}：页面不再出现「北京时间」字样")

    # ---- 7 关键限制仍然保留
    for phrase, why in (
        ("不同 Android 设备、系统版本和配置下的实际兼容性仍在持续收集反馈", "Android 兼容性范围说明"),
        ("规则层与 DNS 引擎层已完成验证", "验证范围表述"),
        ("第三方规则数据各自遵循其原许可", "第三方许可声明"),
        ("上游来源与许可", "来源信息区块"),
        ("绝不用坏产物覆盖上一版", "失败保护声明"),
    ):
        check(phrase in page, f"{label}：保留「{why}」")

    # ---- 8 Android 章节：正常标题，不用警告徽标，也不宣称已认证
    check("<h2>AdGuard for Android</h2>" in page,
          f"{label}：AdGuard for Android 是正常章节标题（无徽标）")
    for bad in ("未完成实体机认证", "未认证", "尚未完成实体设备兼容性认证",
                "已通过实体机认证", "已认证", "完整网页内容过滤已验证"):
        check(bad not in page, f"{label}：页面不含“{bad}”", "该表述会误导用户或夸大数据")
    android_idx = page.find("<h2>AdGuard for Android</h2>")
    next_h2 = page.find("<h2>", android_idx + 10)
    android_block = page[android_idx:next_h2 if next_h2 > 0 else len(page)]
    check("自定义 DNS 过滤器" in android_block and "dns.txt" in android_block,
          f"{label}：Android 章节先给出 dns.txt 的自定义 DNS 过滤器用法")
    check("持续收集反馈" in android_block, f"{label}：Android 章节末尾说明兼容性仍在收集反馈")


def dynamic_checks():
    """版本 / 计数 / canary 必须来自传入的发布锁，不能写死。"""
    print("\n[2] 数据动态性（禁止写死）")
    cfg = project_cfg()
    a = site.render(fake_release("20260101010101", 100000, 11), None, BASE, cfg)
    b = site.render(fake_release("20270102141434", 134492, 90), FAKE_REPORT, BASE, cfg)
    check("20260101010101" in a and "20270102141434" in b, "版本号随发布锁变化")
    check("100,000" in a and "134,492" in b, "规则数随发布锁变化")
    check(a != b, "两次渲染结果不同（页面不是静态常量）")
    check("20260101010101" not in b, "页面没有残留上一次渲染的版本号")

    print("\n[3] repository_url 守卫（缺失 / 误填 Pages）")
    bad = copy.deepcopy(cfg)
    bad.pop("repository_url", None)
    try:
        site.render(fake_release(), None, BASE, bad)
        check(False, "缺少 repository_url 时拒绝生成页面")
    except SystemExit:
        check(True, "缺少 repository_url 时拒绝生成页面")
    bad2 = copy.deepcopy(cfg)
    bad2["repository_url"] = "https://lucentdns.github.io/LucentDNS"
    try:
        site.render(fake_release(), None, BASE, bad2)
        check(False, "repository_url 指向 Pages 时拒绝生成页面")
    except SystemExit:
        check(True, "repository_url 指向 Pages 时拒绝生成页面")


def probe_checks(html_path):
    print("\n[4] 复制交互（真实内联脚本 + 真实卡片结构）")
    node = shutil.which("node")
    if not node:
        print("  [skip] 未找到 node，跳过交互探针（结构项已在上一步覆盖）")
        return
    try:
        out = subprocess.run([node, PROBE, html_path, BASE],
                             capture_output=True, text=True, timeout=120)
    except Exception as e:  # noqa: BLE001
        check(False, "探针可执行", str(e))
        return
    if out.returncode != 0:
        check(False, "探针退出码为 0", out.stderr.strip()[:300])
        return
    try:
        data = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        check(False, "探针输出为 JSON", f"{e} · {out.stdout[:200]}")
        return
    if data.get("error"):
        check(False, "探针未报错", str(data["error"])[:300])
        return

    cards = data["cards"]
    check(len(cards) == 4, f"探针识别到 4 张订阅卡（实际 {len(cards)}）")
    expected = {BASE + n for n in SUBS}
    check({c["url"] for c in cards} == expected, "探针读到的 4 个地址等于固定 URL 集合")
    for c in cards:
        check(c["fallbackValue"] == c["url"],
              f"兜底输入框预填的就是同一个地址：{c['url'].rsplit('/', 1)[-1]}")

    by_mode = {s["mode"]: s for s in data["scenarios"]}
    for mode in ("clipboard-ok", "clipboard-rejects", "clipboard-missing", "both-fail"):
        check(mode in by_mode, f"场景 {mode} 有结果")

    ok = by_mode.get("clipboard-ok", {})
    check(len(ok.get("copied", [])) == 4, "成功场景：4 次复制都调用了剪贴板")
    check(all(x["text"] in expected for x in ok.get("copied", [])),
          "成功场景：复制内容是真实固定 URL")
    check(all(r["state"] == "copied" for r in ok.get("results", [])),
          "成功场景：4 个按钮都进入已复制状态")
    check(all("已复制" in r["text"] for r in ok.get("results", [])),
          "成功场景：按钮文案给出明确反馈")
    check(all(r["fallbackHidden"] for r in ok.get("results", [])),
          "成功场景：不展开兜底框")

    for mode in ("clipboard-rejects", "clipboard-missing"):
        s = by_mode.get(mode, {})
        vals = [x["value"] for x in s.get("legacyValues", [])]
        check(len(vals) == 4, f"{mode}：4 次都退到 execCommand 兜底")
        check(all(v in expected for v in vals), f"{mode}：兜底复制同样是真实 URL")
        rst = s.get("results", [])
        check(all(r["state"] == "copied" for r in rst), f"{mode}：4 个按钮都显示已复制")
        check(all(r["fallbackHidden"] for r in rst), f"{mode}：成功时不展开兜底框")

    bad = by_mode.get("both-fail", {})
    rst = bad.get("results", [])
    check(all(r["state"] == "failed" for r in rst), "全失败场景：4 个按钮都标记失败")
    check(all("手动" in r["text"] for r in rst), "全失败场景：按钮提示手动复制")
    check(all(not r["fallbackHidden"] for r in rst), "全失败场景：兜底框全部展开")
    check(all(r["fallbackValue"] == r["url"] for r in rst),
          "全失败场景：兜底框里是可复制的真实地址")
    check(all(r["fallbackValue"] == r["expectedFallback"] for r in rst),
          "全失败场景：兜底框地址与页面预置的地址一致")
    check(all(r["focused"] for r in rst), "全失败场景：自动聚焦兜底输入框")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=None, help="额外核对这个目录里真实生成的 index.html")
    args = ap.parse_args()

    cfg = project_cfg()
    print("\n[1] 结构与订阅地址（渲染自发布锁）")
    page = site.render(fake_release(), FAKE_REPORT, BASE, cfg)
    structural_checks(page, "渲染页")

    dynamic_checks()

    probe_target = None
    if args.dist:
        live = os.path.join(args.dist, "index.html")
        if os.path.exists(live):
            probe_target = live
        else:
            check(False, f"{live} 存在")

    if probe_target is None:
        # 没有真实产物时，用渲染结果落一个临时文件给探针用
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".html", prefix="lucent-page-")
        os.close(fd)
        with io.open(tmp, "w", encoding="utf-8") as f:
            f.write(page)
        probe_checks(tmp)
        os.remove(tmp)
    else:
        probe_checks(probe_target)

    if args.dist:
        print("\n[5] 真实生成页核对")
        with io.open(os.path.join(args.dist, "index.html"), encoding="utf-8") as f:
            real = f.read()
        structural_checks(real, "真实页")

    total = passes + len(fails)
    print("\n" + "-" * 52)
    print(f"合计 {total} 项，通过 {passes}，失败 {len(fails)}")
    if fails:
        print("\n失败明细：")
        for f in fails:
            print(f"  [FAIL] {f}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
