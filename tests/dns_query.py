# -*- coding: utf-8 -*-
"""极简 DNS 客户端（只用标准库）。

直接发 UDP 报文解析 rcode 与 A/AAAA，不依赖 nslookup 的文本输出格式，
也不会误打到 53 端口的生产实例。

服务地址由环境变量 LUCENT_DNS_SERVER 提供，形如 127.0.0.1:5354。
"""

import os
import random
import socket
import struct


def server_from_env(default="127.0.0.1:5354"):
    raw = os.environ.get("LUCENT_DNS_SERVER", default)
    host, _, port = raw.partition(":")
    return (host or "127.0.0.1", int(port or 5354))


def query(name, server=None, qtype=1, timeout=4.0):
    server = server or server_from_env()
    tid = random.randint(0, 0xFFFF)
    flags = 0x0100  # RD
    header = struct.pack("!HHHHHH", tid, flags, 1, 0, 0, 0)
    q = b""
    for part in name.rstrip(".").split("."):
        q += bytes([len(part)]) + part.encode("ascii")
    q += b"\x00" + struct.pack("!HH", qtype, 1)
    pkt = header + q

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(pkt, server)
        data, _ = s.recvfrom(4096)
    except socket.timeout:
        return {"name": name, "rcode": "TIMEOUT", "a": [], "aaaa": [], "an": 0}
    finally:
        s.close()

    (_tid, rflags, _qd, ancount, _ns, _ar) = struct.unpack("!HHHHHH", data[:12])
    rcode = rflags & 0x000F
    i = 12
    while data[i] != 0:          # 跳过问题段的 QNAME
        i += data[i] + 1
    i += 5                        # QTYPE + QCLASS

    a, aaaa = [], []
    for _ in range(ancount):
        while True:               # 名字可能带压缩指针
            ln = data[i]
            if ln == 0:
                i += 1
                break
            if ln & 0xC0 == 0xC0:
                i += 2
                break
            i += ln + 1
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[i:i + 10])
        i += 10
        rdata = data[i:i + rdlen]
        i += rdlen
        if rtype == 1 and rdlen == 4:
            a.append(".".join(str(b) for b in rdata))
        elif rtype == 28 and rdlen == 16:
            aaaa.append(":".join(f"{rdata[j]:02x}{rdata[j + 1]:02x}"
                                 for j in range(0, 16, 2)))

    return {"name": name, "rcode": rcode, "a": a, "aaaa": aaaa, "an": ancount}


def verdict(r, block_ip="0.0.0.0"):
    """把回包包成可判定状态：blocked / resolved / nxdomain / refused / timeout / empty"""
    if r["rcode"] == "TIMEOUT":
        return "timeout"
    if r["rcode"] == 3:
        return "nxdomain"
    if any(ip == block_ip for ip in r["a"]) or any(
            ip in ("::", "0:0:0:0:0:0:0:0") for ip in r["aaaa"]):
        return "blocked"
    if r["a"] or r["aaaa"]:
        return "resolved"
    if r["rcode"] == 5:
        return "refused"
    return "empty"
