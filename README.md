<div align="center">

<img src="assets/hero.svg" width="800" alt="Installer runs six steps, then agy replies BYPASS_OK"><br><br>

<img src="assets/b-linux.svg" height="28" alt="Linux"> <img src="assets/b-macos.svg" height="28" alt="macOS"> <img src="assets/b-windows.svg" height="28" alt="Windows"><br>
<img src="assets/b-bash.svg" height="28" alt="Bash"> <img src="assets/b-powershell.svg" height="28" alt="PowerShell"> <img src="assets/b-python.svg" height="28" alt="Python"><br>
<img src="assets/b-mitmproxy.svg" height="28" alt="mitmproxy"> <img src="assets/b-selfheal.svg" height="28" alt="self-healing"> <img src="assets/b-noroot.svg" height="28" alt="heal runs as file owner"> <img src="assets/b-license.svg" height="28" alt="MIT"><br><br>

<a href="README.md">🇬🇧 English</a> · <a href="README.ru.md">🇷🇺 Русский</a> · <a href="README.zh.md">🇨🇳 中文</a>

<br><br>
<a href="https://github.com/nazavod777/agy-region-fixer/actions/workflows/cross-platform-test.yml"><img src="https://github.com/nazavod777/agy-region-fixer/actions/workflows/cross-platform-test.yml/badge.svg" alt="CI"></a>

</div>

# 🌍 agy-region-fixer

> **Antigravity CLI region-block bypass** — one installer for <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux">, <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> and <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> that survives CLI updates.

Google restricts access by the account's country. A local MITM proxy strips `ineligibleTiers` from the `loadCodeAssist` response — the CLI sees only `allowedTiers` and lets you in. Requests to Google are **not modified**, the `agy` binary is **not patched**. Only `*.googleapis.com` is intercepted: every other HTTPS connection passes through the proxy **untouched**.

> [!WARNING]
> Bypassing a regional restriction violates Google's ToS. Use at your own risk, only with your own account and subscription.

## ✨ Features

| Feature | What it means |
|---|---|
| 🧩 **No patching** | `agy` stays untouched and sits next to the shim as `agy.real` |
| ⚡ **Event-triggered self-healing** | file-system events trigger repair; a five-minute fallback remains enabled |
| 🛡️ **Guarded repair** | on Linux it drops privileges for user-writable targets; readiness checks and a lock reduce update races |
| 🔒 **Localhost only** | the proxy listens on `127.0.0.1`; only `*.googleapis.com` responses are cleaned |
| 🎯 **Targeted interception** | TLS is decrypted only for `*.googleapis.com`; all other HTTPS is forwarded byte-for-byte, so the TLS fingerprints of tools started by `agy` stay intact |
| 🧪 **Cross-platform CI** | lifecycle workflow for Linux / macOS / Windows: install → update → heal → uninstall |
| 🧹 **Clean uninstall** | `uninstall` puts the binary back and removes everything else |

## 🎯 What it fixes

Exactly **one** thing — the region warning that Antigravity CLI shows right after start:

<div align="center">
<img src="assets/before-after.svg" width="720" alt="Before: Eligibility check failed because the account is not available in your location. After: agy answers normally.">
<br><sub>Illustration of the message and of the result, not a literal screenshot.</sub>
</div>

> `Eligibility check failed: Your current account is not eligible for Antigravity, because it is not currently available in your location.`

| ✅ Fixes | ❌ Does not fix |
|---|---|
| The region **Eligibility Check** error above | Login — you still need a working `agy login` |
| | Subscription, quota or rate limits |
| | Model availability or any server-side restriction on the account |
| | Any other error — if the message differs, this tool will not help |

## 🚀 Installation

Install and log in to Antigravity CLI first (`agy login`), then:

<table>
<tr><td width="260"><img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"><br><sub>systemd: Ubuntu, Debian, Kali, Fedora, Arch, openSUSE</sub></td><td>

```bash
curl -fsSL https://raw.githubusercontent.com/nazavod777/agy-region-fixer/master/install.sh | sudo bash
```

</td></tr>
<tr><td width="260"><img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"><br><sub>12+, Xcode Command Line Tools</sub></td><td>

```bash
curl -fsSL https://raw.githubusercontent.com/nazavod777/agy-region-fixer/master/install.sh | bash
```

</td></tr>
<tr><td width="260"><img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"><br><sub>10/11 · Python 3.12–3.14 from python.org, no admin rights needed</sub></td><td>

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex (irm https://raw.githubusercontent.com/nazavod777/agy-region-fixer/master/install.ps1)"
```

</td></tr>
</table>

> [!NOTE]
> The `curl | bash` and `iex (irm …)` one-liners fetch `addon.py` from raw.githubusercontent.com. Prefer to review first? Clone the repo and run `bash install.sh` / `install.ps1` from its directory — `addon.py` is picked up next to it. To use your own copy, set `AGY_ADDON_URL=...`.

**What the installer does:** installs mitmproxy into an isolated venv (system Python untouched) → sets up proxy autostart (systemd / launchd / HKCU Run) → moves the real binary to `agy.real` and installs a shim → enables self-healing → runs an `agy -p` smoke test.

### 📋 Requirements

- <img src="assets/c-python.svg" height="20" align="absmiddle" alt="Python"> **3.12, 3.13, or 3.14** (mitmproxy 12.x requires Python >=3.12; these installers support the tested 3.12–3.14 range). On Linux/macOS, `install.sh` requires a complete build with `ctypes`, `ssl`, and `zlib` (plus `compression.zstd` on 3.14), scans every `python3`/`python3.14`/`python3.13`/`python3.12` on `PATH`, and skips incomplete ones (e.g. a self-built Python without `libffi-dev`, or Python 3.14 without `libzstd-dev`); on Windows, `install.ps1` checks `python3`/`python` versions and verifies the built venv with `mitmdump --version`
- <img src="assets/c-curl.svg" height="20" align="absmiddle" alt="curl">, and an installed, logged-in Antigravity CLI
- 📦 **Any way of installing `agy`** — the installer finds it the way your own shell does (`sudo` hides `~/.local/bin`, `/snap/bin`, nvm, bun, cargo…):
  - <img src="assets/c-npm.svg" height="20" align="absmiddle" alt="npm"> <img src="assets/c-nodejs.svg" height="20" align="absmiddle" alt="Node.js"> <img src="assets/c-bun.svg" height="20" align="absmiddle" alt="Bun"> <img src="assets/c-homebrew.svg" height="20" align="absmiddle" alt="Homebrew"> <img src="assets/c-cargo.svg" height="20" align="absmiddle" alt="Cargo"> a plain binary, an npm/brew/cargo link, a root-owned `/usr/local/bin/agy` → the binary is moved to `agy.real` and replaced by the shim;
  - <img src="assets/c-snap.svg" height="20" align="absmiddle" alt="Snap"> <img src="assets/c-nix.svg" height="20" align="absmiddle" alt="Nix"> **snap, Nix** (a launcher that must not be touched) → the launcher stays as is, and a wrapper is placed earlier in your `PATH` (`~/.local/bin`). For a snap the CA bundle (`ca-bundle.pem`) is copied into `~/snap/<name>/common/agy-region-fixer`, where the confined app can read it.
- <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> **One Windows installer for all supported formats:** `install.ps1` detects a plain EXE, npm `.cmd`/`.ps1`, a WindowsApps alias or a Scoop shim. It builds a real `agy.exe` wrapper using the .NET Framework compiler included with Windows. Plain binaries are saved as `agy.real.exe`; managed launchers keep their names and files, with the wrapper in `%USERPROFILE%\.agy-region-fixer\bin`. Old `agy.cmd` installations are migrated automatically.
- <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> systemd plus `runuser` or `setpriv` (both ship in `util-linux`)

## ⚙️ How it works

```mermaid
flowchart LR
    U([👤 agy]) --> S{{"🪄 shim"}}
    S -- "proxy alive" --> E["🔐 SSL_CERT_FILE=ca-bundle.pem<br/>+ HTTPS_PROXY"]
    S -- "proxy not answering" --> R
    E --> R["📦 agy.real"]
    R --> P["🛰️ mitmproxy 127.0.0.1:PORT<br/>+ addon.py"]
    P -- "MITM: ineligibleTiers → []" --> G[("☁️ *.googleapis.com")]
    P -- "TLS passthrough, untouched" --> O[("🌐 other HTTPS hosts")]
```

- `agy` → shim → if the proxy is alive and `ca-bundle.pem` is readable, sets `SSL_CERT_FILE=ca-bundle.pem` and `HTTPS_PROXY=127.0.0.1:PORT` → the real binary `agy.real`; `NO_PROXY` is left as is
- the proxy decrypts TLS only when both the `CONNECT` host and the TLS SNI name the same `*.googleapis.com` host; every other tunnel gets the client's original bytes, and the remote server's own certificate reaches the client
- on `*.googleapis.com`, SSE (`streamGenerateContent?alt=sse`), `:stream*` methods, `alt=sse`/`alt=media`, gRPC/Connect/non-JSON responses, and responses with `Content-Length` above 2 MiB stream immediately without buffering; other JSON responses of unknown length switch to streaming once they exceed 2 MiB, while smaller normal JSON responses such as `loadCodeAssist` remain buffered, inspected, and cleaned
- `ca-bundle.pem` = public roots from `certifi` + the local proxy CA (never its private key). Many clients treat `SSL_CERT_FILE` as their *whole* trust store, so the bundle lets them verify both Google API hosts (local CA) and passed-through sites (public roots). The proxy rebuilds it on every start; `mitmproxy-ca-cert.pem` stays as it is
- if the proxy is down or the bundle is missing, the shim just calls `agy` without them: you get the old eligibility error, but nothing breaks
- by default the log holds only cleaning facts (`CLEANED …`)

## 🩹 Self-healing after CLI updates

File-system events trigger shim repair after a CLI update. A five-minute fallback remains enabled on every platform; no permanent loop polls the CLI file every second.

| OS | Event trigger | Fallback |
|---|---|---|
| <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> | systemd path unit with `PathChanged` | systemd timer |
| <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> | launchd `WatchPaths` | separate `StartInterval` job |
| <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> | .NET `FileSystemWatcher`, started at installation and user logon | scheduled task `agy-region-fixer-heal` |

Events are coalesced before repair. The healer waits for a quiet candidate and checks its size (≥ 10 MB; on Windows also the `MZ` signature). It uses a lock, a staged copy and rollback checks to reduce races and preserve the previous working copy. These checks are a readiness heuristic: a quiet file does not prove that an arbitrary updater has finished.

If an updater deletes an in-place target before creating its replacement, event-triggered repair leaves it `Pending` rather than restoring the shim into that gap. If the target stays missing, a manual run or the five-minute fallback repairs it from the saved binary. Managed launchers remain untouched; only this tool's wrapper is repaired.

On Windows, moving or renaming higher-level directories, such as the user profile, may require stopping the watcher first. The five-minute fallback does not release directory handles or unblock such a move.

Run repair manually:

- <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"> `sudo agy-bypass-heal`
- <img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> `bash ~/.agy-region-fixer/heal.sh`
- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> `powershell %USERPROFILE%\.agy-region-fixer\heal.ps1`

## 🔐 Security model

On Linux heal is started by root (systemd) while the directory holding `agy` usually belongs to the user. So that the user cannot turn this into a root-level write (a planted symlink, a race on a temp file):

- 👤 when the recorded installation owner can write to the target directory, heal runs as that user (`runuser`/`setpriv`); root may handle paths whose entry and target directories are both outside that user’s write access
- 🚫 if only root can write to the target directory while the `agy` path sits in a user-controlled one (e.g. a link to a system file), heal **refuses** instead of acting as root
- 🔑 staged binary copies preserve the original owner, group and ordinary permission bits; a root worker applies `fchown` before restoring the mode, and candidates with `setuid`/`setgid` bits are rejected before copying
- 🧱 `AGY_BYPASS_PREFIX` is validated: absolute path, not `/` or `$HOME`, no `\ " ' % $` characters
- 🌐 the proxy listens on `127.0.0.1` only; keys and tokens never leave the machine

## 🔧 Configuration

| Variable | Default | Purpose | OS |
|---|---|---|---|
| `AGY_BYPASS_PORT` | automatic | proxy port | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"><img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> |
| `AGY_BYPASS_PREFIX` | `/opt/agy-region-fixer` · `~/.agy-region-fixer` | install directory | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> |
| `AGY_BYPASS_BIN` | `agy` found in `PATH` | path to the CLI binary | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> |
| `AGY_ADDON_URL` | raw.githubusercontent.com | where to fetch `addon.py` for a piped install | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"><img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> |

The default is a randomly selected free localhost port in `49152–65535`, saved in `<install directory>/port`. A reinstall reuses that high port when available; otherwise it selects another. `AGY_BYPASS_PORT` explicitly fixes the port and fails if it is occupied. The installer prints the actual address and updates the proxy and all wrappers together. Ctrl+C stops the installer and its temporary commands; an already started background proxy remains until you run uninstall.

```bash
AGY_BYPASS_PORT=8081 bash install.sh          # Linux: with sudo
```
```powershell
$env:AGY_BYPASS_PORT="8081"; powershell -ExecutionPolicy Bypass -File install.ps1
```

## 🧹 Uninstall

- <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"> `sudo /opt/agy-region-fixer/uninstall.sh`
- <img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> `bash ~/.agy-region-fixer/uninstall.sh`
- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> `powershell -ExecutionPolicy Bypass -File %USERPROFILE%\.agy-region-fixer\uninstall.ps1`

Removes the proxy, tasks and shim; the `agy` binary goes back in place — even if an interrupted update left it only as `agy.real`.

## 🩺 Diagnostics

| OS | Proxy log | Service log |
|---|---|---|
| <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> | `/opt/agy-region-fixer/mitm.log` | `journalctl -u agy-region-fixer -e` |
| <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> | `~/.agy-region-fixer/mitm.log` | `~/.agy-region-fixer/launchd.err` |
| <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> | `%USERPROFILE%\.agy-region-fixer\mitm.log` | `…\mitm-stdout.log` |

🔎 **Verbose mode:** logging every URL is switched on with a `verbose.flag` file in the install directory (`touch /opt/agy-region-fixer/verbose.flag`; on Windows create the file in `%USERPROFILE%\.agy-region-fixer`). No proxy restart needed — the flag is checked on every request; delete the file to turn it off.

🔬 In verbose mode the addon also logs the **shape** of every JSON answer from Google (`SHAPE <method> <url> <status> -> {field: type}`): field names and types only, never values (except enumerations such as `reasonCode` and `tierId`). If the warning stays after installing, this is what shows whether the API changed — attach the `SHAPE` lines to an issue. Streamed responses are not parsed and are logged as `<streamed, content-type>` (without query strings).

The proxy runs `addon.py` directly with the venv's Python (`python -I addon.py --port PORT --confdir CA_DIR`), registering the filtering hooks once. It does not use mitmdump's script autoreloader or poll the addon file every second. Changes to `addon.py` take effect after a proxy restart; rerunning the installer restores the files and restarts it. A custom `AGY_ADDON_URL` can still provide a hook-only mitmproxy addon: it is saved as `custom-addon.py` and loaded once by the standard bootstrap through `--addon`; the `*.googleapis.com`-only interception and `ca-bundle.pem` stay active. Other HTTPS contents stay encrypted (a raw TCP passthrough), so its HTTP request/response hooks only receive decrypted `*.googleapis.com` HTTPS traffic; connection metadata such as `CONNECT` host names is still visible to its connection-level hooks. A custom addon runs as trusted Python code inside the proxy process — it is not sandboxed. Changes to that file also require a proxy restart. Use the uninstall script to remove the installation.

🧪 **Self-check:** the installer runs it automatically; repeat it any time (Windows: `%USERPROFILE%\.agy-region-fixer\venv\Scripts\python.exe`, macOS: `~/.agy-region-fixer`):

```bash
/opt/agy-region-fixer/venv/bin/python -I /opt/agy-region-fixer/addon.py --verify-proxy --port "$(cat /opt/agy-region-fixer/port)" --confdir /opt/agy-region-fixer/ca
```

It opens its own `CONNECT` tunnels and trusts exactly one file per check (no curl, OS store or `NO_PROXY` involved): **A** `www.googleapis.com` is intercepted and trusted via `mitmproxy-ca-cert.pem`; **B** an unrelated CA is rejected for it; **C** `www.google.com` is rejected by `mitmproxy-ca-cert.pem` alone (proof of passthrough); **D** `www.google.com` and **E** `www.googleapis.com` are trusted via `ca-bundle.pem`. Exit `0` — all good, `1` — the interception policy is wrong, `2` — the proxy or the internet is unreachable (`--strict` turns `2` into `1`).

## ⚠️ Limitations

- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> For launcher-based Windows installations, open a new terminal after installation to pick up the updated user `PATH`. Programs must resolve the installed `agy.exe` wrapper or launch its full path; an absolute call to the original managed launcher bypasses it. A system `PATH` entry can take precedence over the user `PATH`; check which `agy` your application resolves.
- 🧬 If Google changes the response format (renames the field or moves to binary proto) the addon stops cleaning; fixed with a one-line change in `addon.py`.
- 📌 If `agy` starts certificate pinning (Go clients almost never do) this approach would need rework.
- 🏢 `ca-bundle.pem` holds `certifi`'s public roots plus the local proxy CA — not your OS trust store, so roots that exist only in the OS store (an enterprise CA, corporate TLS inspection) are not in it. Inside `agy`, clients that treat `SSL_CERT_FILE` as their *only* trust store will not trust such roots, and on these networks their connections fail certificate checks; clients that merge `SSL_CERT_FILE` with other trust stores may still accept them.

## ✅ Test status

The native GitHub Actions jobs linked below all passed on the current code before updating these README links: the 3-OS matrix verified Python 3.14 in [run 52646384516](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516), and Ubuntu also verified Python 3.12 in [run 52646388498](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646388498) ([job 162920607976](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646388498/job/162920607976)).

| <img src="assets/c-ubuntu.svg" height="20" align="absmiddle" alt="ubuntu-latest"> | <img src="assets/c-macos-latest.svg" height="20" align="absmiddle" alt="macos-latest"> | <img src="assets/c-windows-latest.svg" height="20" align="absmiddle" alt="windows-latest"> |
|:---:|:---:|:---:|
| [✅ systemd](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928464852) | [✅ launchd](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928414588) | [✅ HKCU Run + schtasks](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928417392) |

The checks use a synthetic CLI and cover Python interpreter selection and venv version checks, the proxy, `ca-bundle.pem`, `addon.py --verify-proxy --strict` (all five checks A–E: `*.googleapis.com` interception, wrong-CA rejection, non-Google TLS passthrough, and combined bundle trust), offline real-TLS regressions (including HTTP/1.1 and HTTP/2 live-streaming regressions), event-triggered automatic repair, watcher scenarios, and uninstall. CI does not test real `agy login` or real CLI requests to Google's API. Windows runs with administrator privileges and UAC disabled, so Task Scheduler under a standard user account and a real AppExecAlias remain unverified.

The earlier live Linux check with the real CLI and model returned `BYPASS_OK`; it is a historical result, not a new check of this revision.

## 🗂️ Layout

```
agy-region-fixer/
├── install.sh      # 🐧🍎 Linux / macOS installer (generates heal.sh, uninstall.sh)
├── install.ps1     # 🪟 Windows installer
├── addon.py        # 🧩 mitmproxy addon — the single source of the cleaning logic
├── assets/         # 🎨 README SVGs
└── .github/workflows/cross-platform-test.yml
```

## 🤝 Credits

| Role | Who |
|---|---|
| 👤 **Author & maintainer** | [**nazavod777**](https://github.com/nazavod777) |
| 🤖 **Built with AI tools** | <img src="assets/c-claude.svg" height="20" align="absmiddle" alt="Claude Code"> (Anthropic) · <img src="assets/c-hermes.svg" height="20" align="absmiddle" alt="Hermes"> (agent harness) · <img src="assets/c-zai.svg" height="20" align="absmiddle" alt="GLM Z.ai"> models · <img src="assets/c-t3code.svg" height="20" align="absmiddle" alt="T3 Code"> (terminal) |

The AI tools above were used as development assistants — thanks to their teams. Design decisions, review and responsibility for the code stay with the author.

## 📄 License

[MIT](LICENSE)

---

<div align="center"><sub>Like the project? Support the author ☕</sub></div>

<div align="center">

<a href="https://nazavod.dev"><img src="assets/site.svg" height="28" alt="nazavod.dev"></a> <a href="https://t.me/bio_nazavod"><img src="assets/telegram.svg" height="28" alt="Telegram"></a> <a href="https://github.com/nazavod777"><img src="assets/github.svg" height="28" alt="GitHub"></a> <a href="https://x.com/nazavod777"><img src="assets/x.svg" height="28" alt="X"></a> <a href="https://antidrain.me"><img src="assets/antidrain.svg" height="28" alt="AntiDrain"></a>

<br><br>
<a href="https://nazavod.dev/coffee/"><img src="assets/coffee.svg" width="300" height="54" alt="Buy me a coffee"></a>

</div>
