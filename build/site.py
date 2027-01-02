# -*- coding: utf-8 -*-
"""生成订阅站首页 index.html（GitHub Pages 发布目录里的那一页）。

设计原则（页面体验）：
  * 首屏只回答一件事：这是什么、我该订阅哪个地址、怎么加进去；
  * 订阅地址按"主次"排版，不摊成一张让用户自己挑的平表；
  * 每个订阅卡片都给出「复制订阅地址」与「打开规则文件」两个动作，
    复制失败时展开可手动选中的地址，绝不出现点了没反应的按钮。

工程原则（不变）：
  * 页面上的每个数字都从 release.json 读，不手写、不回填、不冻结；
  * 单文件、零外部依赖（不引 CDN、不引字体、不引统计脚本），离线也能开；
  * 订阅地址一律用 base-url 拼；仓库相关链接一律用 project.json 的
    repository_url（两者混用会生成 404，缺 repository_url 直接构建失败）。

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
:root{
  --bg:#0e1014;--panel:#14171c;--panel2:#181c22;--fg:#e9ecef;--dim:#98a1ab;
  --line:#242a33;--line2:#2f3742;--accent:#5aa9ff;--ok:#3fb950;--warn:#d29922;--bad:#e5534b;
  --r:12px;
}
*{box-sizing:border-box}
html{color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--fg);
  font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}
.wrap{max-width:940px;margin:0 auto;padding:52px 24px 80px}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
p{margin:0 0 12px}
h1{font-size:34px;line-height:1.2;margin:0 0 10px;letter-spacing:-.6px}
h2{font-size:20px;line-height:1.3;margin:48px 0 14px;letter-spacing:-.2px}
h3{font-size:16px;line-height:1.4;margin:0 0 6px}
code,kbd,.url{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace}
code{background:var(--panel2);border:1px solid var(--line);border-radius:5px;padding:1px 6px;font-size:13.5px}
kbd{background:var(--panel2);border:1px solid var(--line2);border-bottom-width:2px;border-radius:4px;padding:0 5px;font-size:12.5px}
.lead{color:var(--dim);font-size:16.5px;margin:0 0 18px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 8px;padding:0;list-style:none}
.chip{border:1px solid var(--line2);border-radius:999px;padding:3px 11px;font-size:12.5px;color:var(--dim)}
.chip.ok{color:var(--ok);border-color:#1f4428;background:#101a13}
.chip.warn{color:var(--warn);border-color:#463814;background:#1a1610}
.card{background:var(--panel);border:1px solid var(--line);border-radius:var(--r);padding:20px 22px}
.card + .card{margin-top:14px}
.card.hero-card{border-color:var(--line2);background:linear-gradient(180deg,#151a21,#12161b);padding:22px}
.card-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 10px}
.card-head h3{margin:0}
.tag{font-size:11.5px;letter-spacing:.3px;border:1px solid var(--line2);border-radius:999px;padding:2px 9px;color:var(--dim);text-transform:uppercase}
.tag.primary{color:var(--accent);border-color:#1d3b57;background:#101a24}
.desc{color:var(--dim);margin:0 0 14px}
.desc b{color:var(--fg);font-weight:600}
.url{display:block;background:var(--panel2);border:1px solid var(--line);border-radius:8px;
  padding:11px 13px;font-size:13.5px;color:#cfd6de;word-break:break-all;overflow-wrap:anywhere;margin:0 0 14px}
.actions{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:7px;
  border:1px solid var(--line2);background:var(--panel2);color:var(--fg);
  border-radius:9px;padding:10px 16px;font-size:14px;font-weight:500;line-height:1.2;
  cursor:pointer;font-family:inherit;transition:background .15s,border-color .15s}
.btn:hover{background:#1e242c;border-color:#3c4553;text-decoration:none}
.btn.primary{border-color:#1d4b70;background:#132b3f;color:#cfe6ff}
.btn.primary:hover{background:#17344c;border-color:#276b9e}
.btn.done{border-color:#1f4428;background:#12241a;color:#8fe0a2}
.btn.failed{border-color:#4a2323;background:#241414;color:#ffb3ae}
.btn:focus-visible,a:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.fallback{margin:14px 0 0;padding:13px 14px;border:1px solid #4a3a12;background:#1a1610;border-radius:8px}
.fallback p{color:#e8d9b4;font-size:13.5px;margin:0 0 9px}
.fallback input{width:100%;padding:9px 11px;border-radius:7px;border:1px solid var(--line2);
  background:#0f1216;color:var(--fg);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}
.meta{color:#7f8892;font-size:12.5px;margin:12px 0 0;word-break:break-all}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin:0}
.grid2 .card{margin:0}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:0 0 14px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.stat .k{color:var(--dim);font-size:12px;letter-spacing:.4px;text-transform:uppercase}
.stat .v{font-size:23px;font-weight:600;margin-top:3px;line-height:1.25}
.stat .v.small{font-size:15px;font-weight:600;letter-spacing:.2px}
.statrow{display:flex;flex-wrap:wrap;gap:8px 18px;color:var(--dim);font-size:13.5px;align-items:center}
.tablewrap{margin:14px 0 0;border:1px solid var(--line);border-radius:10px;overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13.5px;min-width:520px}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child td{border-bottom:0}
th{color:var(--dim);font-weight:500;font-size:12.5px;background:#12151a;white-space:nowrap}
ol.steps{margin:0;padding-left:20px}
ol.steps li{margin:0 0 10px}
ol.steps li:last-child{margin-bottom:0}
ul.plain{margin:0;padding-left:20px}
ul.plain li{margin:0 0 8px}
ul.plain li:last-child{margin-bottom:0}
.note{color:var(--dim);font-size:13.5px;margin:14px 0 0}
.details{margin:44px 0 0;border:1px solid var(--line);border-radius:10px;background:#111418}
.details summary{cursor:pointer;padding:13px 16px;color:var(--dim);font-size:13.5px;list-style-position:inside}
.details summary:hover{color:var(--fg)}
.details .inner{padding:0 16px 16px}
.details[open] summary{border-bottom:1px solid var(--line);margin-bottom:14px}
footer{margin-top:44px;padding-top:18px;border-top:1px solid var(--line);color:#7f8892;font-size:13px;
  display:flex;flex-wrap:wrap;gap:6px 16px;justify-content:space-between}
@media (max-width:640px){
  .wrap{padding:36px 16px 64px}
  h1{font-size:27px}
  h2{font-size:18px;margin-top:36px}
  .card{padding:16px}
  .card.hero-card{padding:18px 16px}
  .actions{gap:8px}
  .btn{width:100%;justify-content:center;padding:12px 14px}
  .url{font-size:12.5px;padding:10px 11px}
  .stats{grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
  .stat .v{font-size:20px}
  .grid2{grid-template-columns:1fr}
  table{min-width:0;font-size:12.5px}
  th,td{padding:8px 9px}
}
"""

# 复制交互：先试异步剪贴板，再退到 execCommand，两者都失败就展开可手动复制的地址。
# 这段脚本不含任何外部请求，也不改变页面内容；调用它的是卡片上的按钮本身。
SCRIPT = """
(function () {
  var buttons = document.querySelectorAll('[data-copy]');
  if (!buttons.length) { return; }
  var RESET_MS = 2200;

  function setState(btn, state, text, cls) {
    btn.dataset.state = state;
    btn.textContent = text;
    btn.classList.remove('done', 'failed');
    if (cls) { btn.classList.add(cls); }
  }

  function showFallback(btn, url) {
    var card = btn.closest ? btn.closest('[data-sub]') : null;
    if (!card || !card.querySelector) { return; }
    var box = card.querySelector('[data-fallback]');
    if (!box) { return; }
    var field = box.querySelector('input');
    if (field) { field.value = url; }
    box.hidden = false;
    if (field && field.focus) { field.focus(); }
    if (field && field.select) { field.select(); }
  }

  function legacyCopy(url) {
    try {
      var ta = document.createElement('textarea');
      ta.value = url;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '0';
      ta.style.left = '0';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      if (ta.select) { ta.select(); }
      var ok = document.execCommand ? document.execCommand('copy') : false;
      document.body.removeChild(ta);
      return ok === true;
    } catch (e) {
      return false;
    }
  }

  function copy(url) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(url).then(function () {
        return true;
      }, function () {
        return legacyCopy(url);
      });
    }
    return Promise.resolve(legacyCopy(url));
  }

  Array.prototype.forEach.call(buttons, function (btn) {
    btn.addEventListener('click', function () {
      var url = btn.getAttribute('data-copy') || '';
      if (!url) { return; }
      return copy(url).then(function (ok) {
        if (ok) {
          setState(btn, 'copied', '已复制 ✓', 'done');
          setTimeout(function () {
            setState(btn, 'idle', '复制订阅地址', null);
          }, RESET_MS);
        } else {
          setState(btn, 'failed', '复制失败，请手动复制', 'failed');
          showFallback(btn, url);
        }
      }, function () {
        setState(btn, 'failed', '复制失败，请手动复制', 'failed');
        showFallback(btn, url);
      });
    });
  });
})();
"""

# 四个固定订阅文件：文件名、展示名、一句话用途。顺序即页面主次顺序。
FILES = {
    "dns.txt": ("DNS 规则", "dns.txt"),
    "adblock.txt": ("完整过滤规则", "adblock.txt"),
    "allow.txt": ("例外放行清单", "allow.txt"),
    "domains.txt": ("纯域名清单", "domains.txt"),
}

# 反馈入口：模板文件名必须与 .github/ISSUE_TEMPLATE/ 下的文件一一对应。
# 链接基址一律取 project.json 的 repository_url（GitHub 仓库地址），
# **不能**用 homepage（那是 Pages 订阅站，没有 Issues）。
ISSUE_TEMPLATES = [
    ("false-positive.yml", "误杀反馈", "正常网站或 App 被拦截，影响了正常使用"),
    ("missed-block.yml", "漏拦反馈", "该拦的广告或跟踪域名没有被拦住"),
    ("compatibility.yml", "客户端兼容性反馈", "规则在某个引擎 / 客户端上载入失败或行为不符"),
]

PAGES_HOST_SUFFIX = ".github.io"


def issue_url(repository_url, template_file):
    """拼 GitHub Issue 表单链接。"""
    return repository_url.rstrip("/") + "/issues/new?template=" + template_file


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


def esc(value):
    return html.escape(str(value), quote=True)


def sub_card(base, name, title, desc, files, badge=None, primary=False,
             meta_extra=None, open_label="打开规则文件"):
    """一张订阅卡片：地址 + 复制按钮 + 打开链接 + 失败兜底。

    data-copy 与页面上显示、兜底框里的地址是同一个字符串（都由 base 现拼），
    因此"复制到的内容"不可能与"看到的地址"不一致。
    """
    url = base + name
    info = files.get(name, {})
    chips = []
    if badge:
        chips.append(f'<span class="tag{" primary" if primary else ""}">{esc(badge)}</span>')
    chips.append(f'<span class="tag">{esc(name)}</span>')
    meta_bits = []
    if info.get("bytes"):
        meta_bits.append(size(info.get("bytes")))
    if info.get("sha256"):
        meta_bits.append("sha256 " + esc(str(info["sha256"])[:16]) + "…")
    if meta_extra:
        meta_bits.append(esc(meta_extra))
    meta = ('<p class="meta">' + " · ".join(meta_bits) + "</p>") if meta_bits else ""
    return f"""<article class="card{' hero-card' if primary else ''}" data-sub>
  <div class="card-head"><h3>{esc(title)}</h3>{''.join(chips)}</div>
  <p class="desc">{desc}</p>
  <code class="url">{esc(url)}</code>
  <div class="actions">
    <button type="button" class="btn{' primary' if primary else ''}" data-copy="{esc(url)}">复制订阅地址</button>
    <a class="btn" href="{esc(url)}">{esc(open_label)}</a>
  </div>
  <div class="fallback" data-fallback hidden>
    <p>自动复制失败。请手动选中下面的地址，按 <kbd>Ctrl</kbd> + <kbd>C</kbd>（macOS 为 <kbd>⌘</kbd> + <kbd>C</kbd>）复制：</p>
    <input type="text" readonly value="{esc(url)}" aria-label="{esc(title)}订阅地址">
  </div>{meta}
</article>"""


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
    repo = repository_url.rstrip("/")

    gate_ok = bool(gates.get("ok"))
    canary = f"{gates.get('canary_passed', 0)}/{gates.get('canary_total', 0)}"
    dns_count = human(counts.get("dns_rules", 0))
    allow_count = human(counts.get("allow_domains", 0))

    # ---------- 订阅区
    primary_card = sub_card(
        base, "dns.txt", "DNS 规则（首选）",
        "适用于 <b>AdGuard Home</b>（已通过真实引擎验收）、AdGuard 的"
        "<b>自定义 DNS 过滤器</b>（含 AdGuard for Android），以及其它支持 "
        "AdGuard DNS 规则语法的客户端。在 DNS 解析层拦截广告与跟踪域名，"
        "不需要浏览器插件，也不会改动页面内容。"
        "规则层与 DNS 引擎层已完成验证，Android 各机型与系统版本的实际兼容性"
        "仍在收集反馈。",
        files, badge="推荐", primary=True,
        meta_extra="每日自动更新，地址固定不变")

    adblock_card = sub_card(
        base, "adblock.txt", "浏览器扩展 / AdGuard 完整过滤",
        "ABP 格式的完整清单：域名规则 + 网络规则 + 元素隐藏 + 例外。"
        "适用于 <b>uBlock Origin</b> 等浏览器扩展，以及 AdGuard 应用的"
        "<b>自定义内容过滤器</b>。",
        files, badge="完整清单")

    domains_card = sub_card(
        base, "domains.txt", "纯域名清单",
        "只有域名，没有语法符号。适用于 <b>Pi-hole</b>、<b>SmartDNS</b>、"
        "<b>Diversion</b> 这类按域名匹配的引擎。",
        files, badge="按域名匹配")

    allow_card = sub_card(
        base, "allow.txt", "高级用途：例外放行",
        "这份清单是<b>放行</b>用的例外，<b>不是</b>广告拦截订阅——普通用户不需要添加它。"
        "只有当你在上面加载了拦截清单、又需要把某些必须可解析的主机单独放行时，"
        "才把它作为白名单 / 例外清单加载。",
        files, badge="非拦截清单")

    # ---------- 版本与质量
    gate_block = (f"PASS <span class=\"tag\">{esc(canary)} canary</span>"
                  if gate_ok else f"FAIL <span class=\"tag\">{esc(canary)} canary</span>")

    # ---------- 上游来源
    src_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td class=\"mono\">{}</td></tr>".format(
            esc(s.get("name", s.get("id", ""))),
            esc(s.get("license", "")),
            human(s.get("contributed", {}).get("block", 0)))
        for s in sources)

    # ---------- 构建运行记录（折叠，放最后，不抢首屏注意力）
    report_html = ""
    if report:
        fetch_rows = "".join(
            "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                esc(f.get("id", "")), esc(f.get("status", "")), size(f.get("bytes")))
            for f in report.get("fetch", []))
        report_html = f"""
<details class="details">
<summary>本次构建运行记录（每次构建都会变：上游是否改动、用了缓存还是现抓）</summary>
<div class="inner">
<div class="tablewrap">
<table><thead><tr><th>上游源</th><th>抓取状态</th><th>字节</th></tr></thead>
<tbody>{fetch_rows}</tbody></table>
</div>
<p class="note">这些是运行态信息，与发布锁 <code>release.json</code> 分开存放，
便于区分"构建过程"和"发布内容"。原始文件：<a href="{base}build-report.json">build-report.json</a>。</p>
</div>
</details>"""

    # ---------- 反馈入口
    issue_rows = "".join(
        "<tr><td><a href=\"{u}\">{lb}</a></td><td>{note}</td></tr>".format(
            u=esc(issue_url(repo, tpl)), lb=esc(label), note=esc(note))
        for tpl, label, note in ISSUE_TEMPLATES)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(project)} — DNS 广告与跟踪拦截规则</title>
<meta name="description" content="{esc(project)} 是一份每日自动构建、经质量闸门与真实 DNS 引擎回归验证的广告与跟踪拦截列表，适用于 AdGuard Home、AdGuard 与自建 DNS 服务。">
<style>{CSS}</style>
</head>
<body>
<div class="wrap">

<header>
  <h1>{esc(project)}</h1>
  <p class="lead">每日自动构建的 DNS 广告与跟踪拦截规则 · 低误杀 · 可追溯 · 可复现</p>
  <ul class="chips">
    <li class="chip warn">Preview</li>
    <li class="chip ok">AdGuard Home 已通过真实引擎验收</li>
    <li class="chip">每日自动更新</li>
    <li class="chip">失败不覆盖上一版</li>
  </ul>
  <p class="note">当前版本 <code>{esc(version)}</code> · {esc(dns_count)} 条 DNS 规则 · 构建于 {esc(generated)}（新加坡时间 UTC+08:00）</p>
</header>

<h2>首选订阅</h2>
{primary_card}
<noscript><p class="fallback"><b>当前浏览器禁用了 JavaScript</b>，按钮的复制功能不可用。
请直接选中上面的地址按 <kbd>Ctrl</kbd> + <kbd>C</kbd> 复制，或点「打开规则文件」查看内容。</p></noscript>

<h2>其他订阅格式</h2>
<div class="grid2">
{adblock_card}
{domains_card}
</div>

<h2>高级用途：例外放行</h2>
{allow_card}

<h2>当前版本与构建质量</h2>
<div class="stats">
  <div class="stat"><div class="k">当前版本</div><div class="v small mono">{esc(version)}</div></div>
  <div class="stat"><div class="k">DNS 拦截规则</div><div class="v">{esc(dns_count)}</div></div>
  <div class="stat"><div class="k">例外放行</div><div class="v">{esc(allow_count)}</div></div>
  <div class="stat"><div class="k">质量闸门</div><div class="v small">{gate_block}</div></div>
</div>
<p class="statrow">
  <span>构建时间：{esc(generated)}（新加坡时间 UTC+08:00）</span>
  <span>可追溯：<a href="{base}release.json">release.json</a>（版本、计数、逐文件 SHA256）</span>
  <span><a href="{base}build-report.json">build-report.json</a>（本次抓取状态）</span>
</p>

<h2>AdGuard Home 添加方法</h2>
<ol class="steps">
  <li>打开 AdGuard Home 管理面板 → <b>过滤器</b> → <b>DNS 黑名单</b> → <b>添加黑名单</b>。</li>
  <li>名称填 <code>{esc(project)}</code>，URL 填 <code>{esc(base)}dns.txt</code>，点保存。</li>
  <li>在列表里点 <b>更新</b>，确认规则数已载入（应与当前版本一致：<b>{esc(dns_count)}</b> 条）。</li>
  <li>需要单独控制放行时，再把 <code>{esc(base)}allow.txt</code> 作为<b>白名单</b>添加（可选，见上文「例外放行」）。</li>
</ol>

<h2>AdGuard for Android</h2>
<p class="desc">Android 上可以先用<b>自定义 DNS 过滤器</b>添加 <code>{esc(base)}dns.txt</code>，
即可获得 DNS 解析层的广告与跟踪域名过滤——不需要额外插件，也不会改动页面内容。</p>
<ul class="plain">
  <li>作为<b>自定义 DNS 过滤器</b>：添加 <code>{esc(base)}dns.txt</code>，只影响 DNS 解析层。</li>
  <li>如果需要<b>页面级的完整过滤</b>，可在 AdGuard 的<b>自定义内容过滤器</b>里添加 <code>{esc(base)}adblock.txt</code>，覆盖网络规则、例外与元素隐藏；它与 DNS 层是两件事。</li>
  <li>两者<b>分开测试</b>：DNS 层的拦截结果不能代替完整过滤效果。</li>
  <li>与 AdGuard 自带过滤器同时启用时，先用单一订阅复现问题，再判断冲突来源。</li>
</ul>
<p class="note">目前已完成规则层与 DNS 引擎层的验证（与其他客户端跑同一套闸门与回归）；不同 Android 设备、系统版本和配置下的实际兼容性仍在持续收集反馈，遇到载入或行为问题请走页末「客户端兼容性反馈」入口。</p>

<h2>其他客户端</h2>
<div class="tablewrap">
<table>
<thead><tr><th>客户端</th><th>用哪个文件</th><th>加载位置</th></tr></thead>
<tbody>
<tr><td>uBlock Origin 等浏览器扩展</td><td><code>adblock.txt</code></td><td>自定义过滤规则 / 订阅列表</td></tr>
<tr><td>AdGuard for Windows / macOS</td><td><code>dns.txt</code> 或 <code>adblock.txt</code></td><td>自定义 DNS 过滤器 / 自定义内容过滤器</td></tr>
<tr><td>Pi-hole</td><td><code>domains.txt</code></td><td>按域名列表导入（视版本选择导入方式）</td></tr>
<tr><td>SmartDNS / Diversion</td><td><code>domains.txt</code></td><td>域名清单；若引擎支持 <code>||域名^</code> 语法也可用 <code>dns.txt</code></td></tr>
</tbody>
</table>
</div>
<p class="note">未列出的客户端没有实测记录，不作兼容性承诺；遇到载入或行为问题请走页末「客户端兼容性反馈」入口。</p>

<h2>上游来源与许可</h2>
<div class="tablewrap">
<table>
<thead><tr><th>上游来源</th><th>许可</th><th>DNS 规则贡献</th></tr></thead>
<tbody>{src_rows}</tbody></table>
</div>
<p class="note">逐源署名与再分发条件见仓库 <a href="{esc(repo)}/blob/main/NOTICE">NOTICE</a>；
本项目自身代码与文档以 <a href="{esc(repo)}/blob/main/LICENSE">GPL-3.0-only</a> 发布，
<b>第三方规则数据各自遵循其原许可</b>，不统一套用本项目许可证。许可证未闭环的来源不进入正式产物。</p>

<h2>反馈</h2>
<p class="desc">反馈走 GitHub Issue 表单（仓库 <a href="{esc(repo)}">{esc(repo)}</a>）：</p>
<div class="tablewrap">
<table><thead><tr><th>入口</th><th>适用情况</th></tr></thead>
<tbody>{issue_rows}</tbody></table>
</div>
<p class="note">提交误杀时请附：域名、所在网络环境、使用的规则文件、规则版本（<code>release.json</code> 里的 <code>version</code>）、期望行为。
能证明是本清单导致的证据（关掉本清单后恢复正常）会显著加快处理。</p>

<h2>维护原则</h2>
<ul class="plain">
  <li>宁可少收录，也不牺牲正常使用：父域不整域拦截，例外必须逐条有依据。</li>
  <li>构建失败、闸门失败、源头缓存异常，一律停止发布，<b>绝不用坏产物覆盖上一版</b>。</li>
  <li>每日构建 ≠ 每日发版：固定订阅地址自动更新，GitHub Release 只用于里程碑版本。</li>
</ul>
<p class="note">项目链接：
<a href="{esc(repo)}">{esc(repo)}</a> ·
<a href="{esc(repo)}/blob/main/README.md">README</a> ·
<a href="{esc(repo)}/blob/main/NOTICE">NOTICE</a> ·
<a href="{esc(repo)}/blob/main/LICENSE">LICENSE</a></p>

{report_html}

<footer>
  <span>{esc(project)} · 版本 {esc(version)}</span>
  <span>规则数据按原许可分发 · 本页由构建流程自动生成</span>
</footer>
</div>
<script>{SCRIPT}</script>
</body>
</html>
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
