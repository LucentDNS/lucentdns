# -*- coding: utf-8 -*-
"""生成订阅站首页 index.html（GitHub Pages 发布目录里的那一页）。

原则：
  * 页面上的每个数字都从 release.json 读，不手写、不回填、不冻结；
  * 单文件、零外部依赖（不引 CDN、不引字体），离线也能开；
  * 订阅地址一律用 base-url 拼，避免用户从不同域名进来时拿到错链。

用法：
    python build/site.py --dist dist --base-url https://lucentdns.github.io/LucentDNS/
"""

import argparse
import html
import io
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_BASE = "https://lucentdns.github.io/LucentDNS/"

CSS = """
:root{--bg:#0f1115;--fg:#e8eaed;--dim:#9aa0a6;--line:#262a31;--accent:#4aa3ff;--ok:#3fb950;--warn:#d29922}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 -apple-system,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:880px;margin:0 auto;padding:56px 24px 96px}
h1{font-size:32px;margin:0 0 8px;letter-spacing:-.5px}
h2{font-size:19px;margin:44px 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}
p,li{color:var(--fg)}
.sub{color:var(--dim);margin:0 0 28px}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
code{background:#181b21;border:1px solid var(--line);border-radius:4px;padding:1px 6px;font-size:13.5px}
pre{background:#181b21;border:1px solid var(--line);border-radius:8px;padding:14px 16px;overflow-x:auto;font-size:13.5px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:20px 0 0}
.card{background:#15181e;border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card .k{color:var(--dim);font-size:12.5px;text-transform:uppercase;letter-spacing:.4px}
.card .v{font-size:22px;font-weight:600;margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:10px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--dim);font-weight:500;font-size:13px}
td a{color:var(--accent);text-decoration:none}
td a:hover{text-decoration:underline}
.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;color:var(--dim)}
.tag{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 9px;font-size:12px;color:var(--dim);margin-left:6px}
.tag.ok{color:var(--ok);border-color:#1f4428}
.tag.warn{color:var(--warn);border-color:#4a3a12}
footer{margin-top:56px;padding-top:20px;border-top:1px solid var(--line);color:var(--dim);font-size:13px}
a{color:var(--accent)}
"""


def human(n):
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


def size(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} {unit}"
        n /= 1024.0
    return "-"


FILES = [
    ("dns.txt", "DNS 规则", "AdGuard Home / AdGuard for Android 的自定义 DNS 过滤器"),
    ("adblock.txt", "完整过滤规则", "浏览器扩展、AdGuard 应用（网络规则 + 元素隐藏 + 例外）"),
    ("allow.txt", "例外清单", "单独加载时用于放行必须可解析的主机"),
    ("domains.txt", "纯域名清单", "Pi-hole / SmartDNS / Diversion 等按域名匹配的引擎"),
]

# 反馈入口：模板文件名必须与 .github/ISSUE_TEMPLATE/ 下的文件一一对应。
# 链接基址一律取 project.json 的 repository_url（GitHub 仓库地址），
# **不能**用 homepage（那是 Pages 订阅站，没有 Issues）。
ISSUE_TEMPLATES = [
    ("false-positive.yml", "误杀反馈", "正常网站或 App 被拦住，影响了正常使用"),
    ("missed-block.yml", "漏拦反馈", "该拦的广告或跟踪域名没有被拦住"),
    ("compatibility.yml", "客户端兼容性反馈", "规则在某个引擎 / 客户端上载入失败或行为不符"),
]

PAGES_HOST_SUFFIX = ".github.io"


def issue_url(repository_url, template_file):
    """拼 GitHub Issue 表单链接。"""
    return repository_url.rstrip("/") + "/issues/new?template=" + template_file



def render(release, report, base_url, project_cfg=None):
    base = base_url if base_url.endswith("/") else base_url + "/"
    cfg = project_cfg or {}
    project = release.get("project") or cfg.get("name", "LucentDNS")
    version = release.get("version", "-")
    generated = release.get("generated_at", "-")
    counts = release.get("counts", {})
    gates = release.get("gates", {})
    files = release.get("files", {})
    sources = release.get("sources", [])

    # 反馈链接只认 repository_url：它是"GitHub 仓库"，Issues 在这里。
    # 拿 homepage（Pages 订阅站）去拼 /issues/new 会生成一个 404 的死链，
    # 所以这里缺失或疑似 Pages 地址时直接报错，不静默回退。
    repository_url = str(cfg.get("repository_url") or "").strip()
    if not repository_url:
        raise SystemExit("project.json 缺少 repository_url，无法生成反馈链接")
    host = repository_url.split("//", 1)[-1].split("/", 1)[0].lower()
    if host.endswith(PAGES_HOST_SUFFIX):
        raise SystemExit(f"repository_url 指向 Pages 站点（{host}），"
                         f"应为 GitHub 仓库地址")

    issue_rows = "".join(
        "<tr><td><a href=\"{u}\">{lb}</a></td><td>{note}</td></tr>".format(
            u=html.escape(issue_url(repository_url, tpl)),
            lb=html.escape(label), note=html.escape(note))
        for tpl, label, note in ISSUE_TEMPLATES)

    gate_ok = bool(gates.get("ok"))
    canary = f"{gates.get('canary_passed', 0)}/{gates.get('canary_total', 0)}"

    rows = []
    for name, label, note in FILES:
        meta = files.get(name, {})
        url = base + name
        rows.append(
            "<tr><td><a href=\"{u}\">{u}</a><div class=\"mono\">{n}</div></td>"
            "<td>{lb}<div class=\"mono\">{note}</div></td>"
            "<td class=\"mono\">{sz}<br>{sh}</td></tr>".format(
                u=html.escape(url), n=html.escape(name), lb=html.escape(label),
                note=html.escape(note), sz=size(meta.get("bytes")),
                sh=html.escape(str(meta.get("sha256", ""))[:16] + "…")))

    src_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td class=\"mono\">{}</td></tr>".format(
            html.escape(s.get("name", s.get("id", ""))),
            html.escape(s.get("license", "")),
            html.escape(str(s.get("contributed", {}).get("block", 0))))
        for s in sources)

    report_html = ""
    if report:
        fetch_rows = "".join(
            "<tr><td>{}</td><td class=\"mono\">{}</td><td class=\"mono\">{}</td></tr>".format(
                html.escape(f.get("id", "")), html.escape(f.get("status", "")),
                size(f.get("bytes")))
            for f in report.get("fetch", []))
        report_html = f"""
<h2>本次构建运行记录</h2>
<p class="sub">下面这些是<b>每次构建都会变</b>的运行态信息（上游是否改动、用了缓存还是现抓），
与发布锁 release.json 分开存放，便于区分"构建过程"和"发布内容"。</p>
<table><thead><tr><th>上游源</th><th>抓取状态</th><th>字节</th></tr></thead>
<tbody>{fetch_rows}</tbody></table>
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(project)} — DNS 广告与跟踪拦截规则</title>
<meta name="description" content="{html.escape(project)} 是一份每日自动构建、经质量闸门与真实 DNS 引擎回归验证的广告与跟踪拦截列表，面向 AdGuard Home 与 AdGuard for Android。">
<style>{CSS}</style>
</head><body><div class="wrap">
<h1>{html.escape(project)}</h1>
<p class="sub">每日自动构建的 DNS 广告与跟踪拦截规则 · 低误杀 · 可追溯 · 可复现</p>

<div class="grid">
  <div class="card"><div class="k">当前版本</div><div class="v mono" style="font-size:17px">{html.escape(version)}</div></div>
  <div class="card"><div class="k">DNS 拦截规则</div><div class="v">{human(counts.get('dns_rules', 0))}</div></div>
  <div class="card"><div class="k">例外放行</div><div class="v">{human(counts.get('allow_domains', 0))}</div></div>
  <div class="card"><div class="k">质量闸门</div><div class="v">{'PASS' if gate_ok else 'FAIL'} <span class="tag {'ok' if gate_ok else 'warn'}">canary {canary}</span></div></div>
</div>
<p class="sub" style="margin-top:14px">构建时间：{html.escape(generated)}（新加坡时间 UTC+08:00）</p>

<h2>订阅地址（固定，不会每天更换）</h2>
<table><thead><tr><th>地址</th><th>用途</th><th>体积 / SHA256</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="sub" style="margin-top:12px">校验和与规则数也可从 <a href="{base}release.json">release.json</a> 读取；
构建运行记录见 <a href="{base}build-report.json">build-report.json</a>。</p>

<h2>AdGuard Home 添加方法</h2>
<ol>
<li>打开 AdGuard Home 管理面板 → <b>过滤器</b> → <b>DNS 黑名单</b> → <b>添加黑名单</b>。</li>
<li>名称填 <code>LucentDNS</code>，URL 填 <code>{base}dns.txt</code>，保存。</li>
<li>在列表里点 <b>更新</b>，确认规则数已载入（约 {human(counts.get('dns_rules', 0))} 条）。</li>
<li>如需自行控制放行，可再单独添加 <code>{base}allow.txt</code> 作为白名单。</li>
</ol>

<h2>AdGuard for Android 使用说明 <span class="tag warn">未完成实体机认证</span></h2>
<p>Android 端目前只做过规则层面验证，<b>尚未完成实体设备兼容性认证</b>，请按评估用途使用：</p>
<ul>
<li>作为 <b>自定义 DNS 过滤器</b>：添加 <code>{base}dns.txt</code>。</li>
<li>作为 <b>自定义内容过滤器</b>：添加 <code>{base}adblock.txt</code>（含网络规则与元素隐藏）。</li>
<li>两者分开测试，不要用 DNS 层的拦截结果代替完整过滤效果。</li>
</ul>

<h2>上游来源</h2>
<table><thead><tr><th>来源</th><th>许可</th><th>DNS 规则贡献</th></tr></thead>
<tbody>{src_rows}</tbody></table>
<p class="sub" style="margin-top:12px">逐源署名与再分发条件见仓库 <code>NOTICE</code>；本项目自身代码与文档以 GPL-3.0-only 发布，
第三方规则数据各自遵循其原许可。</p>
{report_html}
<h2>反馈</h2>
<p>反馈走 GitHub Issue 表单（在仓库 <a href="{html.escape(repository_url)}">{html.escape(repository_url)}</a>）：</p>
<table><thead><tr><th>入口</th><th>适用情况</th></tr></thead>
<tbody>{issue_rows}</tbody></table>
<p class="sub" style="margin-top:12px">提交误杀时请附：域名、所在网络环境、使用的规则文件、规则版本（<code>release.json</code> 里的 <code>version</code>）、期望行为。</p>

<h2>维护原则</h2>
<ul>
<li>宁可少收录，也不牺牲正常使用：父域不整域拦截、例外必须逐条有依据。</li>
<li>构建失败、闸门失败、源缓存超期，一律停止发布，绝不用坏产物覆盖上一版。</li>
<li>每日构建 ≠ 每日发版：固定订阅地址自动更新，正式 Release 只用于里程碑版本。</li>
</ul>

<footer>{html.escape(project)} · 版本 {html.escape(version)} · 规则数据按原许可分发 · 本页由构建流程自动生成</footer>
</div></body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--base-url", default=os.environ.get("LUCENT_BASE_URL", DEFAULT_BASE))
    ap.add_argument("--report", default=os.path.join(ROOT, "audit", "build.report.json"))
    ap.add_argument("--project", default=os.path.join(HERE, "project.json"),
                    help="项目元数据（读取 repository_url 拼反馈链接）")
    args = ap.parse_args()

    with io.open(args.project, encoding="utf-8") as f:
        project_cfg = json.load(f)
    with io.open(os.path.join(args.dist, "release.json"), encoding="utf-8") as f:
        release = json.load(f)
    report = None
    if os.path.exists(args.report):
        with io.open(args.report, encoding="utf-8") as f:
            report = json.load(f)
        # 构建运行记录随发布目录一起提供，供订阅端核对"这一版是怎么来的"
        out = os.path.join(args.dist, "build-report.json")
        with io.open(args.report, "rb") as src, open(out, "wb") as dst:
            dst.write(src.read())

    text = render(release, report, args.base_url, project_cfg)
    path = os.path.join(args.dist, "index.html")
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"index.html 已生成：{path}")
    print(f"  版本 {release['version']}，base-url {args.base_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
