import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import ssl
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import certifi
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from mitmproxy import http
from mitmproxy.certs import CertStore

SOURCE = Path(__file__).resolve().parents[1] / "addon.py"


def load_template():
    spec = importlib.util.spec_from_file_location("region_addon", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HostPolicyTests(unittest.TestCase):
    TARGETS = ("www.googleapis.com", "daily-cloudcode-pa.googleapis.com", "A.B.GoogleAPIs.COM",
               "x.googleapis.com.", "a1-b2.googleapis.com", "0.googleapis.com")
    NON_TARGETS = ("googleapis.com", "googleapis.com.", ".googleapis.com", "x.googleapis.com..",
                   "googleapis.com.example.com", "x.googleapis.com.example.com", "evilgoogleapis.com",
                   "x.evil-googleapis.com", "x.googleapis.co", "-x.googleapis.com", "x-.googleapis.com",
                   "a..googleapis.com", "x_y.googleapis.com", "142.250.1.1", "[2001:db8::1]", "::1",
                   "www.google.com", "K.googleapis.com", "İ.googleapis.com", "x.googleapis.com\n",
                   "x.googleapis.com ", "", None, b"www.googleapis.com", "a" * 64 + ".googleapis.com")
    # Longer than a DNS name may be: only the TLS guard's host check enforces this.
    OVERLONG = ("a" * 60 + ".") * 4 + "googleapis.com"

    def setUp(self):
        self.addon = load_template()

    def test_allow_hosts_pattern_matches_only_google_api_subdomains_with_port(self):
        # mitmproxy evaluates allow_hosts with re.search(..., re.IGNORECASE) on "host:port".
        def allowed(value):
            return re.search(self.addon.GOOGLEAPIS_HOST_RE, value, re.IGNORECASE) is not None

        for host in self.TARGETS:
            with self.subTest(host=host):
                self.assertTrue(allowed(host + ":443"))
                self.assertTrue(allowed(host + ":8443"))
                self.assertFalse(allowed(host), "a host without a port must not match")
        for host in self.NON_TARGETS:
            if isinstance(host, str):
                with self.subTest(host=host):
                    self.assertFalse(allowed(host + ":443"))
        for value in ("www.googleapis.com:", "www.googleapis.com:443x", "x.www.googleapis.com:443:443",
                      "www.googleapis.com:443\n"):
            with self.subTest(value=value):
                self.assertFalse(allowed(value))

    def test_target_host_normalization(self):
        for host in self.TARGETS:
            with self.subTest(host=host):
                self.assertTrue(self.addon._is_target_host(host))
        for host in self.NON_TARGETS + (self.OVERLONG,):
            with self.subTest(host=host):
                self.assertFalse(self.addon._is_target_host(host))
        self.assertTrue(self.addon._is_target_host(self.OVERLONG[61:]))
        self.assertEqual(self.addon._normalize_host("WWW.GoogleAPIs.com."), "www.googleapis.com")
        self.assertEqual(self.addon._normalize_host("x.googleapis.com.."), "x.googleapis.com.")
        self.assertEqual(self.addon._normalize_host("İ.GOOGLEAPIS.COM"), "İ.googleapis.com")
        self.assertEqual(self.addon._normalize_host(None), "")

    def tls_verdict(self, connect_host, sni):
        """Run the bootstrap TLS guard; True when the connection is left untouched."""
        address = (connect_host, 443) if connect_host is not None else None
        data = SimpleNamespace(
            ignore_connection=False,
            context=SimpleNamespace(server=SimpleNamespace(address=address)),
            client_hello=SimpleNamespace(sni=sni),
        )
        self.addon._TlsPolicy().tls_clienthello(data)
        return data.ignore_connection

    def test_tls_guard_intercepts_only_one_matching_google_api_host(self):
        for connect_host, sni in (("www.googleapis.com", "www.googleapis.com"),
                                  ("WWW.GoogleAPIs.com.", "www.googleapis.com"),
                                  ("www.googleapis.com", "www.googleapis.com.")):
            with self.subTest(connect=connect_host, sni=sni):
                self.assertFalse(self.tls_verdict(connect_host, sni))
        # Each name may lose at most one trailing dot in total: normalizing twice
        # used to accept "a.googleapis.com..".
        for connect_host, sni in (("a.googleapis.com..", "a.googleapis.com.."),
                                  ("a.googleapis.com..", "a.googleapis.com"),
                                  ("a.googleapis.com", "a.googleapis.com.."),
                                  ("a.googleapis.com", "b.googleapis.com"),
                                  ("a.googleapis.com", None), (None, "a.googleapis.com"),
                                  ("googleapis.com", "googleapis.com"),
                                  ("142.250.1.1", "a.googleapis.com"),
                                  ("example.com", "example.com")):
            with self.subTest(connect=connect_host, sni=sni):
                self.assertTrue(self.tls_verdict(connect_host, sni))


class AddonTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="agy-addon-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.addon = load_template()
        self.addon.LOG = str(self.root / "mitm.log")
        self.addon.VERBOSE_FLAG = str(self.root / "verbose.flag")

    def flow(self, body, host="daily-cloudcode-pa.googleapis.com", host_header=None, scheme="https",
             path="/v1internal:loadCodeAssist", headers=None, stream=False):
        content = json.dumps(body).encode() if isinstance(body, dict) else body
        request = http.Request.make("POST", f"{scheme}://{host}{path}")
        if host_header is not None:
            request.headers["Host"] = host_header
        response_headers = {"content-type": "application/json"} if headers is None else dict(headers)
        response = http.Response.make(200, content, response_headers)
        # Response.make recalculates content-length from content; restore explicit header values.
        for key, value in response_headers.items():
            if key.lower() == "content-length":
                response.headers[key] = value
        response.stream = stream
        return SimpleNamespace(request=request, response=response)

    def test_misleading_host_header_is_not_rewritten(self):
        body = {"ineligibleTiers": [{"tierId": "free-tier"}]}
        for host, header in (("example.com", "daily-cloudcode-pa.googleapis.com"),
                             ("daily-cloudcode-pa.googleapis.com", "example.com"),
                             ("daily-cloudcode-pa.googleapis.com", "other.googleapis.com")):
            with self.subTest(host=host, header=header):
                flow = self.flow(body, host, header, scheme="http")
                original = flow.response.content
                self.addon.response(flow)
                self.assertEqual(flow.response.content, original)
        for header in ("DAILY-CLOUDCODE-PA.googleapis.com", "daily-cloudcode-pa.googleapis.com.:80"):
            with self.subTest(equivalent_header=header):
                flow = self.flow(body, host_header=header, scheme="http")
                self.addon.response(flow)
                self.assertEqual(json.loads(flow.response.get_text()), {"ineligibleTiers": []})

    def test_verbose_request_logging_is_scoped_to_google_api_hosts(self):
        Path(self.addon.VERBOSE_FLAG).touch()
        for host, header in (("example.com", None), ("googleapis.com", None),
                             ("example.com", "x.googleapis.com")):
            self.addon.request(self.flow({}, host, header, scheme="http"))
        self.assertFalse(Path(self.addon.LOG).exists())
        self.addon.request(self.flow({}))
        self.assertIn("REQ POST https://daily-cloudcode-pa.googleapis.com/", Path(self.addon.LOG).read_text())

    def test_location_response_preserves_tier_project_and_quota(self):
        body = {
            "currentTier": {"id": "standard-tier"},
            "allowedTiers": [{"id": "standard-tier", "isDefault": True}],
            "ineligibleTiers": [{
                "reasonCode": "UNSUPPORTED_LOCATION",
                "reasonMessage": "Not currently available in your location.",
                "tierId": "free-tier",
            }],
            "cloudaicompanionProject": "synthetic-project",
            "paidTier": {"id": "synthetic-paid-tier"},
        }
        flow = self.flow(body)
        self.addon.response(flow)
        expected = dict(body, ineligibleTiers=[])
        self.assertEqual(json.loads(flow.response.get_text()), expected)
        self.assertIn("CLEANED", Path(self.addon.LOG).read_text())

    def test_other_hosts_are_not_rewritten(self):
        for host in ("example.com", "googleapis.com.example.com"):
            with self.subTest(host=host):
                flow = self.flow({"ineligibleTiers": [{"tierId": "free-tier"}]}, host)
                original = flow.response.content
                self.addon.response(flow)
                self.assertEqual(flow.response.content, original)

    def test_non_json_bodies_are_not_rewritten(self):
        for body in (b"ineligibleTiers: not-json", b"\xff\xfeineligibleTiers"):
            with self.subTest(body=body):
                flow = self.flow(body)
                self.addon.response(flow)
                self.assertEqual(flow.response.content, body)

    def test_nested_snake_case_field_is_cleaned(self):
        flow = self.flow({"result": {"ineligible_tiers": [{"tier_id": "free-tier"}], "keep": 1}})
        self.addon.response(flow)
        self.assertEqual(json.loads(flow.response.get_text()), {
            "result": {"ineligible_tiers": [], "keep": 1},
        })

    def test_verbose_flag_is_dynamic_and_hides_message_values(self):
        body = {
            "reasonCode": "UNSUPPORTED_LOCATION",
            "tierId": "free-tier",
            "reasonMessage": "synthetic-user@example.com is ineligible",
            "validationErrorMessage": "synthetic-private-diagnostic",
            "token": "synthetic-token",
        }
        flow = self.flow(body)
        self.addon.response(flow)
        log = Path(self.addon.LOG)
        self.assertFalse(log.exists())
        flag = Path(self.addon.VERBOSE_FLAG)
        flag.touch()
        self.addon.response(flow)
        text = log.read_text()
        self.assertIn("SHAPE", text)
        self.assertIn("UNSUPPORTED_LOCATION", text)
        self.assertIn("free-tier", text)
        self.assertNotIn("synthetic-user@example.com", text)
        self.assertNotIn("synthetic-private-diagnostic", text)
        self.assertNotIn("synthetic-token", text)
        flag.unlink()
        self.addon.response(flow)
        self.assertEqual(log.read_text(), text)

    def test_responseheaders_streams_non_json_sse_grpc_connect_paths_and_large_bodies(self):
        cases = (
            ("sse", "/v1internal:loadCodeAssist", {"content-type": "text/event-stream"}, {}),
            ("sse charset uppercase", "/v1internal:loadCodeAssist",
             {"content-type": "Text/Event-Stream; charset=utf-8"}, {}),
            ("grpc", "/v1internal:loadCodeAssist", {"content-type": "application/grpc"}, {}),
            ("grpc+proto", "/v1internal:loadCodeAssist", {"content-type": "application/grpc+proto"}, {}),
            ("grpc-web+proto", "/v1internal:loadCodeAssist", {"content-type": "application/grpc-web+proto"}, {}),
            ("connect+proto", "/v1internal:loadCodeAssist", {"content-type": "application/connect+proto"}, {}),
            ("connect+json", "/v1internal:loadCodeAssist", {"content-type": "application/connect+json"}, {}),
            ("ndjson", "/v1internal:loadCodeAssist", {"content-type": "application/x-ndjson"}, {}),
            ("jsonl", "/v1internal:loadCodeAssist", {"content-type": "application/jsonl"}, {}),
            ("stream+json", "/v1internal:loadCodeAssist", {"content-type": "application/stream+json"}, {}),
            ("octet-stream", "/v1internal:loadCodeAssist", {"content-type": "application/octet-stream"}, {}),
            ("text/plain", "/v1internal:loadCodeAssist", {"content-type": "text/plain"}, {}),
            ("image/png", "/v1internal:loadCodeAssist", {"content-type": "image/png"}, {}),
            ("alt=sse with json", "/v1internal:loadCodeAssist?alt=sse", {"content-type": "application/json"}, {}),
            ("ALT=SSE with json", "/v1internal:loadCodeAssist?foo=1&ALT=SSE", {"content-type": "application/json"}, {}),
            ("alt=media with json", "/v1internal:loadCodeAssist?alt=media", {"content-type": "application/json"}, {}),
            ("streamGenerateContent path", "/v1internal:streamGenerateContent",
             {"content-type": "application/json"}, {}),
            ("encoded colon stream path", "/v1internal%3AstreamGenerateContent",
             {"content-type": "application/json"}, {}),
            ("streamGenerateChat path", "/v1internal:streamGenerateChat",
             {"content-type": "application/json"}, {}),
            ("streamProxyCommand path", "/v1internal:streamProxyCommand",
             {"content-type": "application/json"}, {}),
            ("bare :stream path", "/v1internal:stream", {"content-type": "application/json"}, {}),
            ("oversized content-length", "/v1internal:loadCodeAssist",
             {"content-type": "application/json",
              "content-length": str(self.addon.MAX_JSON_BUFFER_BYTES + 1)}, {}),
            ("other host", "/v1internal:loadCodeAssist", {"content-type": "application/json"},
             {"host": "example.com"}),
            ("mismatched Host header", "/v1internal:loadCodeAssist", {"content-type": "application/json"},
             {"host": "daily-cloudcode-pa.googleapis.com", "host_header": "example.com", "scheme": "http"}),
        )
        for label, path, headers, extra in cases:
            with self.subTest(label=label):
                flow = self.flow(b"{}", path=path, headers=headers, **extra)
                self.addon.responseheaders(flow)
                self.assertIs(flow.response.stream, True)

    def test_responseheaders_buffers_target_json_and_preserves_existing_stream_hook(self):
        buffered = (
            ("application/json", "/v1internal:loadCodeAssist", {"content-type": "application/json"}),
            ("uppercase json with charset", "/v1internal:loadCodeAssist",
             {"content-type": "Application/JSON; charset=utf-8"}),
            ("text/json", "/v1internal:loadCodeAssist", {"content-type": "text/json"}),
            ("problem+json", "/v1internal:loadCodeAssist", {"content-type": "application/problem+json"}),
            ("absent content-type", "/v1internal:loadCodeAssist", {}),
            ("upstream-1 prefix in path", "/v1/projects/upstream-1/v1internal:loadCodeAssist",
             {"content-type": "application/json"}),
            ("streamlineConfig path", "/v1internal:streamlineConfig", {"content-type": "application/json"}),
            ("exact max content-length", "/v1internal:loadCodeAssist",
             {"content-type": "application/json",
              "content-length": str(self.addon.MAX_JSON_BUFFER_BYTES)}),
            ("malformed content-length", "/v1internal:loadCodeAssist",
             {"content-type": "application/json", "content-length": "not-an-int"}),
        )
        for label, path, headers in buffered:
            with self.subTest(label=label):
                flow = self.flow(b"{}", path=path, headers=headers)
                self.addon.responseheaders(flow)
                self.assertIs(flow.response.stream, False)

        def callback(chunk):
            return chunk

        flow = self.flow(b"{}", headers={"content-type": "text/event-stream"}, stream=callback)
        self.addon.responseheaders(flow)
        self.assertIs(flow.response.stream, callback)

        no_response = SimpleNamespace(request=self.flow(b"{}").request, response=None)
        self.addon.responseheaders(no_response)
        self.addon.response(no_response)

    def test_response_skips_streamed_and_bodyless_responses_safely(self):
        log = Path(self.addon.LOG)
        flag = Path(self.addon.VERBOSE_FLAG)
        payload = {"ineligibleTiers": [{"tierId": "free-tier"}]}
        path = "/v1internal:streamGenerateContent?alt=sse&key=synthetic-secret"
        headers = {"content-type": "text/event-stream; charset=utf-8"}

        for verbose in (False, True):
            if verbose:
                flag.touch()
            elif flag.exists():
                flag.unlink()
            if log.exists():
                log.unlink()
            with self.subTest(verbose=verbose):
                streamed = self.flow(payload, path=path, headers=headers, stream=True)
                original = streamed.response.raw_content
                with mock.patch.object(streamed.response, "get_text",
                                       side_effect=AssertionError("must not decode streamed response")):
                    self.addon.response(streamed)
                self.assertEqual(streamed.response.raw_content, original)

                bodyless = self.flow(b"", path=path, headers={"content-type": "application/json"}, stream=False)
                bodyless.response.raw_content = None
                self.addon.response(bodyless)
                self.assertIsNone(bodyless.response.raw_content)

                if verbose:
                    text = log.read_text()
                    self.assertIn("<streamed, text/event-stream; charset=utf-8>", text)
                    self.assertIn("<no body, application/json>", text)
                    self.assertNotIn("synthetic-secret", text)
                    self.assertNotIn("?alt=sse", text)
                else:
                    self.assertFalse(log.exists())


def non_ca_leaf_pem():
    """A valid self-signed certificate that explicitly says BasicConstraints CA=false."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "leaf.test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("leaf.test")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def der_certificates(text):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=text)
    return set(context.get_ca_certs(binary_form=True))


class CaBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = tempfile.TemporaryDirectory(prefix="agy-bundle-fixtures-")
        root = Path(cls.fixtures.name)
        CertStore.create_store(root / "proxy", "mitmproxy", 2048)
        CertStore.create_store(root / "unrelated", "unrelated", 2048)
        cls.proxy_ca = (root / "proxy" / "mitmproxy-ca-cert.pem").read_text(encoding="utf-8")
        cls.proxy_key = (root / "proxy" / "mitmproxy-ca.pem").read_text(encoding="utf-8")
        cls.unrelated_ca = root / "unrelated" / "unrelated-ca-cert.pem"
        cls.roots = Path(certifi.where()).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.fixtures.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="agy-bundle-test-")
        self.addCleanup(self.directory.cleanup)
        self.confdir = Path(self.directory.name) / "ca"
        self.confdir.mkdir()
        self.proxy_ca_path = self.confdir / "mitmproxy-ca-cert.pem"
        self.proxy_ca_path.write_text(self.proxy_ca, encoding="utf-8")
        # Reading the private key would fail: it is a directory here.
        (self.confdir / "mitmproxy-ca.pem").mkdir()
        self.bundle = self.confdir / "ca-bundle.pem"
        self.addon = load_template()
        self.addon.LOG = str(Path(self.directory.name) / "mitm.log")

    def write_roots(self, text, name="roots.pem"):
        path = Path(self.directory.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def assert_no_temporaries(self):
        self.assertEqual([path.name for path in self.confdir.iterdir() if path.name.startswith(".ca-bundle.")], [])

    def test_bundle_holds_certifi_roots_and_proxy_ca_without_touching_the_proxy_ca(self):
        before = self.proxy_ca_path.stat()
        self.assertEqual(self.addon.write_ca_bundle(self.confdir), self.bundle)
        text = self.bundle.read_text(encoding="utf-8")
        self.assertEqual(text, self.roots.rstrip("\r\n") + "\n" + self.proxy_ca.strip("\r\n") + "\n")
        self.assertNotIn("PRIVATE KEY", text)
        certificates = der_certificates(text)
        self.assertLessEqual(der_certificates(self.roots), certificates)
        self.assertIn(ssl.PEM_cert_to_DER_cert(self.proxy_ca), certificates)
        self.assertEqual(self.proxy_ca_path.read_text(encoding="utf-8"), self.proxy_ca)
        self.assertEqual((before.st_ino, before.st_mtime_ns),
                         (self.proxy_ca_path.stat().st_ino, self.proxy_ca_path.stat().st_mtime_ns))
        self.assert_no_temporaries()

    def test_environment_trust_overrides_are_ignored(self):
        polluted = self.write_roots(self.unrelated_ca.read_text(encoding="utf-8"), "polluted.pem")
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(polluted),
                                          "SSL_CERT_DIR": str(polluted.parent)}):
            self.addon.write_ca_bundle(self.confdir)
        text = self.bundle.read_text(encoding="utf-8")
        self.assertEqual(text, self.roots.rstrip("\r\n") + "\n" + self.proxy_ca.strip("\r\n") + "\n")
        self.assertNotIn(ssl.PEM_cert_to_DER_cert(self.unrelated_ca.read_text(encoding="utf-8")),
                         der_certificates(text))

    def test_repeated_writes_keep_the_same_file(self):
        self.addon.write_ca_bundle(self.confdir)
        first = self.bundle.stat()
        self.addon.write_ca_bundle(self.confdir)
        second = self.bundle.stat()
        self.assertEqual((first.st_ino, first.st_mtime_ns), (second.st_ino, second.st_mtime_ns))
        self.assert_no_temporaries()

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_bundle_is_world_readable_and_a_wrong_mode_is_repaired(self):
        self.addon.write_ca_bundle(self.confdir)
        self.assertEqual(self.bundle.stat().st_mode & 0o777, 0o644)
        self.bundle.chmod(0o600)
        self.addon.write_ca_bundle(self.confdir)
        self.assertEqual(self.bundle.stat().st_mode & 0o777, 0o644)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_special_mode_bits_are_repaired(self):
        self.addon.write_ca_bundle(self.confdir)
        data = self.bundle.read_bytes()
        for mode in (0o4644, 0o1644):
            with self.subTest(mode=oct(mode)):
                self.bundle.chmod(mode)
                self.assertEqual(stat.S_IMODE(self.bundle.stat().st_mode), mode)
                self.assertFalse(self.addon._bundle_is_current(self.bundle, data))
                self.addon.write_ca_bundle(self.confdir)
                self.assertEqual(stat.S_IMODE(self.bundle.stat().st_mode), 0o644)
                self.assertTrue(self.addon._bundle_is_current(self.bundle, data))

    def test_a_non_file_bundle_is_not_current(self):
        data = self.addon._bundle_text(certifi.where(), self.proxy_ca_path)
        self.bundle.mkdir()
        self.assertFalse(self.addon._bundle_is_current(self.bundle, data))

    def test_leaf_only_public_roots_are_rejected_and_keep_the_previous_bundle(self):
        leaf_pem = non_ca_leaf_pem()
        constraints = x509.load_pem_x509_certificate(leaf_pem.encode("ascii")).extensions \
            .get_extension_for_class(x509.BasicConstraints)
        self.assertFalse(constraints.value.ca, "the fixture must be a non-CA leaf")
        # mitmproxy's own leaves are v3 certificates without BasicConstraints at all.
        unconstrained_leaf = CertStore.from_store(Path(self.fixtures.name) / "unrelated", "unrelated", 2048) \
            .get_cert("leaf.test", [x509.DNSName("leaf.test")]).cert.to_pem().decode("ascii")
        self.addon.write_ca_bundle(self.confdir)
        previous = (self.bundle.read_bytes(), self.bundle.stat().st_ino)
        for label, roots_text in (("leaf only", leaf_pem), ("leaf and proxy CA", leaf_pem + self.proxy_ca),
                                  ("leaf without BasicConstraints", unconstrained_leaf)):
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, "no certificate authority"):
                    self.addon.write_ca_bundle(self.confdir, roots_path=self.write_roots(roots_text))
                self.assertEqual((self.bundle.read_bytes(), self.bundle.stat().st_ino), previous)
                self.assert_no_temporaries()

    def test_proxy_ca_mixed_with_a_leaf_is_rejected_and_keeps_the_previous_bundle(self):
        self.addon.write_ca_bundle(self.confdir)
        previous = (self.bundle.read_bytes(), self.bundle.stat().st_ino)
        leaf_pem = non_ca_leaf_pem()
        for label, proxy_text in (("CA then leaf", self.proxy_ca + leaf_pem),
                                  ("leaf then CA", leaf_pem + self.proxy_ca)):
            with self.subTest(label):
                self.proxy_ca_path.write_text(proxy_text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "only certificate authorities"):
                    self.addon.write_ca_bundle(self.confdir)
                self.assertEqual((self.bundle.read_bytes(), self.bundle.stat().st_ino), previous)
                self.assert_no_temporaries()

    def test_changed_roots_replace_the_bundle(self):
        self.addon.write_ca_bundle(self.confdir)
        roots = self.write_roots(self.unrelated_ca.read_text(encoding="utf-8"))
        self.addon.write_ca_bundle(self.confdir, roots_path=roots)
        self.assertEqual(der_certificates(self.bundle.read_text(encoding="utf-8")),
                         der_certificates(roots.read_text(encoding="utf-8") + self.proxy_ca))
        self.assert_no_temporaries()

    def test_invalid_inputs_are_rejected_and_keep_the_previous_bundle(self):
        self.addon.write_ca_bundle(self.confdir)
        previous = self.bundle.read_bytes()
        cases = {
            "roots with a private key": (self.roots + self.proxy_key, None),
            "roots with only the proxy CA": (self.proxy_ca, None),
            "roots without certificates": ("not a certificate\n", None),
            "corrupt root certificate": (self.roots.replace("MII", "MIX", 1), None),
            "proxy CA with its private key": (None, self.proxy_key),
            "empty proxy CA": (None, ""),
        }
        for label, (roots_text, proxy_text) in cases.items():
            with self.subTest(label):
                roots = self.write_roots(roots_text) if roots_text is not None else None
                if proxy_text is not None:
                    self.proxy_ca_path.write_text(proxy_text, encoding="utf-8")
                try:
                    with self.assertRaises(ValueError):
                        self.addon.write_ca_bundle(self.confdir, roots_path=roots)
                finally:
                    self.proxy_ca_path.write_text(self.proxy_ca, encoding="utf-8")
                self.assertEqual(self.bundle.read_bytes(), previous)
                self.assert_no_temporaries()
        self.proxy_ca_path.unlink()
        with self.assertRaises(ValueError):
            self.addon.write_ca_bundle(self.confdir)
        self.assertEqual(self.bundle.read_bytes(), previous)

    def test_failed_publication_keeps_the_previous_bundle_and_removes_temporaries(self):
        self.addon.write_ca_bundle(self.confdir)
        previous = self.bundle.read_bytes()
        roots = self.write_roots(self.unrelated_ca.read_text(encoding="utf-8"))
        for failure in (OSError("synthetic replace failure"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                with mock.patch.object(self.addon.os, "replace", side_effect=failure):
                    with self.assertRaises(type(failure)):
                        self.addon.write_ca_bundle(self.confdir, roots_path=roots)
                self.assertEqual(self.bundle.read_bytes(), previous)
                self.assert_no_temporaries()
        with mock.patch.object(self.addon.os, "fsync", side_effect=OSError("synthetic fsync failure")):
            with self.assertRaises(OSError):
                self.addon.write_ca_bundle(self.confdir, roots_path=roots)
        self.assertEqual(self.bundle.read_bytes(), previous)
        self.assert_no_temporaries()

    def test_reader_contention_is_retried_briefly(self):
        real_replace = os.replace
        attempts = []

        def busy_twice(source, destination):
            attempts.append(source)
            if len(attempts) < 3:
                raise PermissionError("synthetic sharing violation")
            return real_replace(source, destination)

        with mock.patch.object(self.addon, "_REPLACE_RETRY_SECONDS", 0), \
                mock.patch.object(self.addon.os, "replace", side_effect=busy_twice):
            self.addon.write_ca_bundle(self.confdir)
        self.assertEqual(len(attempts), 3)
        self.assertTrue(self.bundle.is_file())
        self.bundle.unlink()
        with mock.patch.object(self.addon, "_REPLACE_RETRY_SECONDS", 0), \
                mock.patch.object(self.addon.os, "replace", side_effect=PermissionError("busy")) as replace:
            with self.assertRaises(PermissionError):
                self.addon.write_ca_bundle(self.confdir)
        self.assertEqual(replace.call_count, self.addon._REPLACE_ATTEMPTS)
        self.assertFalse(self.bundle.exists())
        self.assert_no_temporaries()

    def test_startup_publisher_logs_failures_without_stopping_the_proxy(self):
        publisher = self.addon._CaBundlePublisher(str(self.confdir))
        publisher.running()
        self.assertTrue(self.bundle.is_file())
        previous = self.bundle.read_bytes()
        self.proxy_ca_path.write_text(self.proxy_key, encoding="utf-8")
        publisher.running()
        self.assertEqual(self.bundle.read_bytes(), previous)
        self.assertIn("CA-BUNDLE not updated", Path(self.addon.LOG).read_text())
        self.assertNotIn("PRIVATE KEY-----", Path(self.addon.LOG).read_text())


if __name__ == "__main__":
    unittest.main()
