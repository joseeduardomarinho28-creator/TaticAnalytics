#!/usr/bin/env python3
"""Reproducible E2E verification and latency benchmark for TA-194 session auth.

Usage:
    python scripts/benchmark-ta194-session.py --java <path/to/java.exe> --jar <path/to/spring.jar>
"""
import argparse
import hashlib
import hmac
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time


def find_free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port: int, timeout: float = 25.0) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def hkdf_expand(prk: bytes, info: bytes) -> bytes:
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def lp(data: bytes) -> bytes:
    return struct.pack(">Q", len(data)) + data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--java", required=True, help="Path to java.exe")
    parser.add_argument("--jar", required=True, help="Path to spring.jar")
    parser.add_argument(
        "--sample",
        default=os.path.join("java_core", "src", "main", "resources", "tracking_sample.json"),
        help="Path to tracking_sample.json",
    )
    parser.add_argument("--requests", type=int, default=20, help="Benchmark request count")
    args = parser.parse_args()

    lib_dir = tempfile.mkdtemp(prefix="ta194-e2e-lib-")
    env = os.environ.copy()
    env["TATICANALYTICS_LIBRARY_DIRECTORY"] = lib_dir

    # 1. Authenticated mode
    port_auth = find_free_port()
    secret = os.urandom(32)
    proc_auth = subprocess.Popen(
        [
            args.java,
            "-Dfile.encoding=UTF-8",
            "-Dtaticanalytics.server.handshake-stdin=true",
            "-jar",
            args.jar,
            "--server.address=127.0.0.1",
            f"--server.port={port_auth}",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert proc_auth.stdin is not None
    proc_auth.stdin.write((secret.hex() + "\n").encode("ascii"))
    proc_auth.stdin.flush()
    proc_auth.stdin.close()

    try:
        assert wait_port(port_auth), "auth Spring failed to start"
        conn = http.client.HTTPConnection("127.0.0.1", port_auth, timeout=15)

        # Unauthenticated -> 401 empty body
        conn.request("GET", "/api/v1/analytics/players")
        r = conn.getresponse()
        body = r.read()
        assert r.status == 401 and len(body) == 0, f"expected 401 empty, got {r.status}"
        print("E2E unauthenticated -> 401 empty body: OK")

        # Handshake + HKDF
        c_nonce = os.urandom(32)
        conn.request("GET", f"/api/v1/handshake?nonce={c_nonce.hex()}")
        r = conn.getresponse()
        hs = json.loads(r.read())
        assert r.status == 200
        sid = hs["sessionId"]
        s_nonce_hex = hs["serverNonce"]
        expected_hs = hmac.new(
            secret,
            f"ta-handshake-v2:{c_nonce.hex()}:{s_nonce_hex}:{sid}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        assert hmac.compare_digest(hs["hmac"], expected_hs)
        prk = hmac.new(c_nonce + bytes.fromhex(s_nonce_hex), secret, hashlib.sha256).digest()
        req_key = hkdf_expand(prk, f"ta-session-v1-req:{sid}".encode("utf-8"))
        resp_key = hkdf_expand(prk, f"ta-session-v1-resp:{sid}".encode("utf-8"))
        print("E2E handshake + HKDF: OK")

        empty_sha = hashlib.sha256(b"").hexdigest()

        def signed_get(path: str, counter: int) -> tuple[int, bytes]:
            req_mac = hmac.new(
                req_key,
                f"ta-req-v2\nGET\n{path}\n\n{counter}\n{empty_sha}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            conn.request(
                "GET",
                path,
                headers={
                    "X-TA-Session": sid,
                    "X-TA-Counter": str(counter),
                    "X-TA-Body-Sha256": empty_sha,
                    "X-TA-Mac": req_mac,
                },
            )
            resp = conn.getresponse()
            data = resp.read()
            exp_rmac = hmac.new(
                resp_key,
                f"ta-resp-v2\n{req_mac}\n{resp.status}\n{hashlib.sha256(data).hexdigest()}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            assert hmac.compare_digest(resp.getheader("X-TA-Resp-Mac") or "", exp_rmac)
            return resp.status, data

        # Open sample match
        st, data = signed_get("/api/v1/analytics/players", 1)
        assert st == 200 and len(json.loads(data)) > 0
        print(f"E2E open sample match (/players): 200, {len(json.loads(data))} players, X-TA-Resp-Mac valid")

        # Multipart upload (simulating accented filename "partida_são_paulo.json" sanitized to ASCII)
        with open(args.sample, "rb") as f:
            file_bytes = f.read()
        raw_filename = "partida_são_paulo.json"
        safe_filename = "".join(
            c if (c.isascii() and (c.isalnum() or c in "._-")) else "_"
            for c in raw_filename
        ).strip(".") or "tracking.json"
        meta_bytes = json.dumps(
            {"homeTeam": "São Paulo", "awayTeam": "João FC", "competition": "E2E"}
        ).encode("utf-8")
        h = hashlib.sha256()
        for name, fname, ct, content in [
            (b"file", safe_filename.encode("utf-8"), b"application/json", file_bytes),
            (b"metadata", b"", b"application/json", meta_bytes),
        ]:
            h.update(lp(name))
            h.update(lp(fname))
            h.update(lp(ct))
            h.update(lp(content))
        mp_sha = h.hexdigest()
        boundary = "----TA194E2EBoundary"
        ct_hdr = f"multipart/form-data; boundary={boundary}"
        mp_body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe_filename}"\r\nContent-Type: application/json\r\n\r\n'.encode()
            + file_bytes
            + b"\r\n"
            + f'--{boundary}\r\nContent-Disposition: form-data; name="metadata"\r\nContent-Type: application/json\r\n\r\n'.encode()
            + meta_bytes
            + b"\r\n"
            + f"--{boundary}--\r\n".encode()
        )
        mac_up = hmac.new(
            req_key,
            f"ta-req-v2\nPOST\n/api/v1/analytics/library\n{ct_hdr.lower()}\n2\n{mp_sha}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        conn.request(
            "POST",
            "/api/v1/analytics/library",
            body=mp_body,
            headers={
                "Content-Type": ct_hdr,
                "X-TA-Session": sid,
                "X-TA-Counter": "2",
                "X-TA-Body-Sha256": mp_sha,
                "X-TA-Mac": mac_up,
            },
        )
        resp = conn.getresponse()
        up_data = resp.read()
        exp_rmac = hmac.new(
            resp_key,
            f"ta-resp-v2\n{mac_up}\n{resp.status}\n{hashlib.sha256(up_data).hexdigest()}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        assert resp.status == 201 and hmac.compare_digest(resp.getheader("X-TA-Resp-Mac") or "", exp_rmac)
        print("E2E multipart upload: 201 Created, X-TA-Resp-Mac valid")

        # Benchmark signed requests
        t0 = time.perf_counter()
        for i in range(3, 3 + args.requests):
            st, _ = signed_get("/api/v1/analytics/players", i)
            assert st == 200
        signed_ms = (time.perf_counter() - t0) * 1000.0 / args.requests
        conn.close()
    finally:
        proc_auth.terminate()
        proc_auth.wait(timeout=10)

    # 2. Standalone mode benchmark
    port_plain = find_free_port()
    proc_plain = subprocess.Popen(
        [
            args.java,
            "-Dfile.encoding=UTF-8",
            "-jar",
            args.jar,
            "--server.address=127.0.0.1",
            f"--server.port={port_plain}",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        assert wait_port(port_plain), "standalone Spring failed to start"
        conn = http.client.HTTPConnection("127.0.0.1", port_plain, timeout=15)
        conn.request("GET", "/api/v1/analytics/players")
        conn.getresponse().read()  # warmup
        t0 = time.perf_counter()
        for _ in range(args.requests):
            conn.request("GET", "/api/v1/analytics/players")
            r = conn.getresponse()
            r.read()
            assert r.status == 200
        plain_ms = (time.perf_counter() - t0) * 1000.0 / args.requests
        conn.close()
    finally:
        proc_plain.terminate()
        proc_plain.wait(timeout=10)

    shutil.rmtree(lib_dir, ignore_errors=True)
    print(
        f"BENCHMARK ({args.requests} reqs): signed={signed_ms:.2f} ms/req, "
        f"standalone={plain_ms:.2f} ms/req, overhead={signed_ms - plain_ms:+.2f} ms/req"
    )


if __name__ == "__main__":
    main()
