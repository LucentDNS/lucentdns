# tests —— 真实 DNS 引擎回归

这三支脚本是"验收不是看规则文本，而是看真实解析结果"的落地实现，本地与 CI 用同一份代码。

| 文件 | 作用 |
|---|---|
| `dns_query.py` | 极简 DNS 客户端（只用标准库，UDP 直发，解析 rcode 与 A/AAAA） |
| `engine_test.py` | 在**临时目录**拉起一台独立 AdGuard Home，等过滤器真的载入，然后跑回归 |
| `regression.py` | 265 条断言：canary / 正常域名 / 广告域名 / 极光推送专项 / 通配符 / 白名单 / punycode / App 端点 |

## 本地怎么跑

```bash
# 1) 需要一份 AdGuardHome 可执行文件（版本要与验收版本一致，本项目用 v1.0.3）
#    官方下载：https://github.com/AdguardTeam/AdGuardHome/releases

# 2) 拉起独立实例并回归（默认 DNS 5354 / Web 3001 / 静态 8099，全部只绑 127.0.0.1）
python tests/engine_test.py --agh-bin /path/to/AdGuardHome --dist dist
```

只想对着已在跑的实例打一遍：

```bash
LUCENT_DNS_SERVER=127.0.0.1:5354 LUCENT_DIST=dist python tests/regression.py
```

## 隔离承诺

- 独立 workdir、独立配置、独立端口；不改系统 DNS、不改网卡、不改 hosts、不改任何已有实例与配置；
- 过滤器通过本机回环静态服务提供，测完即删 workdir；
- 失败条数 > 0 时 `regression.py` 退出码为 1，`engine_test.py` 同样以非 0 退出，CI 会因此停止发布。

## 为什么不能省掉这一步

同一份 `||域名^` 规则，在不同引擎、不同 `blocking_mode`、不同缓存状态下行为并不相同。
本项目历史上出现过"规则数看起来对、实际一条都没生效"的情况（过滤器更新周期为 0 时
AdGuard Home 会直接加载一个不存在的缓存文件），只有真的发 DNS 查询才能发现。
