import asyncio
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import parse_trusted_proxy_networks
from app.main import create_app
from app.middleware import RequestSizeLimitMiddleware, validate_or_generate_request_id
from app.rate_limit import SlidingWindowRateLimiter, resolve_client_ip


class RateLimitingTests(unittest.TestCase):
    def test_rate_limiter_enforces_limit_returns_retry_after_and_resets_after_window(self):
        now = [100.0]
        limiter = SlidingWindowRateLimiter(window_seconds=60.0, clock=lambda: now[0])

        d1 = limiter.check("research", "198.51.100.1", 2)
        d2 = limiter.check("research", "198.51.100.1", 2)
        d3 = limiter.check("research", "198.51.100.1", 2)

        self.assertTrue(d1.allowed)
        self.assertEqual(d1.remaining, 1)
        self.assertTrue(d2.allowed)
        self.assertEqual(d2.remaining, 0)
        self.assertFalse(d3.allowed)
        self.assertEqual(d3.retry_after, 60)

        # Advance past window -> bucket resets cleanly
        now[0] = 161.0
        d4 = limiter.check("research", "198.51.100.1", 2)
        self.assertTrue(d4.allowed)
        self.assertEqual(d4.remaining, 1)

    def test_rate_limiter_separates_client_ips_and_bounds_tracked_keys(self):
        now = [10.0]
        limiter = SlidingWindowRateLimiter(
            window_seconds=60.0,
            max_tracked_keys=5,
            clock=lambda: now[0],
        )

        # Distinct IPs have independent buckets
        self.assertTrue(limiter.check("discovery", "192.0.2.1", 1).allowed)
        self.assertFalse(limiter.check("discovery", "192.0.2.1", 1).allowed)
        self.assertTrue(limiter.check("discovery", "192.0.2.2", 1).allowed)

        # Flood with 50 distinct IPs -> memory stays strictly bounded <= max_tracked_keys
        for i in range(50):
            limiter.check("discovery", f"203.0.113.{i}", 5)
            self.assertLessEqual(limiter.tracked_key_count(), 5)

        # Advance past window and trigger prune
        now[0] = 80.0
        limiter.check("discovery", "198.51.100.99", 5)
        self.assertLessEqual(limiter.tracked_key_count(), 5)

    def test_http_rate_limit_enforcement_retry_after_and_health_exemption(self):
        app_instance = create_app()
        client = TestClient(app_instance)

        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "2",
                "TRUST_PROXY_HEADERS": "false",
            },
            clear=False,
        ):
            r1 = client.post("/api/v1/discovery/directions", json={"profile": {}})
            r2 = client.post("/api/v1/discovery/directions", json={"profile": {}})
            r3 = client.post("/api/v1/discovery/directions", json={"profile": {}})

            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.headers.get("x-ratelimit-limit"), "2")
            self.assertEqual(r1.headers.get("x-ratelimit-remaining"), "1")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.headers.get("x-ratelimit-remaining"), "0")

            self.assertEqual(r3.status_code, 429)
            self.assertGreaterEqual(int(r3.headers.get("retry-after", "0")), 1)
            body = r3.json()
            self.assertIn("detail", body)
            self.assertEqual(body["error"]["code"], "rate_limit_exceeded")
            self.assertEqual(body["error"]["requestId"], r3.headers.get("x-request-id"))

            # Health endpoint remains exempt even after another tier is exhausted
            for _ in range(5):
                health = client.get("/api/v1/health")
                self.assertEqual(health.status_code, 200)

    def _make_request(
        self,
        *,
        client_host: str | None = "10.0.0.5",
        headers: list[tuple[str, str]] | None = None,
    ) -> Request:
        raw_headers = [
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in (headers or [])
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/discovery/directions",
            "raw_path": b"/api/v1/discovery/directions",
            "query_string": b"",
            "headers": raw_headers,
            "client": (client_host, 50000) if client_host is not None else None,
            "server": ("127.0.0.1", 8000),
        }
        return Request(scope)

    def test_parse_trusted_proxy_networks_handles_ips_cidrs_and_malformed_entries(self):
        self.assertEqual(parse_trusted_proxy_networks(None), ())
        self.assertEqual(parse_trusted_proxy_networks("   "), ())

        parsed = parse_trusted_proxy_networks(
            "127.0.0.1, 10.0.0.0/8, 10.0.0.0/8, ::1, fd00::/8, not-a-cidr, 999.999.999.999"
        )
        self.assertEqual(
            [str(net) for net in parsed],
            ["127.0.0.1/32", "10.0.0.0/8", "::1/128", "fd00::/8"],
        )

    def test_resolve_client_ip_enforces_trusted_proxy_boundaries_and_peeling(self):
        trusted = parse_trusted_proxy_networks("10.0.0.0/8, ::1/128")

        # 1. Trust disabled -> ignores headers even from trusted peer
        req = self._make_request(
            client_host="10.0.0.5",
            headers=[("X-Forwarded-For", "198.51.100.10"), ("X-Real-IP", "198.51.100.11")],
        )
        self.assertEqual(
            resolve_client_ip(req, trust_proxy_headers=False, trusted_proxy_networks=trusted),
            "10.0.0.5",
        )

        # 2. Trust enabled but no trusted proxies configured -> fail closed to peer
        self.assertEqual(
            resolve_client_ip(req, trust_proxy_headers=True, trusted_proxy_networks=()),
            "10.0.0.5",
        )

        # 3. Untrusted direct peer -> ignores headers
        untrusted_req = self._make_request(
            client_host="203.0.113.50",
            headers=[("X-Forwarded-For", "198.51.100.10"), ("X-Real-IP", "198.51.100.11")],
        )
        self.assertEqual(
            resolve_client_ip(
                untrusted_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "203.0.113.50",
        )

        # 4. Spoofed leftmost IP behind a trusted proxy -> picks rightmost untrusted IP
        spoofed_left_req = self._make_request(
            client_host="10.0.0.5",
            headers=[("X-Forwarded-For", "198.51.100.1, 203.0.113.50")],
        )
        self.assertEqual(
            resolve_client_ip(
                spoofed_left_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "203.0.113.50",
        )

        # 5. Multi-hop trusted proxy chain -> peels trusted hops right-to-left only
        multi_hop_req = self._make_request(
            client_host="10.0.0.5",
            headers=[("X-Forwarded-For", "198.51.100.99, 203.0.113.50, 10.0.0.2")],
        )
        self.assertEqual(
            resolve_client_ip(
                multi_hop_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "203.0.113.50",
        )

        # 6. Multiple X-Forwarded-For headers -> combined in order, peeled right-to-left
        multi_header_req = self._make_request(
            client_host="10.0.0.5",
            headers=[
                ("X-Forwarded-For", "198.51.100.1"),
                ("X-Forwarded-For", "203.0.113.77, 10.0.0.9"),
            ],
        )
        self.assertEqual(
            resolve_client_ip(
                multi_header_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "203.0.113.77",
        )

        # 7. Malformed rightmost X-Forwarded-For -> fails closed to peer IP (does not fall through to X-Real-IP)
        malformed_xff_req = self._make_request(
            client_host="10.0.0.5",
            headers=[
                ("X-Forwarded-For", "198.51.100.1, not-an-ip"),
                ("X-Real-IP", "198.51.100.2"),
            ],
        )
        self.assertEqual(
            resolve_client_ip(
                malformed_xff_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "10.0.0.5",
        )

        # 8. Excessive trusted-proxy chain (>32 hops) -> fails closed to peer IP
        excessive_hops = ", ".join(["10.0.0.2"] * 40)
        excessive_req = self._make_request(
            client_host="10.0.0.5",
            headers=[("X-Forwarded-For", f"203.0.113.50, {excessive_hops}")],
        )
        self.assertEqual(
            resolve_client_ip(
                excessive_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "10.0.0.5",
        )

        # 9. Valid X-Real-IP fallback when X-Forwarded-For is absent, and IPv6 normalization
        real_ip_req = self._make_request(
            client_host="0:0:0:0:0:0:0:1",
            headers=[("X-Real-IP", "2001:0db8:0000:0000:0000:0000:0000:0001")],
        )
        self.assertEqual(
            resolve_client_ip(
                real_ip_req, trust_proxy_headers=True, trusted_proxy_networks=trusted
            ),
            "2001:db8::1",
        )

    def test_proxy_headers_ignored_when_disabled_or_unconfigured_or_untrusted_peer(self):
        # 1. Trust disabled: even a configured proxy peer ignores forwarded headers
        disabled_app = create_app()
        disabled_client = TestClient(disabled_app, client=("10.0.0.5", 50000))
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
                "TRUST_PROXY_HEADERS": "false",
                "TRUSTED_PROXY_IPS": "10.0.0.0/8",
            },
            clear=False,
        ):
            r1 = disabled_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.10"},
            )
            r2 = disabled_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.11"},
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 429)

        # 2. Trust enabled but TRUSTED_PROXY_IPS empty: fail closed (spoofing blocked)
        empty_proxies_app = create_app()
        empty_proxies_client = TestClient(empty_proxies_app, client=("10.0.0.5", 50000))
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
                "TRUST_PROXY_HEADERS": "true",
                "TRUSTED_PROXY_IPS": "",
            },
            clear=False,
        ):
            r1 = empty_proxies_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.10"},
            )
            r2 = empty_proxies_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.11"},
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 429)

        # 3. Direct untrusted peer cannot spoof X-Forwarded-For or X-Real-IP
        untrusted_peer_app = create_app()
        untrusted_peer_client = TestClient(
            untrusted_peer_app, client=("203.0.113.50", 50000)
        )
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
                "TRUST_PROXY_HEADERS": "true",
                "TRUSTED_PROXY_IPS": "10.0.0.0/8,127.0.0.1",
            },
            clear=False,
        ):
            r1 = untrusted_peer_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.10"},
            )
            r2 = untrusted_peer_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.11"},
            )
            r3 = untrusted_peer_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Real-IP": "198.51.100.12"},
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 429)
            self.assertEqual(r3.status_code, 429)

    def test_proxy_headers_honored_from_trusted_peer_with_spoof_and_malformed_protection(self):
        trusted_app = create_app()
        trusted_client = TestClient(trusted_app, client=("10.0.0.5", 50000))
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
                "TRUST_PROXY_HEADERS": "true",
                "TRUSTED_PROXY_IPS": "10.0.0.0/8",
            },
            clear=False,
        ):
            # Distinct real clients behind trusted proxy get independent buckets
            client_a = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.50"},
            )
            client_b = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.51, 10.0.0.2"},
            )
            # Same real client (203.0.113.50) rotating spoofed leftmost IP hits 429
            client_a_spoofed = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.99, 203.0.113.50"},
            )
            # Same real client behind two trusted proxies (203.0.113.51) hits 429
            client_b_repeat = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.77, 203.0.113.51, 10.0.0.9"},
            )
            # Valid X-Real-IP without X-Forwarded-For gets its own bucket
            real_ip_first = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Real-IP": "203.0.113.60"},
            )
            real_ip_second = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Real-IP": "203.0.113.60"},
            )
            # Malformed forwarded values fail closed to peer IP (10.0.0.5) and cannot create arbitrary buckets
            malformed_first = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "198.51.100.1, not-an-ip"},
            )
            malformed_second = trusted_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Real-IP": "arbitrary-spoofed-bucket"},
            )

            self.assertEqual(client_a.status_code, 200)
            self.assertEqual(client_b.status_code, 200)
            self.assertEqual(client_a_spoofed.status_code, 429)
            self.assertEqual(client_b_repeat.status_code, 429)
            self.assertEqual(real_ip_first.status_code, 200)
            self.assertEqual(real_ip_second.status_code, 429)
            self.assertEqual(malformed_first.status_code, 200)
            self.assertEqual(malformed_second.status_code, 429)

        # IPv6 trusted proxy peer also works cleanly
        ipv6_app = create_app()
        ipv6_client = TestClient(ipv6_app, client=("::1", 50000))
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
                "TRUST_PROXY_HEADERS": "true",
                "TRUSTED_PROXY_IPS": "::1/128",
            },
            clear=False,
        ):
            v1 = ipv6_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "2001:db8::10"},
            )
            v2 = ipv6_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"X-Forwarded-For": "2001:0db8::0010"},
            )
            self.assertEqual(v1.status_code, 200)
            self.assertEqual(v2.status_code, 429)


class RequestSizeLimitMiddlewareTests(unittest.TestCase):
    def test_rejects_oversized_request_via_content_length_with_consistent_413_and_cors(self):
        with patch.dict(
            os.environ,
            {
                "MAX_REQUEST_BODY_BYTES": "1024",
                "CORS_ALLOW_ORIGINS": "https://skinfo.github.io",
            },
            clear=False,
        ):
            app_instance = create_app()
            client = TestClient(app_instance)
            oversized_body = json.dumps({"profile": {"industries": "x" * 1500}})

            resp = client.post(
                "/api/v1/discovery/directions",
                content=oversized_body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": "https://skinfo.github.io",
                    "X-Request-ID": "req-size-413",
                },
            )

        self.assertEqual(resp.status_code, 413)
        self.assertEqual(resp.headers.get("x-request-id"), "req-size-413")
        self.assertEqual(
            resp.headers.get("access-control-allow-origin"),
            "https://skinfo.github.io",
        )
        payload = resp.json()
        self.assertIn("detail", payload)
        self.assertEqual(payload["error"]["code"], "payload_too_large")
        self.assertEqual(payload["error"]["requestId"], "req-size-413")

    def test_rejects_oversized_chunked_request_without_content_length(self):
        app_instance = create_app()

        async def run_chunked(chunks: list[bytes], *, extra_headers: list[tuple[bytes, bytes]] | None = None):
            sent_messages = []
            idx = [0]

            async def receive():
                if idx[0] < len(chunks):
                    chunk = chunks[idx[0]]
                    idx[0] += 1
                    more = idx[0] < len(chunks)
                    return {"type": "http.request", "body": chunk, "more_body": more}
                return {"type": "http.disconnect"}

            async def send(message):
                sent_messages.append(message)

            headers = [
                (b"content-type", b"application/json"),
                (b"transfer-encoding", b"chunked"),
                (b"x-request-id", b"chunk-test-1"),
            ]
            if extra_headers:
                headers.extend(extra_headers)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/v1/discovery/directions",
                "raw_path": b"/api/v1/discovery/directions",
                "query_string": b"",
                "headers": headers,
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 8000),
            }

            with patch.dict(os.environ, {"MAX_REQUEST_BODY_BYTES": "1024"}, clear=False):
                await app_instance(scope, receive, send)

            start = next(m for m in sent_messages if m["type"] == "http.response.start")
            body = b"".join(
                m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"
            )
            return start["status"], dict(start["headers"]), json.loads(body.decode("utf-8"))

        # Oversized multi-chunk stream (no Content-Length) -> 413
        oversized_chunks = [b'{"profile":{"industries":"', b"a" * 600, b"b" * 600, b'"}}']
        status, headers, payload = asyncio.run(run_chunked(oversized_chunks))
        self.assertEqual(status, 413)
        self.assertEqual(payload["error"]["code"], "payload_too_large")
        self.assertEqual(payload["error"]["requestId"], "chunk-test-1")
        self.assertEqual(headers.get(b"x-request-id"), b"chunk-test-1")

        # Valid multi-chunk stream -> preserved intact for FastAPI parsing (200 OK)
        valid_chunks = [b'{"profile":', b'{"interests":["Design"]}', b',"maxDirections":3}']
        ok_status, _, ok_payload = asyncio.run(run_chunked(valid_chunks))
        self.assertEqual(ok_status, 200)
        self.assertEqual(len(ok_payload["directions"]), 3)

        # Malformed Content-Length handled safely without crashing
        malformed_status, _, _ = asyncio.run(
            run_chunked(valid_chunks, extra_headers=[(b"content-length", b"not-a-number")])
        )
        self.assertEqual(malformed_status, 200)


class RequestIdErrorAndObservabilityTests(unittest.TestCase):
    def test_request_id_validation_and_generation(self):
        self.assertEqual(validate_or_generate_request_id("req-abc_123.9"), "req-abc_123.9")

        # Unsafe or overly long values are replaced with a clean generated hex ID
        for bad in ("", "   ", "x" * 65, "bad id with spaces", "bad\r\ninjected", "<script>"):
            generated = validate_or_generate_request_id(bad)
            self.assertNotEqual(generated, bad)
            self.assertEqual(len(generated), 32)

    def test_security_headers_and_request_id_consistency_on_success_and_validation_error(self):
        app_instance = create_app()
        client = TestClient(app_instance)

        ok_resp = client.get("/api/v1/health", headers={"X-Request-ID": "valid-id-01"})
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.headers.get("x-request-id"), "valid-id-01")
        self.assertEqual(ok_resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(ok_resp.headers.get("x-frame-options"), "DENY")
        self.assertEqual(ok_resp.headers.get("referrer-policy"), "no-referrer")
        self.assertIn("no-store", ok_resp.headers.get("cache-control", ""))

        # Unsafe incoming request ID is replaced consistently across header and error body
        err_resp = client.post(
            "/api/v1/discovery/directions",
            json={"profile": {"weeklyHours": 999}},
            headers={"X-Request-ID": "unsafe header\r\nvalue"},
        )
        self.assertEqual(err_resp.status_code, 422)
        header_id = err_resp.headers.get("x-request-id")
        self.assertTrue(header_id)
        self.assertNotIn("unsafe", header_id)
        err_body = err_resp.json()
        self.assertIsInstance(err_body["detail"], list)
        self.assertEqual(err_body["error"]["code"], "validation_error")
        self.assertEqual(err_body["error"]["requestId"], header_id)

    def test_unexpected_server_exception_never_leaks_traceback_or_secrets(self):
        app_instance = create_app()
        client = TestClient(app_instance, raise_server_exceptions=False)

        secret_error = RuntimeError("Upstream secret=sk-live-secret-9999 failed at line 42")
        with (
            patch("app.main.evaluate_evidence", side_effect=secret_error),
            self.assertLogs("skinfo.error", level="ERROR") as err_logs,
        ):
            resp = client.post(
                "/api/v1/research/evaluate",
                json={"query": "student ai skills", "sources": []},
                headers={"X-Request-ID": "req-500-safe"},
            )

        self.assertEqual(resp.status_code, 500)
        self.assertEqual(resp.headers.get("x-request-id"), "req-500-safe")
        body_text = resp.text
        self.assertNotIn("sk-live-secret-9999", body_text)
        self.assertNotIn("Traceback", body_text)
        self.assertNotIn("RuntimeError", body_text)

        payload = resp.json()
        self.assertEqual(payload["detail"], "An unexpected internal server error occurred.")
        self.assertEqual(payload["error"]["code"], "internal_server_error")
        self.assertEqual(payload["error"]["message"], "An unexpected internal server error occurred.")
        self.assertEqual(payload["error"]["requestId"], "req-500-safe")

        joined_error_logs = "\n".join(err_logs.output)
        self.assertIn("req-500-safe", joined_error_logs)
        self.assertIn("RuntimeError", joined_error_logs)
        self.assertNotIn("sk-live-secret-9999", joined_error_logs)

    def test_structured_access_logging_omits_sensitive_headers_query_and_body(self):
        app_instance = create_app()
        client = TestClient(app_instance)

        with (
            patch.dict(os.environ, {"LOG_FORMAT": "json"}, clear=False),
            self.assertLogs("skinfo.access", level="INFO") as access_logs,
        ):
            resp = client.post(
                "/api/v1/discovery/directions?api_key=sensitive-query-value",
                json={
                    "profile": {
                        "interests": ["Design"],
                        "limitations": "very-private-student-note",
                    }
                },
                headers={
                    "Authorization": "Bearer super-secret-bearer-token",
                    "X-Request-ID": "req-log-json-1",
                },
            )

        self.assertEqual(resp.status_code, 200)
        joined_logs = "\n".join(access_logs.output)
        self.assertNotIn("super-secret-bearer-token", joined_logs)
        self.assertNotIn("sensitive-query-value", joined_logs)
        self.assertNotIn("very-private-student-note", joined_logs)

        # Verify structured JSON record contains required observability fields
        log_record_json = access_logs.records[-1].getMessage()
        parsed = json.loads(log_record_json)
        self.assertEqual(parsed["requestId"], "req-log-json-1")
        self.assertEqual(parsed["method"], "POST")
        self.assertEqual(parsed["path"], "/api/v1/discovery/directions")
        self.assertEqual(parsed["statusCode"], 200)
        self.assertIsInstance(parsed["durationMs"], (int, float))


if __name__ == "__main__":
    unittest.main()
