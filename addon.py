# ============================================================================
# agy-region-fixer — mitmproxy addon (TEMPLATE)
# Single source of truth for the cleaning logic: install.sh and install.ps1
# copy this file and substitute @@LOG@@ and @@VERBOSE_FLAG@@.
# (the file becomes runnable Python only after the installer substitutes them)
# ============================================================================
import json
import os
import re
import shutil
import socket
import ssl
import stat
import string
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote
from mitmproxy import http

LOG = "@@LOG@@"
VERBOSE_FLAG = "@@VERBOSE_FLAG@@"
MAX_LOG = 5 * 1024 * 1024

# Only *.googleapis.com is intercepted. mitmproxy matches allow_hosts against
# "host:port" strings (case-insensitively); every other tunnel is forwarded as raw
# bytes, so browser-like TLS fingerprints of child processes stay untouched.
GOOGLEAPIS_HOST_RE = r"(?a)\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+googleapis\.com\.?:[0-9]+\Z"
_TARGET_HOST = re.compile(r"(?a)\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+googleapis\.com\Z")
_MAX_HOST_LENGTH = 253
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
MAX_JSON_BUFFER_BYTES = 2 * 1024 * 1024
_BUFFERABLE_MEDIA_TYPES = frozenset({"application/json", "text/json", "application/problem+json"})
_STREAM_ALT_VALUES = frozenset({"sse", "media"})
_STREAM_METHOD_PATH = re.compile(r"(?a):stream(?:[A-Z_][A-Za-z0-9_]*)?\Z")

PROXY_CA_NAME = "mitmproxy-ca-cert.pem"
CA_BUNDLE_NAME = "ca-bundle.pem"
_PEM_CERTIFICATE = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----")
_REPLACE_ATTEMPTS = 5
_REPLACE_RETRY_SECONDS = 0.1

def _log(s):
    try:
        if os.path.getsize(LOG) > MAX_LOG:
            open(LOG, "w").close()  # simple rotation: the log grew past 5MB, so truncate it
    except OSError:
        pass
    try:
        with open(LOG, "a") as f:
            f.write(s + "\n")
    except OSError:
        pass

# verbose mode records the SHAPE of Google's JSON answers (field names and types) so a change in
# the API can be diagnosed without exposing tokens or personal data: values are never written,
# except for these keys, which hold enumerations and tier ids
SHAPE_VALUE_KEYS = ("reasonCode", "reason_code", "tierId", "tier_id")
SHAPE_MAX_DEPTH = 5
SHAPE_MAX_KEYS = 40
SHAPE_MAX_CHARS = 4000

def _shape(obj, key=None, depth=0):
    if depth > SHAPE_MAX_DEPTH:
        return "..."
    if isinstance(obj, dict):
        return {k: _shape(v, k, depth + 1) for k, v in list(obj.items())[:SHAPE_MAX_KEYS]}
    if isinstance(obj, list):
        return [_shape(obj[0], key, depth + 1), "x%d" % len(obj)] if obj else []
    if isinstance(obj, str):
        return obj[:80] if key in SHAPE_VALUE_KEYS else "str"
    return type(obj).__name__

def _log_shape(flow, body):
    url = flow.request.pretty_url.split("?")[0]
    head = "SHAPE %s %s %s" % (flow.request.method, url, flow.response.status_code)
    try:
        text = json.dumps(_shape(json.loads(body)), ensure_ascii=False)
    except Exception:
        text = "<not json, %d bytes, %s>" % (len(body), flow.response.headers.get("content-type", "?"))
    _log(head + " -> " + text[:SHAPE_MAX_CHARS])

def _normalize_host(host):
    """ASCII-lowercase a host name and strip at most one trailing dot."""
    if not isinstance(host, str):
        return ""
    host = host.translate(_ASCII_LOWER)
    return host[:-1] if host.endswith(".") else host

def _target_host(raw_host):
    """Normalize a raw host exactly once; return it only for a valid *.googleapis.com subdomain.

    Callers must pass the host as received: normalizing twice would strip two
    trailing dots and accept a name such as "a.googleapis.com..".
    """
    host = _normalize_host(raw_host)
    if len(host) <= _MAX_HOST_LENGTH and _TARGET_HOST.match(host) is not None:
        return host
    return None

def _is_target_host(host):
    """True only for a syntactically valid subdomain of googleapis.com."""
    return _target_host(host) is not None

def _is_target_flow(flow):
    # A plain-HTTP client controls the Host header independently of the request
    # target: both must name the same Google API host.
    host = _target_host(flow.request.host)
    if host is None:
        return False
    pretty = flow.request.pretty_host
    return not pretty or _normalize_host(pretty) == host

def request(flow: http.HTTPFlow):
    # full-URL logging only in verbose mode (for debugging): create <prefix>/verbose.flag;
    # the flag is checked on every request, so it can be toggled without restarting the proxy
    if _is_target_flow(flow) and os.path.exists(VERBOSE_FLAG):
        _log(f"REQ {flow.request.method} {flow.request.pretty_url}")

def _should_stream_response(flow: http.HTTPFlow) -> bool:
    if not _is_target_flow(flow):
        return True
    media_type = flow.response.headers.get("content-type", "").split(";", 1)[0].strip().translate(_ASCII_LOWER)
    if media_type and media_type not in _BUFFERABLE_MEDIA_TYPES:
        return True
    for key, value in flow.request.query.items(multi=True):
        if key.translate(_ASCII_LOWER) == "alt" and value.translate(_ASCII_LOWER) in _STREAM_ALT_VALUES:
            return True
    path = unquote(flow.request.path.split("?", 1)[0])
    if _STREAM_METHOD_PATH.search(path) is not None:
        return True
    content_length = flow.response.headers.get("content-length", "")
    if content_length:
        try:
            if int(content_length) > MAX_JSON_BUFFER_BYTES:
                return True
        except ValueError:
            pass
    return False

def responseheaders(flow: http.HTTPFlow):
    if flow.response is None or flow.response.stream:
        return
    if _should_stream_response(flow):
        flow.response.stream = True

def response(flow: http.HTTPFlow):
    # clean ONLY responses from Google API domains; leave other sites alone
    if flow.response is None or not _is_target_flow(flow):
        return
    verbose = os.path.exists(VERBOSE_FLAG)
    if flow.response.stream:
        if verbose:
            url = flow.request.pretty_url.split("?", 1)[0]
            content_type = flow.response.headers.get("content-type", "?")
            _log("SHAPE %s %s %s -> <streamed, %s>" % (
                flow.request.method, url, flow.response.status_code, content_type))
        return
    try:
        body = flow.response.get_text()
    except Exception:
        if verbose:
            _log("SHAPE %s %s %s -> <undecodable body>" % (
                flow.request.method, flow.request.pretty_url.split("?", 1)[0], flow.response.status_code))
        return
    if body is None:
        if verbose:
            url = flow.request.pretty_url.split("?", 1)[0]
            content_type = flow.response.headers.get("content-type", "?")
            _log("SHAPE %s %s %s -> <no body, %s>" % (
                flow.request.method, url, flow.response.status_code, content_type))
        return
    if verbose:
        _log_shape(flow, body)
    if "ineligibleTiers" not in body and "ineligible_tiers" not in body:
        return
    try:
        data = json.loads(body)
    except Exception:
        return
    changed = []
    def clean(obj):
        if isinstance(obj, dict):
            for k in list(obj.keys()):
                if k in ("ineligibleTiers", "ineligible_tiers"):
                    obj[k] = []
                    changed.append(k)
                else:
                    clean(obj[k])
        elif isinstance(obj, list):
            for v in obj:
                clean(v)
    clean(data)
    if changed:
        flow.response.set_text(json.dumps(data))
        _log(f"CLEANED {changed} in {flow.request.pretty_url}")


# --- combined trust store ----------------------------------------------------
# SSL_CERT_FILE replaces the whole trust store in many clients (Python, rustls,
# OpenSSL -CAfile), so the launcher points it at public roots + the local proxy CA.

def _parse_certificates(text, label):
    """Validate a PEM text that must hold only certificates.

    Return (DER bytes of every certificate, DER bytes of the certificates OpenSSL
    accepts as certificate authorities); leaf certificates (BasicConstraints
    CA=false) are only in the first set.
    """
    if "PRIVATE KEY" in text:
        raise ValueError(f"{label} contains a private key")
    blocks = _PEM_CERTIFICATE.findall(text)
    if not blocks or text.count("-----BEGIN") != len(blocks):
        raise ValueError(f"{label} does not contain only PEM certificates")
    ders = {ssl.PEM_cert_to_DER_cert(block) for block in blocks}
    # Isolated from SSL_CERT_FILE/SSL_CERT_DIR: only this text is loaded.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        context.load_verify_locations(cadata=text)
    except ssl.SSLError as error:
        raise ValueError(f"{label} contains an invalid certificate: {error}") from None
    if context.cert_store_stats()["x509"] != len(ders):
        raise ValueError(f"{label} contains an unparsable certificate")
    return ders, set(context.get_ca_certs(binary_form=True))

def _certificate_authorities(text, label):
    return _parse_certificates(text, label)[1]

def _read_pem(path, label):
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read {label} ({path}): {error}") from None

def _bundle_text(roots_path, proxy_ca_path):
    roots = _read_pem(roots_path, "public roots")
    proxy_ca = _read_pem(proxy_ca_path, PROXY_CA_NAME)
    proxy_certificates, proxy_authorities = _parse_certificates(proxy_ca, PROXY_CA_NAME)
    # The whole file is published, so a non-CA certificate in it must not slip through.
    if not proxy_authorities or proxy_authorities != proxy_certificates:
        raise ValueError(f"{PROXY_CA_NAME} must contain only certificate authorities")
    # A leaf certificate cannot anchor any public chain: count only real CAs.
    if not _certificate_authorities(roots, "public roots") - proxy_authorities:
        raise ValueError("public roots contain no certificate authority besides the proxy CA")
    combined = roots.rstrip("\r\n") + "\n" + proxy_ca.strip("\r\n") + "\n"
    if not proxy_authorities <= _certificate_authorities(combined, CA_BUNDLE_NAME):
        raise ValueError(f"{PROXY_CA_NAME} is not a usable certificate authority")
    return combined.encode("utf-8")

def _bundle_is_current(target, data):
    try:
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or target.read_bytes() != data:
            return False
        # Any extra bit (setuid, sticky, group write) means the mode must be repaired.
        return os.name == "nt" or stat.S_IMODE(info.st_mode) == 0o644
    except OSError:
        return False

def _replace_with_retry(source, destination):
    # Windows refuses to replace a file another process is reading; such readers
    # (a starting CLI) hold it only briefly.
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_RETRY_SECONDS)

def _write_atomically(target, data):
    descriptor, temporary = tempfile.mkstemp(prefix=".ca-bundle.", suffix=".tmp", dir=target.parent)
    try:
        try:
            handle = os.fdopen(descriptor, "wb")
        except BaseException:
            os.close(descriptor)
            raise
        with handle:  # the descriptor must be closed before os.replace on Windows
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o644)
        _replace_with_retry(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise

def write_ca_bundle(confdir, roots_path=None):
    """Publish <confdir>/ca-bundle.pem = certifi roots + the public proxy CA.

    The proxy CA file is only read; its private key (mitmproxy-ca.pem) never is.
    An unchanged bundle is left in place, so repeated starts keep its inode.
    """
    directory = Path(confdir)
    if roots_path is None:
        import certifi
        roots_path = certifi.where()
    data = _bundle_text(roots_path, directory / PROXY_CA_NAME)
    target = directory / CA_BUNDLE_NAME
    if not _bundle_is_current(target, data):
        _write_atomically(target, data)
    return target


class _TlsPolicy:
    """Intercept TLS only when the CONNECT host and the SNI name the same Google API host."""
    name = "agy-tls-policy"

    def tls_clienthello(self, data):
        if data.ignore_connection:
            return
        address = data.context.server.address
        # Each raw name is normalized exactly once (see _target_host).
        connect_host = _target_host(address[0]) if address else None
        sni = _target_host(data.client_hello.sni)
        if connect_host is None or sni != connect_host:
            # mitmproxy forwards the buffered original ClientHello into a raw
            # TCP tunnel without negotiating TLS upstream itself.
            data.ignore_connection = True


class _CaBundlePublisher:
    name = "agy-ca-bundle"

    def __init__(self, confdir):
        self.confdir = confdir

    def running(self):
        try:
            write_ca_bundle(self.confdir)
        except Exception as error:
            # A previous bundle (if any) stays valid; launchers fail open without one.
            _log(f"CA-BUNDLE not updated: {type(error).__name__}: {error}")


def create_proxy(port, confdir, addon_path=None):
    """Create the proxy inside a running event loop, without script reloading."""
    from types import SimpleNamespace
    from mitmproxy.options import Options
    from mitmproxy.tools.dump import DumpMaster

    options = Options(listen_host="127.0.0.1", listen_port=port, confdir=confdir,
                      allow_hosts=[GOOGLEAPIS_HOST_RE])
    master = DumpMaster(options, with_dumper=False)
    # Scripts are installed as immutable process inputs. A service restart loads
    # a new version; ScriptLoader's once-per-second stat loop is unnecessary.
    loader = master.addons.get("scriptloader")
    if loader is not None:
        master.addons.remove(loader)
    # Bootstrap-owned policy runs before any filtering hooks, custom ones included.
    master.addons.add(_TlsPolicy(), _CaBundlePublisher(os.path.expanduser(confdir)))
    if addon_path is None:
        master.options.update(stream_large_bodies=str(MAX_JSON_BUFFER_BYTES))
        filtering = SimpleNamespace(
            name="agy-region-fixer",
            request=request,
            responseheaders=responseheaders,
            response=response,
        )
    else:
        # Preserve the ordinary mitmproxy script contract for AGY_ADDON_URL:
        # module-level hooks and an optional addons list; no executable main.
        import importlib.util
        import sys

        path = Path(addon_path).resolve(strict=True)
        spec = importlib.util.spec_from_file_location("agy_custom_addon", path)
        filtering = importlib.util.module_from_spec(spec)
        previous_path = sys.path
        try:
            sys.path = [str(path.parent), *sys.path]
            spec.loader.exec_module(filtering)
        finally:
            sys.path = previous_path
        if not hasattr(filtering, "name"):
            filtering.name = "agy-custom-addon"
    master.addons.add(filtering)
    return master


async def serve_proxy(master):
    import asyncio

    try:
        await master.run()
    finally:
        # DumpMaster's done hooks do not close listening sockets themselves.
        # Release them before asyncio tears down its loop on graceful shutdown.
        server = master.addons.get("proxyserver")
        if server is not None:
            await asyncio.wait_for(server.servers.update([]), timeout=5)


async def run_proxy(port, confdir, addon_path=None):
    import asyncio
    import signal

    master = create_proxy(port, confdir, addon_path)
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGTERM, master.shutdown)
    except NotImplementedError:
        # Windows event loops do not implement add_signal_handler.
        signal.signal(signal.SIGTERM, lambda *_: master.shutdown())
    await serve_proxy(master)


# --- --verify-proxy diagnostic ------------------------------------------------
# Every probe opens its own CONNECT tunnel and trusts exactly one named file, so
# curl capath, Schannel, NO_PROXY and SSL_CERT_FILE cannot influence the verdict.

VERIFY_OK = 0
VERIFY_POLICY_FAILURE = 1
VERIFY_NETWORK_FAILURE = 2
_CONNECT_RESPONSE_LIMIT = 16384
_UNRELATED_CA_NAME = "agy-verify-unrelated"
_UNRELATED_CA_KEY_SIZE = 2048


class ProxyConnectError(OSError):
    """The proxy did not open the requested CONNECT tunnel."""


class ProbeResult:
    def __init__(self, check, host, trust, expected, outcome, detail):
        self.check = check
        self.host = host
        self.trust = trust
        self.expected = expected  # "trusted" or "rejected"
        self.outcome = outcome    # "trusted", "rejected" or "network"
        self.detail = detail

    @property
    def status(self):
        if self.outcome == "network":
            return "NETWORK"
        return "PASS" if self.outcome == self.expected else "FAIL"

    def line(self):
        expectation = "trusted" if self.expected == "trusted" else "certificate rejected"
        return "[%s] %-7s %s via %s: expected %s; %s" % (
            self.check, self.status, self.host, self.trust, expectation, self.detail)


class VerifyReport:
    def __init__(self, results, setup_error=None):
        self.results = results
        self.setup_error = setup_error

    def exit_code(self, strict=False):
        if self.setup_error or any(result.status == "FAIL" for result in self.results):
            return VERIFY_POLICY_FAILURE
        if any(result.status == "NETWORK" for result in self.results):
            return VERIFY_POLICY_FAILURE if strict else VERIFY_NETWORK_FAILURE
        return VERIFY_OK


def _remaining(deadline):
    """Seconds left before a time.monotonic() deadline; raise socket.timeout once it passed."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise socket.timeout("verification deadline exceeded")
    return remaining


def _open_tunnel(proxy_port, host, upstream_port, timeout, deadline=None):
    """Open a CONNECT tunnel; every blocking call is bounded by the shared deadline."""
    if deadline is None:
        deadline = time.monotonic() + timeout
    connection = socket.create_connection(("127.0.0.1", proxy_port), timeout=_remaining(deadline))
    try:
        authority = "%s:%d" % (host, upstream_port)
        connection.settimeout(_remaining(deadline))
        connection.sendall(("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (authority, authority)).encode("ascii"))
        response = b""
        while b"\r\n\r\n" not in response:
            connection.settimeout(_remaining(deadline))
            chunk = connection.recv(4096)
            if not chunk:
                raise ProxyConnectError("proxy closed the connection during CONNECT")
            response += chunk
            if len(response) > _CONNECT_RESPONSE_LIMIT:
                raise ProxyConnectError("oversized CONNECT response")
        head, _, rest = response.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = status_line.split(None, 2)
        if len(parts) < 2 or parts[1] != "200" or rest:
            raise ProxyConnectError("CONNECT refused: %s" % status_line[:120])
        return connection
    except BaseException:
        connection.close()
        raise


class TrustFileError(Exception):
    """A named trust file cannot be loaded as a certificate store."""


def _trust_context(cafile):
    """Client context that trusts exactly the certificates in cafile, nothing else."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    try:
        context.load_verify_locations(cafile=str(cafile))
    except (ssl.SSLError, OSError) as error:
        raise TrustFileError("cannot load trust file %s: %s: %s"
                             % (cafile, type(error).__name__, error)) from None
    return context


def _probe(proxy_port, host, context, timeout, upstream_port=443, deadline=None):
    """Return the TLS outcome for host through the proxy, verified only by context.

    One probe never runs longer than timeout, nor past the shared deadline.
    """
    probe_deadline = time.monotonic() + timeout
    if deadline is not None:
        probe_deadline = min(probe_deadline, deadline)
    try:
        connection = _open_tunnel(proxy_port, host, upstream_port, timeout, probe_deadline)
    except OSError as error:
        return "network", "%s: %s" % (type(error).__name__, error)
    try:
        # CPython bounds the whole handshake (not each read) by the socket timeout.
        connection.settimeout(_remaining(probe_deadline))
        with context.wrap_socket(connection, server_hostname=host) as tls:
            issuer = dict(item for field in tls.getpeercert().get("issuer", ()) for item in field)
            return "trusted", "trusted (issuer: %s)" % issuer.get("commonName", "?")
    except ssl.SSLCertVerificationError as error:
        return "rejected", "certificate rejected (%s)" % error.verify_message
    except OSError as error:
        return "network", "%s: %s" % (type(error).__name__, error)
    finally:
        connection.close()


def _create_unrelated_ca(directory):
    from mitmproxy.certs import CertStore

    CertStore.create_store(Path(directory), _UNRELATED_CA_NAME, _UNRELATED_CA_KEY_SIZE)
    return Path(directory) / ("%s-ca-cert.pem" % _UNRELATED_CA_NAME)


def _setup_failure(output, message):
    output("[setup] FAIL    " + message)
    return VerifyReport([], message)


def verify_proxy(port, confdir, target_host="www.googleapis.com", passthrough_host="www.google.com",
                 timeout=10.0, output=print, upstream_port=443, total_timeout=None):
    """Probe the five interception/passthrough guarantees through 127.0.0.1:port.

    timeout bounds each probe; total_timeout (if given) bounds the whole run:
    probes that would start after it are reported as network failures.
    """
    deadline = None if total_timeout is None else time.monotonic() + total_timeout
    confdir = Path(confdir)
    proxy_ca = confdir / PROXY_CA_NAME
    bundle = confdir / CA_BUNDLE_NAME
    contexts = {}
    for required in (proxy_ca, bundle):
        try:
            if not required.is_file() or required.stat().st_size == 0:
                return _setup_failure(output, "missing trust file: %s" % required)
            contexts[required.name] = _trust_context(required)
        except TrustFileError as error:
            # A malformed or unreadable file is a setup failure, not a peer verdict.
            return _setup_failure(output, str(error))
        except OSError as error:
            return _setup_failure(output, "cannot read trust file %s: %s" % (required, error))
    unrelated_directory = tempfile.mkdtemp(prefix="agy-verify-ca-")
    try:
        try:
            contexts[_UNRELATED_CA_NAME] = _trust_context(_create_unrelated_ca(unrelated_directory))
        except Exception as error:
            return _setup_failure(output, "cannot create the unrelated test CA: %s" % error)
        plan = (
            ("A", target_host, PROXY_CA_NAME, PROXY_CA_NAME, "trusted"),
            ("B", target_host, _UNRELATED_CA_NAME, "an unrelated CA", "rejected"),
            ("C", passthrough_host, PROXY_CA_NAME, PROXY_CA_NAME, "rejected"),
            ("D", passthrough_host, CA_BUNDLE_NAME, CA_BUNDLE_NAME, "trusted"),
            ("E", target_host, CA_BUNDLE_NAME, CA_BUNDLE_NAME, "trusted"),
        )
        results = []
        for check, host, context_name, trust, expected in plan:
            if deadline is not None and time.monotonic() >= deadline:
                outcome, detail = "network", "not attempted: the %.1f s total budget ran out" % total_timeout
            else:
                outcome, detail = _probe(port, host, contexts[context_name], timeout, upstream_port, deadline)
            result = ProbeResult(check, host, trust, expected, outcome, detail)
            output(result.line())
            results.append(result)
        return VerifyReport(results)
    finally:
        shutil.rmtree(unrelated_directory, ignore_errors=True)


def _verify_summary(report, strict):
    code = report.exit_code(strict)
    if code == VERIFY_OK:
        return code, "verify-proxy: OK (*.googleapis.com intercepted, other HTTPS passed through untouched)"
    if report.setup_error or any(result.status == "FAIL" for result in report.results):
        return code, "verify-proxy: POLICY FAILURE (interception or trust does not match the expected policy)"
    return code, "verify-proxy: NETWORK FAILURE (proxy or upstream unreachable; interception not confirmed)"


def main():
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="Run the local agy filtering proxy")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--confdir", required=True)
    parser.add_argument("--addon", help="Load a custom mitmproxy script once")
    parser.add_argument("--verify-proxy", action="store_true",
                        help="Check interception and passthrough of a running proxy, then exit")
    parser.add_argument("--target-host", default="www.googleapis.com")
    parser.add_argument("--passthrough-host", default="www.google.com")
    parser.add_argument("--timeout", type=float, default=10.0,
                        help="Seconds allowed for each of the five probes")
    parser.add_argument("--total-timeout", type=float, default=30.0,
                        help="Wall-clock seconds allowed for the whole --verify-proxy run")
    parser.add_argument("--strict", action="store_true",
                        help="Treat network failures as failures (exit 1 instead of 2)")
    arguments = parser.parse_args()
    if not 1 <= arguments.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if arguments.verify_proxy:
        if not _is_target_host(arguments.target_host):
            parser.error("--target-host must be a *.googleapis.com host")
        if _is_target_host(arguments.passthrough_host):
            parser.error("--passthrough-host must not be a *.googleapis.com host")
        if not arguments.timeout > 0 or not arguments.total_timeout > 0:
            parser.error("--timeout and --total-timeout must be positive")
        report = verify_proxy(arguments.port, Path(arguments.confdir).resolve(),
                              arguments.target_host, arguments.passthrough_host,
                              arguments.timeout, output=lambda line: print(line, flush=True),
                              total_timeout=arguments.total_timeout)
        code, summary = _verify_summary(report, arguments.strict)
        print(summary, flush=True)
        return code
    if LOG == "@@" + "LOG@@" or VERBOSE_FLAG == "@@" + "VERBOSE_FLAG@@":
        parser.error("run the installed addon.py after template substitution")
    try:
        asyncio.run(run_proxy(arguments.port, str(Path(arguments.confdir).resolve()), arguments.addon))
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
