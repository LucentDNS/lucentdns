# LucentDNS

一份**每天自动构建、经质量闸门与真实 DNS 引擎回归验证**的广告与跟踪拦截列表，面向 AdGuard Home、AdGuard 以及自建 DNS 服务。

它的目标不是把规则数量堆到最大，而是**长期稳定、拦截有效、误杀尽可能少**。为此项目有两条不容妥协的做法：

- **宁可少收录，也不牺牲正常使用**：不整域拦截企业根域，例外必须逐条有证据；
- **构建失败就停止发布**：闸门不过、上游缓存超期、哈希不一致，都不会覆盖上一版正常可用的订阅文件。

> 当前处于 **Preview** 阶段：AdGuard Home 场景已通过真实引擎验收；Android 端尚未完成实体设备认证，详见下文。

---

## 订阅地址（固定，不随版本变化）

订阅一次即可长期使用，每日构建通过后自动更新，地址不会变。**不确定选哪个，就用第一条。**

### 首选：`dns.txt`（DNS 规则）

适用于 AdGuard Home、AdGuard for Android，以及其它支持 AdGuard DNS 规则语法的客户端。
在 DNS 解析层拦截广告与跟踪域名，不需要浏览器插件，也不会改动页面内容。

```
https://lucentdns.github.io/LucentDNS/dns.txt
```

### 其他订阅格式

| 文件 | 规则类型 | 适用场景 | 订阅地址 |
|---|---|---|---|
| `adblock.txt` | 完整 ABP 清单（域名规则 + 网络规则 + 元素隐藏 + 例外） | 浏览器扩展（uBlock Origin 等）、AdGuard 应用的自定义内容过滤器 | `https://lucentdns.github.io/LucentDNS/adblock.txt` |
| `domains.txt` | 纯域名清单（无语法符号） | Pi-hole、SmartDNS、Diversion 等按域名匹配的引擎 | `https://lucentdns.github.io/LucentDNS/domains.txt` |

### 高级用途：`allow.txt`（例外放行）

这不是一份广告拦截订阅，**普通用户不需要添加**。只有当你在上面加了拦截清单、又确实要把某个必用主机的单独放行时，才把它作为白名单 / 例外清单加载：

```
https://lucentdns.github.io/LucentDNS/allow.txt
```

一份带卡片、复制按钮和逐步操作说明的订阅页：<https://lucentdns.github.io/LucentDNS/>

版本、规则数量与逐文件 SHA256 一律以构建产物为准，见下文[「当前版本与统计」](#当前版本与统计)。

## 适用范围

- **适合**：家庭 / 小型办公网络的 DNS 层广告与跟踪拦截；浏览器与 App 内的广告请求、统计上报、弹窗资源。
- **不适合**：把 DNS 拦截当成内容过滤的唯一手段（加密 DNS 与 App 内直连 IP 的广告无法覆盖）；也不适合要求"零误杀"的高合规环境——任何公共规则集都无法承诺零误杀。

## 添加方法

### AdGuard Home

1. 打开 AdGuard Home 管理面板 → **过滤器** → **DNS 黑名单** → **添加黑名单**。
2. 名称填 `LucentDNS`，URL 填 `https://lucentdns.github.io/LucentDNS/dns.txt`，保存。
3. 在列表中点击 **更新**，确认规则数已载入（应与 `release.json` 里的 `dns_rules` 一致）。
4. 需要自行控制放行时，再把 `allow.txt` 作为**白名单**单独添加。

### 浏览器扩展（uBlock Origin 等）

在扩展的「自定义过滤规则 / 订阅列表」里添加 `https://lucentdns.github.io/LucentDNS/adblock.txt`。
注意：这份文件包含域名规则、网络规则、元素隐藏与例外，属于完整 ABP 格式清单。

### Pi-hole / SmartDNS

- Pi-hole：使用 `domains.txt` 作为域名列表（按你的 Pi-hole 版本选择导入方式）。
- SmartDNS：使用 `domains.txt`；若要直接用 `dns.txt`，请确认引擎支持 `||域名^` 语法。

## AdGuard for Android

**当前状态：未完成实体设备认证。**

规则层面已经过同一套解析与闸门校验，但**没有在 Android 实体设备上完成端到端验收**，因此本项目不宣称 Android 兼容性认证。请按评估用途使用，并优先这样验证：

- 作为**自定义 DNS 过滤器**：添加 `dns.txt`（只影响 DNS 解析层）。
- 作为**自定义内容过滤器**：添加 `adblock.txt`（覆盖网络请求规则、例外与元素隐藏）。
- 两者**分开测试**：DNS 层的拦截结果不能代替完整过滤效果。
- 与 AdGuard 自带过滤器同时启用时，先用单一订阅复现问题，再判断冲突来源。

## 更新机制

- **每日自动构建**：新加坡时间 04:17（工作流里按 UTC 书写为 `17 20 * * *`，即前一日 20:17 UTC），同时支持手动触发。
- **每天更新哪些文件**：部署到 GitHub Pages 的是 **7 个文件**，一次构建、同一版本号：
  - `index.html`（订阅页，页面上的数字与时间全部从 `release.json` 现算）
  - 四份规则文件：`dns.txt`、`adblock.txt`、`allow.txt`、`domains.txt`
  - 两个元数据文件：`release.json`（发布锁：版本、计数、逐文件 SHA256、逐源贡献）、`build-report.json`（本次构建的上游抓取状态）

  固定订阅地址指向的就是这 7 个文件，用户订阅一次后不需要手动下载或更新。
- **构建流程**：抓取已批准的上游 → 校验版本与缓存时效 → 解析 / 规整 / 去重 / 冲突裁决 → 生成全部产物 → 格式与质量闸门 → 计算 SHA256 并生成 `release.json` → 发布锁与磁盘产物逐项核对（含"发布目录里不许有多余文件"）→ 真实 AdGuard Home 引擎上的 265 条回归 → 生成订阅页 → 全部通过后才部署到 GitHub Pages。
- **失败即停**：任何一步失败都不部署，线上文件保持上一版；部署前用独立构建目录逐项核对，保证发布目录里所有文件属于**同一版本**。
- **每日构建 ≠ 每日发版**：固定订阅地址随构建自动更新；GitHub Release 只用于里程碑版本。

## 质量门槛与取舍

| 机制 | 说明 |
|---|---|
| 闸门 | 规则格式、公共后缀、拦截与例外冲突、计数一致、canary 断言，任一 critical 项失败即停止发布 |
| 真实引擎回归 | 265 条 DNS 断言跑在一台临时拉起的 AdGuard Home 上，覆盖正常域名、广告域名、推送 / 登录 / 支付等 App 端点、通配符匹配、白名单生效、punycode 域名 |
| 修饰符策略 | 只把 `$all` / `$important` 折算为整域拦截；会连带打死合法第三方资源的修饰符一律进隔离区，不入库 |
| 例外治理 | 每条人工例外都要有依据与审计记录，不做"父域自动放行"，不为减少报错而放宽白名单 |
| 可复现性 | 同一输入 + 同一版本号可逐字节复现；发布锁 `release.json` 只放稳定元数据，抓取状态另存 `build-report.json` |

## 上游来源与声明

本项目聚合多个公开过滤列表，全部来源、许可证与实际贡献见仓库中的 [`NOTICE`](NOTICE)：每个上游单独标明授权与署名要求，**第三方规则数据遵循其各自许可，不会统一套用本项目许可证**。许可证未闭环的来源不进入正式产物。

- 项目自身代码与文档、以及 `build/local/` 下人工维护的规则：**GPL-3.0-only**
- 第三方规则数据：按 `NOTICE` 中逐源标注的许可分发
- 当前启用的源及其逐源贡献数：见 `release.json` 的 `sources` 字段；被禁用的源与禁用原因见仓库内 `build/sources.json` 与 `NOTICE`

## 当前版本与统计

本仓库**不保存**任何构建统计：README 里的数字一旦写死，就会在下次构建后立刻过期。
所有版本信息、规则数量与逐文件 SHA256 只以构建产物为准，随时可查：

| 想看什么 | 去处 |
|---|---|
| 订阅站首页（当前版本、规则数、闸门与 canary 状态、下载链接） | <https://lucentdns.github.io/LucentDNS/> |
| 发布锁 `release.json`（版本、计数、逐文件 SHA256、逐源贡献与许可） | <https://lucentdns.github.io/LucentDNS/release.json> |
| 最近一次构建的运行记录（上游抓取状态、字节数、是否用了缓存） | <https://lucentdns.github.io/LucentDNS/build-report.json> |

> 每日构建只更新 Pages 上的这四份文件与上述两个元数据文件，**不会**向 `main` 提交任何
> 自动更新的统计。历史版本可在仓库的提交记录与（里程碑版本的）GitHub Release 中查。

## 反馈

| 类型 | 入口 | 什么时候用 |
|---|---|---|
| 正常站点被拦（误杀） | [误杀反馈](https://github.com/LucentDNS/LucentDNS/issues/new?template=false-positive.yml) | 网站 / App 被拦截，原本正常的功能不可用 |
| 广告没被拦住（漏拦） | [漏拦反馈](https://github.com/LucentDNS/LucentDNS/issues/new?template=missed-block.yml) | 该拦的广告和跟踪域名没有出现在拦截结果里 |
| 客户端载入报错 / 行为不符 | [客户端兼容性反馈](https://github.com/LucentDNS/LucentDNS/issues/new?template=compatibility.yml) | 规则能在某个引擎 / 客户端上载入，但行为不符合预期 |

提交误杀时请附：域名、查询日志截图、使用的规则文件、规则版本号（`release.json` 里的 `version`）。**能证明是本清单导致的证据（关闭本清单后恢复正常）会显著加快处理。**

## 更新日志

### Preview（首个公开版本）

- 首次公开托管，固定订阅地址上线，每日自动构建。
- AdGuard Home 场景通过真实引擎验收；Android 端明确标注为未完成实体机认证。
- 首个公开版本不纳入许可证不闭环的上游来源。

## 维护原则

1. 低误杀优先：不随意扩大父域拦截，不随意扩大白名单，不降低质量闸门标准。
2. 可追溯：每条规则可回溯到上游来源与构建版本。
3. 可复现：同输入同版本逐字节一致，发布锁与产物逐项核对。
4. 持续更新：每日构建，失败不覆盖上一版可用文件。

## 许可

项目自身以 [GPL-3.0-only](LICENSE) 发布。第三方规则数据的授权与署名要求见 [NOTICE](NOTICE)。
