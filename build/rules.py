# -*- coding: utf-8 -*-
"""规则解析 / 规整 / 校验。

设计原则：**不确定的一律不进产物**，只进 audit 的隔离区（quarantine）由人裁决。
任何一条被丢弃的规则都必须带 reason 代码，不允许静默丢失。

输入是上游各家的原始行，输出是一个归一化的记录：

    {
      "kind":      blank | comment | cosmetic | dns | abp | invalid,
      "domain":    仅 dns 有值，
      "allow":     是否例外规则（@@），
      "wildcard":  域名里是否含 *（含通配符的规则不进纯域名清单）,
      "notes":     规整过程中做过的动作，逐条记录,
      "reason":    仅 invalid 有值,
      "raw":       原始行,
    }
"""

import re

# ---------------------------------------------------------------- 常量

# 元素隐藏类标记，只要命中就是 cosmetic 而不是注释
COSMETIC_MARKERS = ("##", "#@#", "#?#", "#$#", "#%#", "#@$#", "#@?#")

# 合法主机名（已小写、已去通配符）。要求至少两段；末段允许字母 TLD，
# 也允许 IDN 的 punycode TLD（xn--fiqs8s 之类），否则中文域名会被整批误杀。
RE_DOMAIN = re.compile(
    r"^(?=.{4,253}$)"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$"
)

# 这些修饰符不改变"拦整台主机"的语义，可以直接折成普通域名规则
CONVERTIBLE_MODS = {"all", "important"}

RE_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
RE_HOSTS = re.compile(r"^(?:0\.0\.0\.0|127\.0\.0\.1|::1?|::)\s+(\S+)\s*$")

# 双段公共后缀：拦或放这些等同于整片网络，必须人工看
PUBLIC_SUFFIX_2 = {
    "co.uk", "org.uk", "me.uk", "ac.uk", "gov.uk", "net.uk", "sch.uk",
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "ac.cn",
    "co.jp", "or.jp", "ne.jp", "ac.jp", "go.jp",
    "com.hk", "org.hk", "net.hk", "edu.hk", "gov.hk",
    "com.tw", "org.tw", "net.tw", "edu.tw", "gov.tw",
    "co.kr", "or.kr", "go.kr", "ac.kr",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.nz", "net.nz", "org.nz", "govt.nz",
    "com.br", "net.br", "org.br", "gov.br",
    "com.mx", "com.ar", "com.co", "com.pe", "com.ve",
    "co.in", "net.in", "org.in", "gov.in",
    "co.za", "org.za", "gov.za",
    "com.ru", "net.ru", "org.ru", "co.id", "or.id", "go.id",
    "com.sg", "edu.sg", "gov.sg", "com.tr", "gov.tr",
    "com.ua", "co.il", "org.il", "com.my", "com.ph", "com.vn",
    "com.th", "co.th", "com.eg", "com.sa", "com.pk", "com.bd",
    "com.ng", "com.kz", "com.by", "com.ua", "co.ke", "com.gh",
    "com.sb", "com.uy", "com.py", "com.bo", "com.do", "com.gt",
}


def _is_comment(s):
    return (not s) or s.startswith("!") or s.startswith("[")


def _is_cosmetic(s):
    return any(m in s for m in COSMETIC_MARKERS)


def normalize_host(host):
    """把域名锚定规则里的 host 部分规整成纯域名。

    返回 (domain, wildcard, notes)。domain 为 None 表示不可用。
    """
    notes = []
    h = host.strip().rstrip(".")
    if not h:
        return None, False, notes

    if h != h.lower():
        notes.append("lowercased")
    h = h.lower()

    # 前置通配符：||*.a.com^ 与 ||*a.com^ 一律折成 ||a.com^
    # AdGuard 的 ||a.com^ 本来就覆盖 a.com 及其全部子域，保留星号只会让 Pi-hole
    # 这类不吃通配符的客户端失效。
    if h.startswith("*."):
        h = h[2:]
        notes.append("leading-wildcard-stripped")
    elif h.startswith("*"):
        h = h[1:]
        notes.append("partial-wildcard-stripped")

    wildcard = "*" in h
    probe = h.replace("*", "a") if wildcard else h

    if RE_IPV4.match(probe):
        return None, wildcard, notes + ["ip-literal"]

    if probe in PUBLIC_SUFFIX_2:
        return None, wildcard, notes + ["public-suffix"]

    if probe.count(".") == 0:
        return None, wildcard, notes + ["single-label"]

    if "_" in probe:
        return None, wildcard, notes + ["underscore-label"]

    if not RE_DOMAIN.match(probe):
        return None, wildcard, notes + ["bad-domain-syntax"]

    if ":" in probe or "/" in probe:
        return None, wildcard, notes + ["port-or-path"]

    return h, wildcard, notes


def parse_line(raw, source_id=""):
    """解析一行，返回归一化记录。"""
    s = raw.strip()
    rec = {"kind": "blank", "domain": None, "allow": False, "wildcard": False,
           "notes": [], "reason": None, "raw": raw, "source": source_id}

    if not s:
        return rec

    # ---- 注释与表头
    if _is_comment(s):
        rec["kind"] = "comment"
        return rec

    if s.startswith("#"):
        if _is_cosmetic(s):
            rec["kind"] = "cosmetic"
        else:
            rec["kind"] = "comment"
        return rec

    # ---- hosts 写法：0.0.0.0 domain
    m = RE_HOSTS.match(s)
    if m:
        dom, wildcard, notes = normalize_host(m.group(1))
        rec["notes"] = notes + ["from-hosts-line"]
        if dom:
            rec["kind"] = "dns"
            rec["domain"] = dom
            rec["wildcard"] = wildcard
        else:
            rec["kind"] = "invalid"
            rec["reason"] = notes[-1] if notes else "bad-host"
        return rec

    # ---- 例外规则
    allow = s.startswith("@@")
    body = s[2:] if allow else s
    rec["allow"] = allow

    # ---- 纯正则规则，原样留给 ABP 产物
    if body.startswith("/") and body.endswith("/"):
        rec["kind"] = "abp"
        return rec

    # ---- 域名锚定规则 ||host...^
    if body.startswith("||"):
        rest = body[2:]
        core, sep, _mods = rest.partition("$")
        m = re.match(r"^([a-z0-9_.*\-]+)(.*)$", core, re.I)
        if not m:
            rec["kind"] = "abp" if not allow else "abp"
            return rec
        host, tail = m.group(1), m.group(2)

        pure = tail in ("", "^", "^|")
        mods = [m.strip().lower() for m in _mods.split(",") if m.strip()] if sep else []
        if not pure:
            # 带路径 / 查询 / 端口：DNS 表达不了，交给 ABP 产物
            rec["kind"] = "abp"
            return rec

        if mods:
            modset = set(mods)
            if "badfilter" in modset:
                # $badfilter 是"取消另一条规则"，不能当成拦截来用
                rec["kind"] = "invalid"
                rec["reason"] = "badfilter"
                return rec
            if modset <= CONVERTIBLE_MODS:
                # $all / $important 不改变"整台主机都拦"的语义，可安全折算
                rec["notes"].append("modifier-dropped:" + ",".join(mods))
            else:
                # 作用域/资源类型类修饰符：折成整域拦截会同时打死第三方资源，
                # 典型如 $third-party、$popup、$generichide，一律隔离待裁
                rec["kind"] = "invalid"
                rec["reason"] = "scoped-exception" if allow else "domain-with-modifier"
                return rec

        dom, wildcard, notes = normalize_host(host)
        rec["notes"] = notes
        if not dom:
            rec["kind"] = "invalid"
            rec["reason"] = notes[-1] if notes else "bad-host"
            return rec
        rec["kind"] = "dns"
        rec["domain"] = dom
        rec["wildcard"] = wildcard
        return rec

    # ---- 非锚定规则（|http://…、/regex/、纯域名行）
    if not allow:
        cand = body.split("$")[0].strip().rstrip("^")
        if RE_DOMAIN.match(cand.lower()) and "$" not in body:
            dom, wildcard, notes = normalize_host(cand)
            if dom:
                rec["kind"] = "dns"
                rec["domain"] = dom
                rec["wildcard"] = wildcard
                rec["notes"] = notes + ["from-plain-line"]
                return rec

    rec["kind"] = "abp"
    return rec


def is_valid_abp(line):
    """粗筛 ABP 行，挡掉明显坏行（空行、只有修饰符、异常超长）。

    注意：AdGuard 的元素隐藏与 scriptlet 规则动辄上万个域名的 domain 列表，
    原始行长可达 2 万字符，这是合法输入，不能按 4KB 截。
    """
    s = line.strip()
    if not s or len(s) > 262144:
        return False
    if s.startswith("$"):
        # 只有修饰符、没有匹配对象的"全局行为规则"（如 $script,redirect=noopjs）。
        # 在主域列表里单独存在毫无意义，且一旦无 domain= 就是全局破坏，一律不收。
        return False
    return True
