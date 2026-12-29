import asyncio
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.events import (
    ConnectionTerminated,
    DataReceived,
    RequestReceived,
    ResponseReceived,
    StreamEnded,
)
from mitmproxy import http
from mitmproxy.addons import script
from mitmproxy.certs import CertStore
from mitmproxy.proxy.layers.tls import parse_client_hello

PASSTHROUGH_HOST = "passthrough.test"
TARGET_HOST = "synthetic.googleapis.com"
OTHER_TARGET_HOST = "other.googleapis.com"
UNRELATED_HOST = "unrelated.test"
# Both spellings Google has used must be emptied over real TLS.
ORIGIN_PAYLOAD = {
    "ineligibleTiers": [{"reasonCode": "UNSUPPORTED_LOCATION", "tierId": "free-tier"}],
    "nested": {"ineligible_tiers": [{"reason_code": "UNSUPPORTED_LOCATION", "tier_id": "free-tier"}]},
    "allowedTiers": [{"id": "synthetic-tier"}],
}
CLEANED_PAYLOAD = dict(ORIGIN_PAYLOAD, ineligibleTiers=[], nested={"ineligible_tiers": []})
IO_TIMEOUT = 5


def load_addon(root):
    source = root / "addon.py"
    template = (Path(__file__).resolve().parents[1] / "addon.py").read_text(encoding="utf-8")
    template = template.replace("@@LOG@@", str(root / "mitm.log").replace("\\", "\\\\"))
    template = template.replace("@@VERBOSE_FLAG@@", str(root / "verbose.flag").replace("\\", "\\\\"))
    source.write_text(template, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("proxy_under_test", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return source, module


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Match asyncio.run's production mode: unittest's debug stack formatting
        # itself calls linecache/os.stat on executing Python source files.
        asyncio.get_running_loop().set_debug(False)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="agy-proxy-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source, self.addon = load_addon(self.root)

    async def test_real_proxy_filters_without_script_reloader(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        master = self.addon.create_proxy(port, str(self.root / "ca"))
        ready = asyncio.Event()

        class Ready:
            def running(self):
                ready.set()

        class SyntheticUpstream:
            def request(self, flow):
                flow.response = http.Response.make(200, json.dumps({
                    "ineligibleTiers": [{"reasonCode": "UNSUPPORTED_LOCATION"}],
                    "allowedTiers": [{"id": "synthetic-tier"}],
                }), {"content-type": "application/json"})

        master.addons.add(Ready(), SyntheticUpstream())
        self.assertEqual(master.options.listen_host, "127.0.0.1")
        self.assertEqual(master.options.scripts, [])
        self.assertIsNone(master.addons.get("scriptloader"))
        real_stat = os.stat
        addon_stats = []

        def track_stat(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)) and os.fsdecode(path) == str(self.source):
                addon_stats.append(path)
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(script.os, "stat", side_effect=track_stat):
            task = asyncio.create_task(self.addon.serve_proxy(master))
            try:
                readiness = asyncio.create_task(ready.wait())
                done, _ = await asyncio.wait({task, readiness}, timeout=10,
                                             return_when=asyncio.FIRST_COMPLETED)
                if task in done:
                    await task
                    self.fail("Proxy exited before readiness")
                self.assertIn(readiness, done, "Proxy did not become ready")
                reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
                try:
                    writer.write(b"GET http://synthetic.googleapis.com/test HTTP/1.1\r\n"
                                 b"Host: synthetic.googleapis.com\r\nConnection: close\r\n\r\n")
                    await asyncio.wait_for(writer.drain(), 5)
                    response = await asyncio.wait_for(reader.read(65536), 5)
                    self.assertIn(b"200 OK", response.split(b"\r\n", 1)[0])
                    body = json.loads(response.split(b"\r\n\r\n", 1)[1])
                    self.assertEqual(body["ineligibleTiers"], [])
                    self.assertEqual(body["allowedTiers"], [{"id": "synthetic-tier"}])
                finally:
                    writer.close()
                    await writer.wait_closed()
                # Elapsed time is the assertion: allow a legacy reload tick to
                # happen, then prove this process did not stat its addon file.
                await asyncio.sleep(script.ReloadInterval + 0.1)
                self.assertEqual(addon_stats, [])
                self.assertTrue((self.root / "ca" / "mitmproxy-ca-cert.pem").exists())
            finally:
                if not readiness.done():
                    readiness.cancel()
                    await asyncio.gather(readiness, return_exceptions=True)
                master.shutdown()
                await asyncio.wait_for(task, 5)

    async def test_stat_probe_detects_legacy_reloader(self):
        # Negative control for the no-poll assertion: the old Script watcher
        # must be observable through the exact same stat instrumentation.
        source = self.root / "control.py"
        source.write_text("name = 'synthetic-control'\n")
        calls = []
        real_stat = os.stat

        def track_stat(path, *args, **kwargs):
            if path == str(source):
                calls.append(path)
            return real_stat(path, *args, **kwargs)

        master = self.addon.create_proxy(0, str(self.root / "control-ca"))
        watcher = None
        with mock.patch.object(script.os, "stat", side_effect=track_stat):
            try:
                watcher = script.Script(str(source), reload=True)
                await asyncio.sleep(script.ReloadInterval + 0.1)
                self.assertGreaterEqual(len(calls), 2)
            finally:
                if watcher is not None:
                    watcher.done()
                    await asyncio.gather(watcher.reloadtask, return_exceptions=True)
                await master.done()

    async def test_hook_only_custom_addon_loads_once(self):
        custom = self.root / "custom-addon.py"
        counter = self.root / "loads.txt"
        custom.write_text(
            "from pathlib import Path\n"
            f"counter = Path({str(counter)!r})\n"
            "counter.write_text(counter.read_text() + 'load\\n' if counter.exists() else 'load\\n')\n"
            "def response(flow):\n"
            "    flow.response.headers['x-synthetic-addon'] = 'loaded'\n",
            encoding="utf-8",
        )
        master = self.addon.create_proxy(0, str(self.root / "custom-ca"), str(custom))
        try:
            self.assertIsNone(master.addons.get("scriptloader"))
            custom_addon = master.addons.get("agy-custom-addon")
            self.assertIsNotNone(custom_addon)
            flow = type("Flow", (), {"response": http.Response.make(200)})()
            custom_addon.response(flow)
            self.assertEqual(flow.response.headers["x-synthetic-addon"], "loaded")
            custom.write_text("raise RuntimeError('must not reload')\n", encoding="utf-8")
            await asyncio.sleep(script.ReloadInterval + 0.1)
            custom_addon.response(flow)
            self.assertEqual(counter.read_text(), "load\n")
        finally:
            await master.done()


def issue_certificates(root, basename, hosts):
    """Create a test-only CA and one leaf certificate per host."""
    CertStore.create_store(root, basename, 2048)
    store = CertStore.from_store(root, basename, 2048)
    leaves = {}
    for host in hosts:
        entry = store.get_cert(host, [x509.DNSName(host)])
        pem = entry.cert.to_pem()
        cert_path = root / (host + "-cert.pem")
        key_path = root / (host + "-key.pem")
        cert_path.write_bytes(pem)
        key_path.write_bytes(entry.privatekey.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        leaves[host] = SimpleNamespace(cert=cert_path, key=key_path,
                                       der=ssl.PEM_cert_to_DER_cert(pem.decode("ascii")))
    return SimpleNamespace(ca=root / (basename + "-ca-cert.pem"), leaves=leaves)


def read_http_response(stream):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = stream.recv(65536)
        if not chunk:
            raise ConnectionError("connection closed before response headers")
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    length = next(int(line.split(b":", 1)[1]) for line in head.split(b"\r\n")[1:]
                  if line.lower().startswith(b"content-length:"))
    while len(body) < length:
        chunk = stream.recv(65536)
        if not chunk:
            raise ConnectionError("connection closed before the response body ended")
        body += chunk
    return head, body[:length]


def client_hello(sni):
    """Return the exact first TLS record a Python client would send."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.set_alpn_protocols(["h2", "http/1.1"])
    if sni is None:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    outgoing = ssl.MemoryBIO()
    connection = context.wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=sni)
    try:
        connection.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


class HookRecorder:
    def __init__(self):
        self.calls = []

    def request(self, flow):
        self.calls.append(("request", flow.request.host))

    def response(self, flow):
        self.calls.append(("response", flow.request.host))


class Ready:
    def __init__(self, event):
        self.event = event

    def running(self):
        self.event.set()


class RealTlsProxyTests(unittest.IsolatedAsyncioTestCase):
    """Offline end-to-end TLS through the real proxy: loopback origins only.

    Synthetic host names keep their CONNECT host and SNI; only the proxy's
    outbound TCP connect is remapped to loopback, and any other name is refused,
    so no test performs external DNS or network access.
    """

    @classmethod
    def setUpClass(cls):
        cls.fixtures = tempfile.TemporaryDirectory(prefix="agy-tls-fixtures-")
        root = Path(cls.fixtures.name)
        cls.origin = issue_certificates(root, "agy-test-origin", (PASSTHROUGH_HOST, TARGET_HOST))
        cls.third = issue_certificates(root, "agy-test-third", (UNRELATED_HOST,))

    @classmethod
    def tearDownClass(cls):
        cls.fixtures.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="agy-real-tls-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source, self.addon = load_addon(self.root)
        self.confdir = self.root / "ca"
        self.servers = []
        self.writers = set()
        self.blocked_hosts = []

    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        self.captured = asyncio.Queue()
        self.routes = {
            PASSTHROUGH_HOST: await self.start_origin(self.origin.leaves[PASSTHROUGH_HOST]),
            TARGET_HOST: await self.start_origin(self.origin.leaves[TARGET_HOST]),
            UNRELATED_HOST: await self.start_origin(self.third.leaves[UNRELATED_HOST]),
        }
        self.capture_port = await self.start_server(self.capture_client_hello)

    async def asyncTearDown(self):
        for server in self.servers:
            server.close()
        for writer in list(self.writers):
            writer.close()
        for server in self.servers:
            await asyncio.wait_for(server.wait_closed(), IO_TIMEOUT)

    async def start_server(self, handler, context=None):
        async def tracked(reader, writer):
            self.writers.add(writer)
            try:
                await handler(reader, writer)
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                pass
            finally:
                self.writers.discard(writer)
                writer.close()

        server = await asyncio.start_server(tracked, "127.0.0.1", 0, ssl=context)
        self.servers.append(server)
        return server.sockets[0].getsockname()[1]

    async def start_origin(self, leaf, handler=None, alpn_protocols=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(leaf.cert, leaf.key)
        if alpn_protocols is not None:
            context.set_alpn_protocols(alpn_protocols)
        return await self.start_server(handler or self.serve_origin, context)

    @staticmethod
    async def serve_origin(reader, writer):
        await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IO_TIMEOUT)
        body = json.dumps(ORIGIN_PAYLOAD).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                     b"Content-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
        await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

    async def capture_client_hello(self, reader, writer):
        header = await asyncio.wait_for(reader.readexactly(5), IO_TIMEOUT)
        record = await asyncio.wait_for(reader.readexactly(int.from_bytes(header[3:5], "big")), IO_TIMEOUT)
        self.captured.put_nowait(header + record)

    def remap_outbound(self):
        real_open_connection = asyncio.open_connection

        async def open_connection(host=None, port=None, **kwargs):
            if host in self.routes:
                return await real_open_connection("127.0.0.1", self.routes[host], **kwargs)
            if host == "127.0.0.1":
                return await real_open_connection(host, port, **kwargs)
            self.blocked_hosts.append(host)
            raise ConnectionRefusedError("tests never resolve external host %r" % host)

        return mock.patch("mitmproxy.proxy.server.asyncio.open_connection", open_connection)

    @contextlib.asynccontextmanager
    async def running_proxy(self, addon_path=None, configure=None):
        port = free_port()
        master = self.addon.create_proxy(port, str(self.confdir), addon_path)
        # Upstream verification stays on, trusting only the test origin CA.
        master.options.update(ssl_verify_upstream_trusted_ca=str(self.origin.ca))
        ready = asyncio.Event()
        hooks = HookRecorder()
        master.addons.add(Ready(ready), hooks)
        if configure is not None:
            configure(master)
        with self.remap_outbound():
            task = asyncio.create_task(self.addon.serve_proxy(master))
            readiness = asyncio.create_task(ready.wait())
            try:
                done, _= await asyncio.wait({task, readiness}, timeout=10,
                                             return_when=asyncio.FIRST_COMPLETED)
                if task in done:
                    await task
                    self.fail("Proxy exited before readiness")
                self.assertIn(readiness, done, "Proxy did not become ready")
                yield SimpleNamespace(port=port, master=master, hooks=hooks)
            finally:
                if not readiness.done():
                    readiness.cancel()
                    await asyncio.gather(readiness, return_exceptions=True)
                master.shutdown()
                await asyncio.wait_for(task, 10)
        self.assertEqual(self.blocked_hosts, [])

    def tls_request(self, port, host, cafile, sni=None):
        """Blocking HTTPS GET through an explicit CONNECT tunnel (run in a thread)."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(cafile))
        tunnel = self.addon._open_tunnel(port, host, 443, IO_TIMEOUT)
        try:
            with context.wrap_socket(tunnel, server_hostname=sni or host) as connection:
                leaf = connection.getpeercert(binary_form=True)
                connection.sendall(("GET /v1internal:loadCodeAssist HTTP/1.1\r\nHost: %s\r\n"
                                    "Connection: close\r\n\r\n" % (sni or host)).encode("ascii"))
                head, body = read_http_response(connection)
        finally:
            tunnel.close()
        return leaf, head, json.loads(body)

    async def assert_rejected(self, port, host, cafile):
        with self.assertRaises(ssl.SSLCertVerificationError):
            await asyncio.to_thread(self.tls_request, port, host, cafile)

    def send_client_hello(self, port, connect_host, connect_port, hello):
        tunnel = self.addon._open_tunnel(port, connect_host, connect_port, IO_TIMEOUT)
        try:
            tunnel.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for chunk in (hello[:3], hello[3:48], hello[48:]):
                tunnel.sendall(chunk)
                # Elapsed time is the requirement: the proxy must buffer a
                # ClientHello that arrives in separate segments.
                time.sleep(0.05)
        except BaseException:
            tunnel.close()
            raise
        return tunnel

    async def forwarded_hello(self, port, connect_host, hello, connect_port=443):
        tunnel = await asyncio.to_thread(self.send_client_hello, port, connect_host, connect_port, hello)
        try:
            return await asyncio.wait_for(self.captured.get(), IO_TIMEOUT)
        finally:
            tunnel.close()

    @property
    def proxy_ca(self):
        return self.confdir / "mitmproxy-ca-cert.pem"

    async def test_passthrough_forwards_the_exact_client_hello(self):
        self.routes[PASSTHROUGH_HOST] = self.capture_port
        self.routes[TARGET_HOST] = self.capture_port
        async with self.running_proxy() as proxy:
            hello = client_hello(PASSTHROUGH_HOST)
            self.assertIn(b"http/1.1", hello)
            self.assertEqual(await self.forwarded_hello(proxy.port, PASSTHROUGH_HOST, hello), hello)
            # Negative control: an intercepted Google API host gets mitmproxy's own ClientHello.
            target_hello = client_hello(TARGET_HOST)
            upstream = await self.forwarded_hello(proxy.port, TARGET_HOST, target_hello)
            self.assertNotEqual(upstream, target_hello)
            self.assertEqual(parse_client_hello(upstream).sni, TARGET_HOST)
            self.assertEqual(proxy.hooks.calls, [])

    async def test_passthrough_keeps_origin_certificate_body_and_skips_hooks(self):
        async with self.running_proxy() as proxy:
            leaf, _, body = await asyncio.to_thread(
                self.tls_request, proxy.port, PASSTHROUGH_HOST, self.origin.ca)
            self.assertEqual(leaf, self.origin.leaves[PASSTHROUGH_HOST].der)
            self.assertEqual(body, ORIGIN_PAYLOAD)
            await self.assert_rejected(proxy.port, PASSTHROUGH_HOST, self.proxy_ca)
            self.assertEqual(proxy.hooks.calls, [])

    async def test_googleapis_is_intercepted_with_the_proxy_ca_and_cleaned(self):
        async with self.running_proxy() as proxy:
            leaf, _, body = await asyncio.to_thread(self.tls_request, proxy.port, TARGET_HOST, self.proxy_ca)
            proxy_ca = x509.load_pem_x509_certificate(self.proxy_ca.read_bytes())
            self.assertEqual(x509.load_der_x509_certificate(leaf).issuer, proxy_ca.subject)
            self.assertNotEqual(leaf, self.origin.leaves[TARGET_HOST].der)
            self.assertEqual(body, CLEANED_PAYLOAD)
            self.assertEqual(body["allowedTiers"], ORIGIN_PAYLOAD["allowedTiers"])
            self.assertIn(("response", TARGET_HOST), proxy.hooks.calls)
            await self.assert_rejected(proxy.port, TARGET_HOST, self.third.ca)

    async def test_mismatched_connect_host_and_sni_stay_untouched(self):
        self.routes[PASSTHROUGH_HOST] = self.capture_port
        self.routes[TARGET_HOST] = self.capture_port
        self.routes[OTHER_TARGET_HOST] = self.capture_port
        cases = (
            (PASSTHROUGH_HOST, 443, TARGET_HOST),
            (TARGET_HOST, 443, PASSTHROUGH_HOST),
            (TARGET_HOST, 443, None),
            ("127.0.0.1", self.capture_port, TARGET_HOST),
            # Both names pass allow_hosts on their own; only the bootstrap guard
            # sees that they differ.
            (TARGET_HOST, 443, OTHER_TARGET_HOST),
            (OTHER_TARGET_HOST, 443, TARGET_HOST),
        )
        async with self.running_proxy() as proxy:
            for connect_host, connect_port, sni in cases:
                with self.subTest(connect=connect_host, sni=sni):
                    hello = client_hello(sni)
                    forwarded = await self.forwarded_hello(proxy.port, connect_host, hello, connect_port)
                    self.assertEqual(forwarded, hello)
            self.assertEqual(proxy.hooks.calls, [])

    async def test_ca_bundle_alone_trusts_both_paths_and_rejects_an_unrelated_ca(self):
        async with self.running_proxy() as proxy:
            self.assertTrue((self.confdir / "ca-bundle.pem").is_file())
            # The test origin CA stands in for certifi's public roots.
            bundle = self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
            passthrough_leaf, _, _ = await asyncio.to_thread(
                self.tls_request, proxy.port, PASSTHROUGH_HOST, bundle)
            self.assertEqual(passthrough_leaf, self.origin.leaves[PASSTHROUGH_HOST].der)
            _, _, body = await asyncio.to_thread(self.tls_request, proxy.port, TARGET_HOST, bundle)
            self.assertEqual(body, CLEANED_PAYLOAD)
            await self.assert_rejected(proxy.port, UNRELATED_HOST, bundle)

    async def test_custom_addon_mode_keeps_host_policy_and_bundle(self):
        custom = self.root / "custom-addon.py"
        custom.write_text("def response(flow):\n"
                          "    flow.response.headers['x-synthetic-addon'] = 'custom'\n", encoding="utf-8")
        async with self.running_proxy(str(custom)) as proxy:
            self.assertEqual(proxy.master.options.allow_hosts, [self.addon.GOOGLEAPIS_HOST_RE])
            self.assertIsNotNone(proxy.master.addons.get("agy-tls-policy"))
            self.assertTrue((self.confdir / "ca-bundle.pem").is_file())
            _, head, _ = await asyncio.to_thread(self.tls_request, proxy.port, TARGET_HOST, self.proxy_ca)
            self.assertIn(b"x-synthetic-addon: custom", head.lower())
            leaf, head, body = await asyncio.to_thread(
                self.tls_request, proxy.port, PASSTHROUGH_HOST, self.origin.ca)
            self.assertEqual(leaf, self.origin.leaves[PASSTHROUGH_HOST].der)
            self.assertNotIn(b"x-synthetic-addon", head.lower())
            self.assertEqual(body, ORIGIN_PAYLOAD)
            self.assertEqual([call for call in proxy.hooks.calls if call[1] != TARGET_HOST], [])

    async def verify(self, port, strict=False):
        lines = []
        report = await asyncio.to_thread(
            self.addon.verify_proxy, port, self.confdir, TARGET_HOST, PASSTHROUGH_HOST,
            IO_TIMEOUT, lines.append)
        return report, report.exit_code(strict), "\n".join(lines)

    async def test_verify_proxy_passes_all_five_checks(self):
        unrelated_directories = []
        create_unrelated_ca = self.addon._create_unrelated_ca

        def record_unrelated_ca(directory):
            unrelated_directories.append(Path(directory))
            return create_unrelated_ca(directory)

        async with self.running_proxy() as proxy:
            self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
            with mock.patch.object(self.addon, "_create_unrelated_ca", record_unrelated_ca):
                report, code, text = await self.verify(proxy.port, strict=True)
        self.assertEqual(code, 0, text)
        self.assertEqual([(result.check, result.status) for result in report.results],
                         [(check, "PASS") for check in "ABCDE"])
        self.assertEqual(text.count("PASS"), 5)
        self.assertEqual(len(unrelated_directories), 1)
        self.assertFalse(unrelated_directories[0].exists(), "temporary unrelated CA was not removed")

    async def test_verify_proxy_reports_legacy_interception_as_policy_failure(self):
        def intercept_everything(master):
            master.options.update(allow_hosts=[])
            master.addons.remove(master.addons.get("agy-tls-policy"))

        async with self.running_proxy(configure=intercept_everything) as proxy:
            self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
            report, code, text = await self.verify(proxy.port)
        self.assertEqual(code, 1, text)
        statuses = {result.check: result.status for result in report.results}
        self.assertEqual(statuses["C"], "FAIL", text)
        self.assertEqual(statuses["A"], "PASS", text)

    def test_verify_proxy_distinguishes_an_unreachable_proxy(self):
        CertStore.create_store(self.confdir, "mitmproxy", 2048)
        self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
        lines = []
        report = self.addon.verify_proxy(free_port(), self.confdir, TARGET_HOST, PASSTHROUGH_HOST,
                                         IO_TIMEOUT, lines.append)
        self.assertEqual([result.status for result in report.results], ["NETWORK"] * 5, lines)
        self.assertEqual(report.exit_code(strict=False), 2)
        self.assertEqual(report.exit_code(strict=True), 1)
        self.assertEqual(self.addon._verify_summary(report, False)[0], 2)
        self.assertIn("NETWORK FAILURE", self.addon._verify_summary(report, False)[1])

    def test_verify_proxy_requires_both_trust_files(self):
        CertStore.create_store(self.confdir, "mitmproxy", 2048)
        lines = []
        report = self.addon.verify_proxy(free_port(), self.confdir, TARGET_HOST, PASSTHROUGH_HOST,
                                         IO_TIMEOUT, lines.append)
        self.assertEqual(report.exit_code(strict=False), 1)
        self.assertIn("ca-bundle.pem", lines[0])

    def test_verify_proxy_reports_a_malformed_trust_file_as_setup_error(self):
        CertStore.create_store(self.confdir, "mitmproxy", 2048)
        self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
        for name in ("ca-bundle.pem", "mitmproxy-ca-cert.pem"):
            with self.subTest(name=name):
                trust_file = self.confdir / name
                original = trust_file.read_bytes()
                trust_file.write_text("not a PEM certificate\n", encoding="utf-8")
                try:
                    lines = []
                    report = self.addon.verify_proxy(free_port(), self.confdir, TARGET_HOST,
                                                     PASSTHROUGH_HOST, IO_TIMEOUT, lines.append)
                    self.assertIn(name, report.setup_error)
                    self.assertEqual(report.results, [])
                    self.assertEqual(report.exit_code(strict=False), 1)
                    self.assertTrue(lines and lines[0].startswith("[setup] FAIL"), lines)
                    # The CLI still prints its summary line and exits 1.
                    result = subprocess.run(
                        [sys.executable, "-I", str(self.source), "--verify-proxy", "--port", str(free_port()),
                         "--confdir", str(self.confdir), "--target-host", TARGET_HOST,
                         "--passthrough-host", PASSTHROUGH_HOST],
                        capture_output=True, text=True, timeout=60)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertIn(name, result.stdout)
                    self.assertIn("verify-proxy: POLICY FAILURE", result.stdout.splitlines()[-1])
                finally:
                    trust_file.write_bytes(original)

    def test_verify_proxy_total_timeout_bounds_the_whole_run(self):
        CertStore.create_store(self.confdir, "mitmproxy", 2048)
        self.addon.write_ca_bundle(self.confdir, roots_path=self.origin.ca)
        # A listener that never accepts: TCP connects succeed, CONNECT never answers.
        with socket.socket() as silent:
            silent.bind(("127.0.0.1", 0))
            silent.listen(8)
            lines = []
            started = time.monotonic()
            report = self.addon.verify_proxy(silent.getsockname()[1], self.confdir, TARGET_HOST,
                                             PASSTHROUGH_HOST, 2.0, lines.append, total_timeout=1.0)
            elapsed = time.monotonic() - started
        # Without the shared budget five 2 s probes would take about 10 s.
        self.assertLess(elapsed, 2.5, lines)
        self.assertEqual([result.status for result in report.results], ["NETWORK"] * 5, lines)
        self.assertIn("not attempted", report.results[-1].detail)
        self.assertEqual(report.exit_code(strict=False), 2)

    def _client_ssl_context(self, cafile, alpn_protocols=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(cafile))
        if alpn_protocols is not None:
            context.set_alpn_protocols(alpn_protocols)
        return context

    async def _open_tls_tunnel(self, port, host, cafile, alpn_protocols=None):
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), IO_TIMEOUT)
        try:
            authority = "%s:443" % host
            writer.write(("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (authority, authority)).encode("ascii"))
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IO_TIMEOUT)
            self.assertIn(b"200", head.split(b"\r\n", 1)[0])
            await asyncio.wait_for(
                writer.start_tls(self._client_ssl_context(cafile, alpn_protocols), server_hostname=host),
                IO_TIMEOUT,
            )
            return reader, writer
        except BaseException:
            writer.close()
            await writer.wait_closed()
            raise

    @staticmethod
    async def _read_http_request(reader):
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IO_TIMEOUT)
        lines = head.decode("latin-1").split("\r\n")
        content_length = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())
        if content_length:
            await asyncio.wait_for(reader.readexactly(content_length), IO_TIMEOUT)
        return lines[0]

    def _make_chunked_streaming_handler(self, content_type, chunk1, chunk2, release_chunk2, chunk2_sent):
        async def handler(reader, writer):
            request_line = await self._read_http_request(reader)
            if request_line.startswith("GET /v1internal:loadCodeAssist"):
                body = json.dumps(ORIGIN_PAYLOAD).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                             b"Content-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(body), body))
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                return
            writer.write((
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: %s\r\n"
                "Transfer-Encoding: chunked\r\n"
                "Connection: close\r\n\r\n" % content_type
            ).encode("latin-1"))
            writer.write(b"%x\r\n%s\r\n" % (len(chunk1), chunk1))
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            await asyncio.wait_for(release_chunk2.wait(), IO_TIMEOUT)
            chunk2_sent.set()
            writer.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(chunk2), chunk2))
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

        return handler

    @staticmethod
    async def _pump_chunked_body(reader, received, updated):
        while True:
            size_line = await reader.readline()
            if not size_line:
                raise EOFError("chunked body ended before terminating chunk")
            if not size_line.endswith(b"\r\n"):
                raise ValueError("chunk size line missing CRLF delimiter: %r" % (size_line,))
            size = int(size_line[:-2].split(b";", 1)[0].strip(), 16)
            if size == 0:
                if await reader.readexactly(2) != b"\r\n":
                    raise ValueError("terminating chunk missing CRLF delimiter")
                return
            received.extend(await reader.readexactly(size))
            if await reader.readexactly(2) != b"\r\n":
                raise ValueError("chunk payload missing CRLF delimiter")
            updated.set()

    async def _wait_for_prefix(self, received, updated, expected, timeout):
        deadline = time.monotonic() + timeout
        while len(received) < len(expected):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError("timed out waiting for streamed prefix")
            updated.clear()
            await asyncio.wait_for(updated.wait(), remaining)

    async def _stream_http1_with_barrier(self, port, path, chunk1, chunk2, release_chunk2, chunk2_sent,
                                         first_timeout=IO_TIMEOUT):
        reader, writer = await self._open_tls_tunnel(port, TARGET_HOST, self.proxy_ca)
        pump = None
        try:
            body = b"{}"
            writer.write((
                "POST %s HTTP/1.1\r\n"
                "Host: %s\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: %d\r\n"
                "Connection: close\r\n\r\n" % (path, TARGET_HOST, len(body))
            ).encode("ascii") + body)
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), first_timeout)
            self.assertIn(b"200", head.split(b"\r\n", 1)[0])
            received = bytearray()
            updated = asyncio.Event()
            pump = asyncio.create_task(self._pump_chunked_body(reader, received, updated))
            try:
                await self._wait_for_prefix(received, updated, chunk1, first_timeout)
            except asyncio.TimeoutError:
                return False, received, updated, pump
            self.assertEqual(bytes(received), chunk1)
            self.assertFalse(chunk2_sent.is_set())
            release_chunk2.set()
            await asyncio.wait_for(pump, IO_TIMEOUT)
            self.assertEqual(await asyncio.wait_for(reader.read(), IO_TIMEOUT), b"")
            return True, bytes(received), updated, None
        finally:
            if pump is not None and not pump.done():
                pump.cancel()
                await asyncio.gather(pump, return_exceptions=True)
            writer.close()
            await writer.wait_closed()

    async def test_live_http1_sse_streams_before_eof_and_keeps_json_cleaning(self):
        chunk1 = b'data: {"chunk": 1}\n\n'
        chunk2 = b'data: {"chunk": 2}\n\n'
        release_chunk2 = asyncio.Event()
        chunk2_sent = asyncio.Event()
        self.routes[TARGET_HOST] = await self.start_origin(
            self.origin.leaves[TARGET_HOST],
            self._make_chunked_streaming_handler(
                "text/event-stream; charset=utf-8", chunk1, chunk2, release_chunk2, chunk2_sent),
        )
        Path(self.addon.VERBOSE_FLAG).touch()
        async with self.running_proxy() as proxy:
            streamed, body, _, _ = await self._stream_http1_with_barrier(
                proxy.port, "/v1internal:streamGenerateContent?alt=sse&key=synthetic-secret",
                chunk1, chunk2, release_chunk2, chunk2_sent)
            self.assertTrue(streamed)
            self.assertEqual(body, chunk1 + chunk2)
            _, _, cleaned = await asyncio.to_thread(self.tls_request, proxy.port, TARGET_HOST, self.proxy_ca)
            self.assertEqual(cleaned, CLEANED_PAYLOAD)
        log_text = Path(self.addon.LOG).read_text()
        self.assertIn(
            "SHAPE POST https://%s/v1internal:streamGenerateContent 200 -> <streamed, text/event-stream; charset=utf-8>"
            % TARGET_HOST,
            log_text,
        )
        self.assertNotIn("SHAPE POST https://%s/v1internal:streamGenerateContent?" % TARGET_HOST, log_text)
        self.assertNotIn("TypeError", log_text)

    async def test_live_http1_stream_method_streams_even_with_json_content_type(self):
        chunk1 = b'[{"part": 1},'
        chunk2 = b'{"part": 2}]'
        release_chunk2 = asyncio.Event()
        chunk2_sent = asyncio.Event()
        self.routes[TARGET_HOST] = await self.start_origin(
            self.origin.leaves[TARGET_HOST],
            self._make_chunked_streaming_handler(
                "application/json; charset=UTF-8", chunk1, chunk2, release_chunk2, chunk2_sent),
        )
        async with self.running_proxy() as proxy:
            streamed, body, _, _ = await self._stream_http1_with_barrier(
                proxy.port, "/v1internal:streamGenerateContent", chunk1, chunk2, release_chunk2, chunk2_sent)
            self.assertTrue(streamed)
            self.assertEqual(body, chunk1 + chunk2)

    async def test_negative_control_without_responseheaders_buffers_until_eof(self):
        chunk1 = b'data: {"chunk": 1}\n\n'
        chunk2 = b'data: {"chunk": 2}\n\n'
        release_chunk2 = asyncio.Event()
        chunk2_sent = asyncio.Event()
        self.routes[TARGET_HOST] = await self.start_origin(
            self.origin.leaves[TARGET_HOST],
            self._make_chunked_streaming_handler(
                "text/event-stream; charset=utf-8", chunk1, chunk2, release_chunk2, chunk2_sent),
        )

        def disable_streaming(master):
            previous = master.addons.get("agy-region-fixer")
            master.addons.remove(previous)
            master.addons.add(SimpleNamespace(
                name="agy-region-fixer",
                request=self.addon.request,
                response=self.addon.response,
            ))

        async with self.running_proxy(configure=disable_streaming) as proxy:
            reader, writer = await self._open_tls_tunnel(proxy.port, TARGET_HOST, self.proxy_ca)
            try:
                body = b"{}"
                writer.write((
                    "POST /v1internal:streamGenerateContent?alt=sse HTTP/1.1\r\n"
                    "Host: %s\r\n"
                    "Content-Type: application/json\r\n"
                    "Content-Length: %d\r\n"
                    "Connection: close\r\n\r\n" % (TARGET_HOST, len(body))
                ).encode("ascii") + body)
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 0.4)
                self.assertFalse(chunk2_sent.is_set())
                release_chunk2.set()
                raw = await asyncio.wait_for(reader.read(), IO_TIMEOUT)
                self.assertIn(b"200", raw.split(b"\r\n", 1)[0])
                self.assertIn(chunk1, raw)
                self.assertIn(chunk2, raw)
            finally:
                writer.close()
                await writer.wait_closed()

    async def test_live_http2_sse_streams_data_frame_before_eof(self):
        chunk1 = b'data: {"h2": 1}\n\n'
        chunk2 = b'data: {"h2": 2}\n\n'
        release_chunk2 = asyncio.Event()
        chunk2_sent = asyncio.Event()

        async def h2_origin(reader, writer):
            conn = H2Connection(config=H2Configuration(client_side=False, header_encoding="utf-8"))
            conn.initiate_connection()
            writer.write(conn.data_to_send())
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            stream_id = None
            while True:
                data = await asyncio.wait_for(reader.read(65536), IO_TIMEOUT)
                if not data:
                    return
                events = conn.receive_data(data)
                for event in events:
                    if isinstance(event, RequestReceived):
                        stream_id = event.stream_id
                    elif isinstance(event, DataReceived):
                        conn.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                    elif isinstance(event, StreamEnded) and event.stream_id == stream_id:
                        conn.send_headers(stream_id, [
                            (":status", "200"),
                            ("content-type", "text/event-stream; charset=utf-8"),
                        ])
                        conn.send_data(stream_id, chunk1, end_stream=False)
                        writer.write(conn.data_to_send())
                        await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                        await asyncio.wait_for(release_chunk2.wait(), IO_TIMEOUT)
                        chunk2_sent.set()
                        conn.send_data(stream_id, chunk2, end_stream=True)
                        writer.write(conn.data_to_send())
                        await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                    elif isinstance(event, ConnectionTerminated):
                        return
                pending = conn.data_to_send()
                if pending:
                    writer.write(pending)
                    await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

        self.routes[TARGET_HOST] = await self.start_origin(
            self.origin.leaves[TARGET_HOST], h2_origin, alpn_protocols=["h2"])
        async with self.running_proxy() as proxy:
            reader, writer = await self._open_tls_tunnel(
                proxy.port, TARGET_HOST, self.proxy_ca, alpn_protocols=["h2"])
            try:
                ssl_object = writer.get_extra_info("ssl_object")
                self.assertEqual(ssl_object.selected_alpn_protocol(), "h2")
                conn = H2Connection(config=H2Configuration(client_side=True, header_encoding="utf-8"))
                conn.initiate_connection()
                conn.send_headers(1, [
                    (":method", "POST"),
                    (":scheme", "https"),
                    (":authority", TARGET_HOST),
                    (":path", "/v1internal:streamGenerateContent?alt=sse"),
                    ("content-type", "application/json"),
                ])
                conn.send_data(1, b"{}", end_stream=True)
                writer.write(conn.data_to_send())
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

                status = None
                received = bytearray()
                ended = False
                while not ended:
                    data = await asyncio.wait_for(reader.read(65536), IO_TIMEOUT)
                    if not data:
                        self.fail("HTTP/2 stream closed before END_STREAM")
                    for event in conn.receive_data(data):
                        if isinstance(event, ResponseReceived):
                            status = dict(event.headers).get(":status")
                        elif isinstance(event, DataReceived):
                            received.extend(event.data)
                            conn.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
                            if not release_chunk2.is_set() and bytes(received) == chunk1:
                                self.assertFalse(chunk2_sent.is_set())
                                release_chunk2.set()
                        elif isinstance(event, StreamEnded) and event.stream_id == 1:
                            ended = True
                    pending = conn.data_to_send()
                    if pending:
                        writer.write(pending)
                        await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                self.assertEqual(status, "200")
                self.assertTrue(release_chunk2.is_set())
                self.assertEqual(bytes(received), chunk1 + chunk2)
            finally:
                writer.close()
                await writer.wait_closed()

    async def test_stream_large_bodies_config_and_midstream_json_switch(self):
        custom = self.root / "custom-addon.py"
        custom.write_text("def response(flow):\n    pass\n", encoding="utf-8")
        async with self.running_proxy(str(custom)) as custom_proxy:
            self.assertIsNone(custom_proxy.master.options.stream_large_bodies)

        payload = json.dumps({"items": ["x" * 256 for _ in range(12)]}).encode()
        self.assertGreater(len(payload), 2048)

        async def chunked_json_origin(reader, writer):
            await self._read_http_request(reader)
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            midpoint = len(payload) // 2
            for part in (payload[:midpoint], payload[midpoint:]):
                writer.write(b"%x\r\n%s\r\n" % (len(part), part))
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            writer.write(b"0\r\n\r\n")
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

        self.routes[TARGET_HOST] = await self.start_origin(self.origin.leaves[TARGET_HOST], chunked_json_origin)
        Path(self.addon.VERBOSE_FLAG).touch()
        configured = {}

        def shrink_limit(master):
            configured["initial"] = master.options.stream_large_bodies
            master.options.update(stream_large_bodies="1k")

        async with self.running_proxy(configure=shrink_limit) as proxy:
            self.assertEqual(configured["initial"], str(self.addon.MAX_JSON_BUFFER_BYTES))
            reader, writer = await self._open_tls_tunnel(proxy.port, TARGET_HOST, self.proxy_ca)
            try:
                writer.write((
                    "GET /v1internal:loadCodeAssist HTTP/1.1\r\n"
                    "Host: %s\r\nConnection: close\r\n\r\n" % TARGET_HOST
                ).encode("ascii"))
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IO_TIMEOUT)
                self.assertIn(b"200", head.split(b"\r\n", 1)[0])
                received = bytearray()
                updated = asyncio.Event()
                await asyncio.wait_for(self._pump_chunked_body(reader, received, updated), IO_TIMEOUT)
                self.assertEqual(await asyncio.wait_for(reader.read(), IO_TIMEOUT), b"")
                self.assertEqual(bytes(received), payload)
            finally:
                writer.close()
                await writer.wait_closed()
        log_text = Path(self.addon.LOG).read_text()
        self.assertIn("SHAPE GET https://%s/v1internal:loadCodeAssist 200 -> <streamed, application/json>" % TARGET_HOST,
                      log_text)


if __name__ == "__main__":
    unittest.main()
