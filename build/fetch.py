# -*- coding: utf-8 -*-
"""抓取层。

要点（这层是 GOODBYEADS 最薄的地方，它只有 curl -s | iconv 的假管道）：
  * 走系统环境变量里的代理，不硬编码；
  * 带 If-None-Match / If-Modified-Since，命中 304 就不重新下载；
  * 每个源都落 sha256 + 字节数，写进 release.json，产物可追溯到具体输入；
  * 单个源失败不会拖垮整条管道：有旧缓存就用旧的并告警，没缓存才算致命。
"""

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "cache")
PREV_DIR = os.path.join(CACHE_DIR, "prev")
META_PATH = os.path.join(CACHE_DIR, "meta.json")
UA = "Mozilla/5.0 (compatible; LucentDNS-build/1.0)"


def keep_prev(path, sid, new_sha):
    """覆盖缓存前，把"上一版内容"另存到 cache/prev/，用于事后精确 diff。

    背景：曾经出现过"上游文件字节数不变、SHA-256 变了"的情况（等长改动，
    例如只改了头部的 last-modified 时间戳），如果直接覆盖缓存就再也无法
    回答"到底哪一行变了"。这里保留上一版，代价是每个源最多多存一份。
    """
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        old = f.read()
    old_sha = hashlib.sha256(old).hexdigest()
    if old_sha == new_sha:
        return None
    os.makedirs(PREV_DIR, exist_ok=True)
    prev_path = os.path.join(PREV_DIR, sid + ".raw")
    with open(prev_path, "wb") as f:
        f.write(old)
    return {"prev_sha256": old_sha, "prev_bytes": len(old),
            "prev_path": prev_path}


def load_meta():
    if os.path.exists(META_PATH):
        with open(META_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_meta(meta):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2, sort_keys=True)


def _http_get(url, prev, timeout=90, retries=3):
    """返回 (body_bytes, meta_delta, status)。304 时 body 为 None。"""
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if prev.get("etag"):
        headers["If-None-Match"] = prev["etag"]
    if prev.get("last_modified"):
        headers["If-Modified-Since"] = prev["last_modified"]

    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                delta = {
                    "etag": resp.headers.get("ETag"),
                    "last_modified": resp.headers.get("Last-Modified"),
                    "http_status": resp.status,
                }
                return body, delta, resp.status
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None, {"http_status": 304}, 304
            last_err = f"HTTP {e.code} {e.reason}"
            if e.code in (403, 404, 410):
                break
        except Exception as e:  # 网络/超时/DNS
            last_err = f"{type(e).__name__}: {e}"
        if attempt < retries:
            time.sleep(2 * attempt)
    raise RuntimeError(last_err or "unknown error")


def fetch_all(sources, allow_missing=False, offline=False):
    """下载全部源，返回 {id: {"path":..., "sha256":..., "bytes":..., "status":...}}"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    meta = load_meta()
    result = {}
    failures = []

    for src in sources:
        sid = src["id"]
        url = src["url"]
        path = os.path.join(CACHE_DIR, sid + ".raw")

        if url.startswith("local:"):
            rel = url.split(":", 1)[1]
            local_path = os.path.normpath(os.path.join(HERE, rel))
            with open(local_path, "rb") as f:
                body = f.read()
            with open(path, "wb") as f:
                f.write(body)
            result[sid] = {
                "path": path, "sha256": hashlib.sha256(body).hexdigest(),
                "bytes": len(body), "status": "local", "url": url,
            }
            continue

        prev = meta.get(sid, {})
        try:
            if offline:
                raise RuntimeError("offline mode")
            body, delta, status = _http_get(url, prev)
            if status == 304:
                if not os.path.exists(path):
                    raise RuntimeError("304 but no cached body")
                with open(path, "rb") as f:
                    body = f.read()
            sha = hashlib.sha256(body).hexdigest()
            keepprev = None
            if status != 304:
                keepprev = keep_prev(path, sid, sha)
                with open(path, "wb") as f:
                    f.write(body)
            meta[sid] = dict(delta, url=url, sha256=sha, bytes=len(body),
                             fetched_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             **(keepprev or {}))
            result[sid] = {"path": path, "sha256": sha, "bytes": len(body),
                           "status": "not-modified" if status == 304 else "downloaded",
                           "url": url}
        except Exception as e:
            if os.path.exists(path):
                with open(path, "rb") as f:
                    body = f.read()
                sha = hashlib.sha256(body).hexdigest()
                result[sid] = {"path": path, "sha256": sha, "bytes": len(body),
                               "status": "stale-cache", "url": url, "error": str(e)}
                print(f"  [warn] {sid} 下载失败，用旧缓存：{e}", file=sys.stderr)
            else:
                failures.append((sid, str(e)))

    save_meta(meta)

    if failures:
        msg = "; ".join(f"{s}: {e}" for s, e in failures)
        if allow_missing:
            print(f"  [warn] 缺源但被允许：{msg}", file=sys.stderr)
        else:
            raise RuntimeError(f"以下源既无缓存也无法下载：{msg}")

    return result


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    return raw.decode("utf-8", errors="replace")
