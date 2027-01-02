# -*- coding: utf-8 -*-
"""许可证准入：构建开始前的硬性前置检查。

为什么要有这一层：`enabled` 字段只是人的意图，它本身不构成任何保证 ——
一次手滑把 `enabled` 改成 true，或者新增一个源时忘了写许可结论，产物就会
带着许可未闭环的规则一起发布出去，而且这件事在规则文本里看不出来。

所以规则很窄、很硬，且**在任何网络抓取与产物生成之前**执行：

  1. 所有启用源的 `license_verified` 必须为 true；
  2. 所有启用源不得是 `license_note_status: unresolved`；
  3. `license_audit.isolated_sources` 里的源一律不得启用；
  4. 启用源必须写明 `license` 字段（空许可等同于未说明）。

任何一条不满足 → 构建直接失败。这里**没有**任何降级开关：
`--offline`、`--allow-missing`、stale-cache 都只影响抓取层，不能绕过准入；
抓取层也不会把"缺源但被允许"当成许可结论。

被禁用的源不做检查（它们不进入产物），但仍要求出现在 `isolated_sources`
与其自身条目之间保持一致，避免"隔离名单与清单脱钩"这种静默漂移。
"""

ISOLATED_KEY = "isolated_sources"


def _norm_step(value):
    return str(value or "").strip().lower()


def admission(sources_cfg):
    """返回 (ok, problems)。problems 是可直接打印的中文条目。

    sources_cfg 为 build/sources.json 解析后的字典，只读、不被修改。
    """
    problems = []
    sources = sources_cfg.get("sources") or []
    audit = sources_cfg.get("license_audit") or {}
    isolated = [str(x) for x in (audit.get(ISOLATED_KEY) or [])]
    isolated_set = set(isolated)
    by_id = {str(s.get("id")): s for s in sources}

    for src in sources:
        sid = str(src.get("id"))
        if not src.get("enabled", True):
            continue

        if sid in isolated_set:
            problems.append(
                f"{sid}: 在 license_audit.{ISOLATED_KEY} 中被隔离，不得 enabled=true")
        if src.get("license_verified") is not True:
            problems.append(
                f"{sid}: license_verified={src.get('license_verified')!r}，启用源必须为 true")
        if _norm_step(src.get("license_note_status")) == "unresolved":
            problems.append(f"{sid}: license_note_status=unresolved，许可未闭环不得启用")
        if not str(src.get("license") or "").strip():
            problems.append(f"{sid}: 缺少 license 字段，启用源必须写明许可")

    # 隔离名单与源清单必须双向一致：既不允许"名单里的源被悄悄启用"，
    # 也不允许"名单里的源在清单里消失"（后者会让隔离理由失去落点）。
    for sid in isolated:
        if sid not in by_id:
            problems.append(
                f"{ISOLATED_KEY} 中的 {sid} 不在 sources 清单里（隔离名单与清单不一致）")

    return (not problems), problems


def describe(sources_cfg):
    """一行摘要，写进构建日志，便于判断"这次到底按什么许可准入跑的"。"""
    sources = sources_cfg.get("sources") or []
    audit = sources_cfg.get("license_audit") or {}
    enabled = [s for s in sources if s.get("enabled", True)]
    isolated = audit.get(ISOLATED_KEY) or []
    return (f"启用 {len(enabled)} 个源（许可全部已验证、均不在隔离名单），"
            f"隔离 {len(isolated)} 个：{', '.join(map(str, isolated)) or '无'}")
