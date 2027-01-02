# -*- coding: utf-8 -*-
"""LucentDNS 265 条 DNS 引擎回归。

对着一台**真实的 AdGuard Home** 发 DNS 查询，判定"实际解析结果"而不是"规则文本"。
默认服务地址 127.0.0.1:5354（本地隔离实例），CI 里由 tests/engine_test.py 拉起。

分组：
  A-canary      canary.json 里的语义断言（期望来自构建期模型）
  B-正常域名     普通站点必须能解析
  C-广告域名     广告/跟踪域必须被拦（含 D-001 产品策略放行项）
  C2-outbrain    outbrain 企业根域放行不连带放开广告子域
  D-jpush        极光推送专项
  E-通配符       通配符实际匹配行为（命中 + 不误命中 + 前导星号规整）
  F-白名单       90 条例外逐条打，必须都不再被拦
  G-punycode     xn-- 规则与合法中文域名
  H-App误杀      常见 App 推送/登录/支付/地图/内容/系统更新域名

用法：
    python tests/regression.py                # 打 127.0.0.1:5354，读 dist/
    LUCENT_DNS_SERVER=127.0.0.1:5355 LUCENT_DIST=/path/to/dist python tests/regression.py
失败条数 > 0 时退出码为 1。
"""

import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIST = os.environ.get("LUCENT_DIST", os.path.join(ROOT, "dist"))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "build"))

import dns_query                                  # noqa: E402

SERVER = dns_query.server_from_env()
rows = []


def probe(domain, expect, group, why="", policy=False):
    r = dns_query.query(domain, SERVER)
    v = dns_query.verdict(r)
    if expect == "block":
        ok = v == "blocked"
    elif expect == "allow":
        ok = v != "blocked"
    else:                       # expect=None 只记录，不判定
        ok = True
    rows.append({"group": group, "domain": domain, "expect": expect,
                 "got": v, "ok": ok, "a": r["a"][:2], "rcode": r["rcode"],
                 "why": why, "policy": policy})
    return v, ok


# ---------------- A canary
with io.open(os.path.join(ROOT, "build", "canary.json"), encoding="utf-8") as f:
    canary = json.load(f)
for it in canary["must_block"]:
    probe(it["domain"], "block", "A-canary",
          ("critical " if it.get("critical") else "") + it.get("why", ""))
for it in canary["must_allow"]:
    probe(it["domain"], "allow", "A-canary",
          ("critical " if it.get("critical") else "") + it.get("why", ""))

# ---------------- B 正常域名
NORMAL = [
    "qq.com", "www.qq.com", "weixin.qq.com", "www.baidu.com", "www.taobao.com",
    "www.jd.com", "www.bilibili.com", "www.zhihu.com", "music.163.com",
    "www.douyin.com", "www.meituan.com", "www.aliyun.com", "www.gov.cn",
    "github.com", "raw.githubusercontent.com", "cdn.jsdelivr.net",
    "registry.npmjs.org", "pypi.org", "login.microsoftonline.com",
    "accounts.google.com", "www.wikipedia.org", "stackoverflow.com",
    "www.apple.com", "swdist.apple.com", "aus5.mozilla.org",
    "update.googleapis.com", "dl.google.com", "www.amazon.cn",
]
for d in NORMAL:
    probe(d, "allow", "B-正常域名", "应能正常解析")

# ---------------- C 广告域名
# 产品策略 D-001（audit/m3/policy.md）：不拦企业根域，只拦有广告用途证据的具体子域。
# 256→259 的原始记录冻结在 audit/m3/result.v1.json，不改写历史成绩。
POLICY_ALLOW = {
    "outbrain.com": "策略：不拦企业根域，广告子域单独拦（已实测生效）",
}
ADS = [
    "doubleclick.net", "ad.doubleclick.net", "googleads.g.doubleclick.net",
    "pagead2.googlesyndication.com", "adservice.google.com",
    "app-measurement.com", "google-analytics.com", "ad.qq.com",
    "ads.95516.com", "hm.baidu.com", "cpro.baidu.com", "gdt.qq.com",
    "pos.baidu.com", "cnzz.com", "umeng.com",
    "adnxs.com", "criteo.com", "taboola.com", "outbrain.com",
]
for d in ADS:
    if d in POLICY_ALLOW:
        probe(d, "allow", "C-广告域名", POLICY_ALLOW[d], policy=True)
    else:
        probe(d, "block", "C-广告域名", "应被拦截")

# ---------------- C2 outbrain 广告子域必须仍然被拦
OB = ["widgets.outbrain.com", "log.outbrain.com", "paid.outbrain.com",
      "stas.outbrain.com", "amplifypixel.outbrain.com", "odb.outbrain.com"]
for d in OB:
    probe(d, "block", "C2-outbrain子域", "根域放行不连带放开广告子域")

# ---------------- D jpush 专项
JPUSH = {
    "jpush.cn": "block", "api.jpush.cn": "allow", "stats.jpush.cn": "block",
    "bjuser.jpush.cn": "block", "config.jpush.cn": "block",
    "jpush.io": "block", "sis.jpush.io": "block", "stats.jpush.io": "block",
    "sdk.jpush.cn": None, "im.jpush.cn": None, "r.jpush.cn": None,
}
for d, e in JPUSH.items():
    probe(d, e, "D-jpush", "极光推送专项")

# ---------------- E 通配符
def wildcard_probes():
    with io.open(os.path.join(DIST, "dns.txt"), encoding="utf-8") as f:
        txt = f.read().splitlines()
    wild = [l[2:-1] for l in txt
            if l.startswith("||") and l.endswith("^") and "*" in l]
    picked, seen = [], set()
    for w in wild:
        i = w.find("*")
        pre, post = w[:i], w[i + 1:]
        if not pre or len(pre) < 3 or pre in seen:
            continue
        seen.add(pre)
        picked.append((w, pre, post))
        if len(picked) >= 6:
            break
    out = []
    for w, pre, post in picked:
        m = pre + "zzq" + post
        nm = pre[:-1] + "z" + "zzq" + post
        out.append((w, m, nm))
    return out, len(wild)


wild_rules, wild_total = wildcard_probes()
for w, m, _nm in wild_rules:
    probe(m, "block", "E-通配符", f"命中 ||{w}^")
for w, _m, nm in wild_rules:
    probe(nm, "allow", "E-通配符", f"不应命中 ||{w}^")
# 前导星号规整后：父域与子域都要被拦
for d in ("diwodiwo.xyz", "a.diwodiwo.xyz", "exaapi.com", "x.exaapi.com"):
    probe(d, "block", "E-通配符", "前导 * 规整为父域规则")

# ---------------- F 白名单
with io.open(os.path.join(DIST, "allow.txt"), encoding="utf-8") as f:
    allow_txt = f.read().splitlines()
allow_domains = [l[4:-1] for l in allow_txt
                 if l.startswith("@@||") and l.endswith("^")]
for d in allow_domains:
    probe(d, "allow", "F-白名单", "例外必须不再被拦")

# ---------------- G punycode
with io.open(os.path.join(DIST, "dns.txt"), encoding="utf-8") as f:
    puny = [l[2:-1] for l in f.read().splitlines()
            if l.startswith("||") and "xn--" in l]
for d in puny[:6]:
    probe(d, "block", "G-punycode", "拦截 punycode 规则")
for d in ("xn--fiqs8s", "www.xn--fiqs8s"):
    probe(d, None, "G-punycode", "剔除 TLD 本身，仅观察")

# ---------------- H App 误杀扫描
APP = [
    "api.getui.com", "sdk.getui.com", "msg.igexin.com", "api.igexin.com",
    "api.push.hicloud.com", "push.hicloud.com", "api.vivo.com.cn",
    "api.oppo.com", "open.oppomobile.com", "push.xmpush.xiaomi.com",
    "accounts.qq.com", "xui.ptlogin2.qq.com", "open.weixin.qq.com",
    "login.taobao.com", "passport.baidu.com", "passport.jd.com",
    "appleid.apple.com", "login.live.com",
    "api.alipay.com", "openapi.alipay.com", "mobilegw.alipay.com",
    "api.mch.weixin.qq.com", "pay.qq.com", "api.paypal.com",
    "api.map.baidu.com", "restapi.amap.com", "api.map.qq.com",
    "api.bilibili.com", "i0.hdslb.com", "upos-sz-mirrorcos.bilivideo.com",
    "api.douyin.com", "lf-cdn-tos.bytescm.com", "api.zhihu.com",
    "pic1.zhimg.com", "api.weibo.com", "img.alicdn.com", "gw.alicdn.com",
    "api.github.com", "codeload.github.com", "unpkg.com",
    "files.pythonhosted.org", "api.openai.com", "registry-1.docker.io",
    "update.miui.com", "api.miui.com", "update.hicloud.com",
    "ota.nokia.com", "cdn.pkg.wps.cn",
    "api.jd.com", "api.meituan.com", "api.ximalaya.com", "api.qixin.com",
    "www.12306.cn", "kyfw.12306.cn", "api.dingtalk.com", "dingtalk.com",
]
for d in APP:
    probe(d, "allow", "H-App误杀", "App 关键域名不应被拦")

# ---------------- 汇总
out_path = os.environ.get("LUCENT_RESULT", os.path.join(HERE, "result.json"))
with io.open(out_path, "w", encoding="utf-8") as f:
    f.write(json.dumps({"server": "%s:%d" % SERVER,
                        "dist": DIST,
                        "wild_rules_total": wild_total,
                        "wild_sampled": len(wild_rules),
                        "rows": rows}, ensure_ascii=False, indent=2))

groups = {}
for r in rows:
    groups.setdefault(r["group"], []).append(r)

print(f"{'组':16s}{'条数':>6s}{'通过':>6s}{'失败':>6s}")
print("-" * 36)
for g, rs in groups.items():
    ok = sum(1 for r in rs if r["ok"])
    print(f"{g:16s}{len(rs):>6d}{ok:>6d}{len(rs) - ok:>6d}")
print("-" * 36)
total_ok = sum(1 for r in rows if r["ok"])
print(f"合计 {len(rows)} 条，通过 {total_ok}，失败 {len(rows) - total_ok}")

fails = [r for r in rows if not r["ok"]]
if fails:
    print("\n失败明细：")
    for r in fails:
        print(f"  [{r['group']}] {r['domain']:38s} 期望={r['expect']:5s} "
              f"实际={r['got']:9s} {r['a']}  {r['why']}")

print(f"\n通配符规则总数 {wild_total}，抽样 {len(wild_rules)} 条双向验证")
sys.exit(0 if not fails else 1)
