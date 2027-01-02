# -*- coding: utf-8 -*-
"""在临时目录里拉起一台**独立的** AdGuard Home，跑真实 DNS 回归。

为什么不是"读规则文本判对错"：同一份 ||x^ 规则在不同引擎、不同 blocking_mode
下的真实行为并不一样，只有真的发查询才算验收。

隔离原则（本地与 CI 都适用）：
  * 独立 workdir、独立配置、独立端口（默认 DNS 5354 / Web 3001 / 静态 8099）；
  * 不碰系统 DNS、不碰网卡、不碰 hosts、不碰任何已存在的 AGH 实例与配置；
  * 过滤器通过本地回环静态服务提供，测完即弃。

用法：
    python tests/engine_test.py --agh-bin "C:\\Program Files\\AdGuardHome\\AdGuardHome.exe"
    python tests/engine_test.py --agh-bin ./AdGuardHome --dist dist --port 5354

退出码 0 表示：实例启动成功 + 过滤器确实载入 + 回归全部通过。
"""

import argparse
import functools
import http.server
import io
import json
import os
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import dns_query                                   # noqa: E402

# schema 35 配置模板。
# 注意三个结构性坑（都是踩出来的）：
#   1) filters / whitelist_filters / user_rules 在**顶层**，不在 dns 下；
#      blocking_mode 在 filtering 下。写错位置会被 AGH 迁移时静默丢弃。
#   2) 必须设 log.file 指到 workdir，否则这个二进制（GUI 子系统）什么都不输出。
#   3) schema_version 必须是当前版本（35），手写低版本 AGH 会直接静默退出。
CONFIG_TEMPLATE = """\
http:
  address: 127.0.0.1:{http_port}
  session_ttl: 30d
  doh:
    routes:
      - GET /dns-query
      - POST /dns-query
    insecure_enabled: false
  pprof:
    port: 0
    enabled: false
users: []
auth_attempts: 5
block_auth_min: 15
http_proxy: ""
language: en
theme: auto
dns:
  bind_hosts:
    - 127.0.0.1
  port: {dns_port}
  upstream_dns: {upstreams}
  bootstrap_dns: {upstreams}
  fallback_dns: {upstreams}
  upstream_mode: parallel
  upstream_timeout: 5s
  ratelimit: 0
  cache_enabled: false
  cache_optimistic: false
  aaaa_disabled: false
  enable_dnssec: false
  handle_ddr: false
  use_private_ptr_resolvers: false
  serve_plain_dns: true
  refuse_any: true
  hostsfile_enabled: false
  local_ptr_upstreams: []
  private_networks: []
  trusted_proxies:
    - 127.0.0.0/8
  allowed_clients: []
  disallowed_clients: []
  blocked_hosts:
    - version.bind
    - id.server
  bogus_nxdomain: []
  ratelimit_whitelist:
    - 127.0.0.1
tls:
  enabled: false
  port_https: 443
  port_dns_over_tls: 853
  port_dns_over_quic: 853
  port_dnscrypt: 0
  force_https: false
  strict_sni_check: false
querylog:
  enabled: false
  file_enabled: false
  interval: 1d
  size_memory: 1000
  ignored: []
statistics:
  enabled: false
  interval: 1d
  ignored: []
filters:
  - enabled: true
    url: http://127.0.0.1:{http_static_port}/dns.txt
    name: LucentDNS dns
    id: 9000000001
  - enabled: true
    url: http://127.0.0.1:{http_static_port}/allow.txt
    name: LucentDNS allow
    id: 9000000002
whitelist_filters: []
user_rules: []
dhcp:
  enabled: false
  interface_name: ""
  local_domain_name: lan
  dhcpv4:
    gateway_ip: ""
    subnet_mask: ""
    range_start: ""
    range_end: ""
    lease_duration: 86400
    icmp_timeout_msec: 1000
    options: []
  dhcpv6:
    range_start: ""
    lease_duration: 86400
    ra_slaac_only: false
    ra_allow_slaac: false
filtering:
  filtering_enabled: true
  protection_enabled: true
  protection_disabled_until: null
  blocking_mode: null_ip
  blocking_ipv4: ""
  blocking_ipv6: ""
  blocked_response_ttl: 10
  # 必须非 0：AGH 只在"到更新周期"或过滤器缺失时才去拉，interval=0
  # 表示"永不更新"，于是在空 workdir 上会直接加载一个不存在的缓存文件、
  # 规则数为 0，表现为"实例正常但什么都不拦"。
  filters_update_interval: 1
  rewrites_enabled: false
  rewrites: []
  safe_search:
    enabled: false
  safebrowsing_enabled: false
  parental_enabled: false
  safe_fs_patterns: []
  max_http_size: 256MB
  cache_time: 30
log:
  enabled: true
  file: "{log_file}"
  max_age: 1
  max_backups: 0
  max_size: 20
  compress: false
  local_time: false
  verbose: true
os:
  group: ""
  user: ""
  rlimit_nofile: 0
schema_version: 35
"""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):      # 静态服务不需要访问日志刷屏
        pass


def start_static(dist_dir, port):
    handler = functools.partial(_Quiet, directory=dist_dir)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def wait_port(port, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def wait_filtering(dns_port, probe_domain, timeout=180):
    """等过滤器真的载入：轮询一个必拦域名，直到它被拦。

    AGH 启动不保证同步拉过滤器，所以"端口起来了"不等于"规则生效了"。
    """
    end = time.time() + timeout
    last = None
    while time.time() < end:
        r = dns_query.query(probe_domain, ("127.0.0.1", dns_port))
        last = dns_query.verdict(r)
        if last == "blocked":
            return True, last
        time.sleep(2)
    return False, last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agh-bin", required=True, help="AdGuardHome 可执行文件路径")
    ap.add_argument("--dist", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--port", type=int, default=5354, help="测试实例 DNS 端口")
    ap.add_argument("--http-port", type=int, default=3001)
    ap.add_argument("--static-port", type=int, default=8099)
    ap.add_argument("--upstream", default="223.5.5.5",
                    help="逗号分隔，CI 里可换成 1.1.1.1,8.8.8.8")
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--keep", action="store_true", help="测完保留 workdir 便于排查")
    args = ap.parse_args()

    dist = os.path.abspath(args.dist)
    # 可执行文件也必须是绝对路径：Popen 的 cwd 被设成测试 workdir，
    # 相对路径会按 workdir 解析（本地能跑、CI 报 FileNotFoundError 的经典坑）。
    agh_bin = os.path.abspath(args.agh_bin)
    # workdir 必须用绝对路径：AGH 会以 -w 为基准再拼相对路径，
    # 传相对路径时它在 Windows 上会静默什么都不写（日志都不会落盘）。
    work = os.path.abspath(args.workdir) if args.workdir else \
        tempfile.mkdtemp(prefix="lucent-agh-")
    os.makedirs(work, exist_ok=True)
    cfg_path = os.path.join(work, "AdGuardHome.yaml")
    log_path = os.path.join(work, "agh.log")
    upstreams = "[" + ", ".join(
        s.strip() for s in args.upstream.split(",") if s.strip()) + "]"

    with io.open(cfg_path, "w", encoding="utf-8") as f:
        f.write(CONFIG_TEMPLATE.format(
            http_port=args.http_port, dns_port=args.port,
            http_static_port=args.static_port, upstreams=upstreams,
            log_file=log_path.replace("\\", "/")))

    httpd = start_static(dist, args.static_port)
    proc = None
    rc = 1
    try:
        print(f"[1/4] workdir={work}")
        print(f"[2/4] 启动 AGH：{agh_bin}")
        env = dict(os.environ)
        proc = subprocess.Popen(
            [agh_bin, "-c", cfg_path, "-w", work, "--no-check-update"],
            cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)

        if not wait_port(args.port, 60):
            print("      [FAIL] DNS 端口未起来，看日志：")
            _tail(log_path)
            return 2

        print(f"[3/4] 等待过滤器载入（探测 doubleclick.net）...")
        ok, state = wait_filtering(args.port, "doubleclick.net")
        print(f"      探测结果={state}")
        if not ok:
            print("      [FAIL] 过滤器没有生效，看日志：")
            _tail(log_path)
            return 3

        print("[4/4] 265 条回归")
        env2 = dict(os.environ)
        env2["LUCENT_DNS_SERVER"] = f"127.0.0.1:{args.port}"
        env2["LUCENT_DIST"] = dist
        rc = subprocess.call([sys.executable, os.path.join(HERE, "regression.py")],
                             env=env2, cwd=ROOT)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        httpd.shutdown()
        httpd.server_close()
        if proc and not args.keep and not args.workdir:
            shutil.rmtree(work, ignore_errors=True)

    print(f"\nengine_test 退出码 {rc}（0=通过）")
    return rc


def _tail(path, n=40):
    try:
        with io.open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()[-n:]
        print("\n".join("      " + l for l in lines))
    except OSError:
        print("      （无日志）")


if __name__ == "__main__":
    sys.exit(main())
