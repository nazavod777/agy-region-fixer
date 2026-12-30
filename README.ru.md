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

> **Обход региональной блокировки Antigravity CLI** — один установщик, который работает на <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux">, <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> и <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> и переживает обновления CLI.

Google режет доступ по стране аккаунта. Локальный MITM-прокси вычищает `ineligibleTiers` из ответа `loadCodeAssist` — CLI видит только `allowedTiers` и пускает пользователя. Запросы к Google **не изменяются**, бинарь `agy` **не патчится**. Перехватывается только `*.googleapis.com`: все остальные HTTPS-соединения проходят через прокси **нетронутыми**.

> [!WARNING]
> Обход регионального ограничения нарушает ToS Google. Используй на свой страх и риск, только со своим аккаунтом и подпиской.

## ✨ Возможности

| Возможность | Что это значит |
|---|---|
| 🧩 **Без патчинга** | `agy` остаётся нетронутым и лежит рядом как `agy.real` |
| ⚡ **Самовосстановление по событиям** | изменения файлов запускают восстановление; резервная проверка — каждые пять минут |
| 🛡️ **Защищённое восстановление** | на Linux снижает привилегии для целей в доступных пользователю каталогах; проверки готовности и блокировка снижают риск гонок |
| 🔒 **Только localhost** | прокси слушает `127.0.0.1`; чистятся только ответы `*.googleapis.com` |
| 🎯 **Точечный перехват** | TLS расшифровывается только для `*.googleapis.com`; весь остальной HTTPS передаётся байт в байт, поэтому TLS-отпечатки программ, запущенных из `agy`, не меняются |
| 🧪 **Межплатформенный CI** | проверки цикла Linux / macOS / Windows: установка → апдейт → heal → удаление |
| 🧹 **Чистое удаление** | `uninstall` возвращает бинарь на место и убирает всё остальное |

## 🎯 Что исправляет

Ровно **одну** вещь — региональное предупреждение, которое Antigravity CLI показывает сразу после запуска:

<div align="center">
<img src="assets/before-after.svg" width="720" alt="До: Eligibility check failed — аккаунт недоступен в вашем регионе. После: agy отвечает как обычно.">
<br><sub>Иллюстрация сообщения и результата, а не буквальный скриншот.</sub>
</div>

> `Eligibility check failed: Your current account is not eligible for Antigravity, because it is not currently available in your location.`

| ✅ Исправляет | ❌ Не исправляет |
|---|---|
| Региональную ошибку **Eligibility Check** выше | Авторизацию — рабочий `agy login` по-прежнему нужен |
| | Подписку, квоты и лимиты запросов |
| | Доступность моделей и любые серверные ограничения аккаунта |
| | Любую другую ошибку — если текст другой, утилита не поможет |

## 🚀 Установка

Сначала установи и залогинь Antigravity CLI (`agy login`), затем:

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
<tr><td width="260"><img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"><br><sub>10/11 · Python 3.12–3.14 с python.org, права администратора не нужны</sub></td><td>

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex (irm https://raw.githubusercontent.com/nazavod777/agy-region-fixer/master/install.ps1)"
```

</td></tr>
</table>

> [!NOTE]
> Однострочники `curl | bash` и `iex (irm …)` тянут `addon.py` с raw.githubusercontent.com. Хочешь сначала проверить код? Склонируй репозиторий и запусти `bash install.sh` / `install.ps1` из его каталога — `addon.py` подхватится рядом. Свой вариант аддона задаётся через `AGY_ADDON_URL=...`.

**Что делает установщик:** ставит mitmproxy в изолированный venv (системный Python не тронут) → поднимает автозапуск прокси (systemd / launchd / HKCU Run) → прячет настоящий бинарь в `agy.real` и ставит shim → включает самовосстановление → прогоняет smoke-тест `agy -p`.

### 📋 Требования

- <img src="assets/c-python.svg" height="20" align="absmiddle" alt="Python"> **3.12, 3.13 или 3.14** (mitmproxy 12.x требует Python >=3.12; эти установщики поддерживают проверенный диапазон 3.12–3.14). На Linux/macOS `install.sh` требует полную сборку с `ctypes`, `ssl` и `zlib` (а на 3.14 — ещё и `compression.zstd`), проверяет все `python3`/`python3.14`/`python3.13`/`python3.12` в `PATH` и пропускает неполные (например, Python, собранный из исходников без `libffi-dev`, или Python 3.14 без `libzstd-dev`); на Windows `install.ps1` проверяет версии `python3`/`python` и работоспособность созданного venv через `mitmdump --version`
- <img src="assets/c-curl.svg" height="20" align="absmiddle" alt="curl">, установленный и залогиненный Antigravity CLI
- 📦 **Любой способ установки `agy`** — установщик ищет его так же, как твоя оболочка (`sudo` прячет `~/.local/bin`, `/snap/bin`, nvm, bun, cargo…):
  - <img src="assets/c-npm.svg" height="20" align="absmiddle" alt="npm"> <img src="assets/c-nodejs.svg" height="20" align="absmiddle" alt="Node.js"> <img src="assets/c-bun.svg" height="20" align="absmiddle" alt="Bun"> <img src="assets/c-homebrew.svg" height="20" align="absmiddle" alt="Homebrew"> <img src="assets/c-cargo.svg" height="20" align="absmiddle" alt="Cargo"> обычный бинарь, ссылка от npm/brew/cargo, `/usr/local/bin/agy` под root → бинарь переносится в `agy.real`, вместо него встаёт shim;
  - <img src="assets/c-snap.svg" height="20" align="absmiddle" alt="Snap"> <img src="assets/c-nix.svg" height="20" align="absmiddle" alt="Nix"> **snap, Nix** (лаунчер, который нельзя трогать) → лаунчер остаётся как есть, а обёртка ставится раньше него в твоём `PATH` (`~/.local/bin`). Для snap набор корневых сертификатов (`ca-bundle.pem`) копируется в `~/snap/<имя>/common/agy-region-fixer`, где приложение под ограничениями может его прочитать.
- <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> **Один установщик Windows для всех поддерживаемых форматов:** `install.ps1` определяет обычный EXE, npm `.cmd`/`.ps1`, алиас WindowsApps или shim Scoop. Настоящая обёртка `agy.exe` собирается встроенным компилятором .NET Framework. Обычный бинарь сохраняется как `agy.real.exe`; управляемые лаунчеры сохраняют имена и файлы, а обёртка помещается в `%USERPROFILE%\.agy-region-fixer\bin`. Старые установки с `agy.cmd` мигрируют автоматически.
- <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> systemd и `runuser` или `setpriv` (оба из `util-linux`, есть везде)

## ⚙️ Как это работает

```mermaid
flowchart LR
    U([👤 agy]) --> S{{"🪄 shim"}}
    S -- "прокси жив" --> E["🔐 SSL_CERT_FILE=ca-bundle.pem<br/>+ HTTPS_PROXY"]
    S -- "прокси не отвечает" --> R
    E --> R["📦 agy.real"]
    R --> P["🛰️ mitmproxy 127.0.0.1:PORT<br/>+ addon.py"]
    P -- "MITM: ineligibleTiers → []" --> G[("☁️ *.googleapis.com")]
    P -- "TLS насквозь, без изменений" --> O[("🌐 остальные HTTPS-хосты")]
```

- `agy` → shim → если прокси жив и `ca-bundle.pem` доступен для чтения, выставляет `SSL_CERT_FILE=ca-bundle.pem` и `HTTPS_PROXY=127.0.0.1:PORT` → настоящий бинарь `agy.real`; `NO_PROXY` не трогается
- прокси расшифровывает TLS, только когда и хост в `CONNECT`, и имя в TLS SNI указывают на один и тот же хост `*.googleapis.com`; в любой другой туннель уходят исходные байты клиента, и клиент получает настоящий сертификат удалённого сервера
- для `*.googleapis.com` SSE (`streamGenerateContent?alt=sse`), методы `:stream*`, `alt=sse`/`alt=media`, gRPC/Connect и прочие не-JSON-ответы, а также ответы с `Content-Length` больше 2 МиБ передаются потоком сразу без буферизации; прочие JSON-ответы неизвестного размера переходят в потоковый режим после превышения 2 МиБ, а меньшие обычные JSON-ответы вроде `loadCodeAssist` по-прежнему буферизуются, проверяются и чистятся
- `ca-bundle.pem` = публичные корневые сертификаты из `certifi` + локальный CA прокси (без его закрытого ключа). Многие клиенты считают `SSL_CERT_FILE` *всем* своим хранилищем доверия, поэтому набор позволяет проверить и хосты Google API (локальный CA), и сайты, идущие насквозь (публичные корни). Прокси пересобирает его при каждом запуске; `mitmproxy-ca-cert.pem` остаётся как есть
- если прокси не запущен или набора нет — shim просто зовёт `agy` без них: получишь прежнюю ошибку eligibility, но ничего не сломается
- по умолчанию в лог пишутся только факты чистки (`CLEANED …`)

## 🩹 Самовосстановление после апдейтов CLI

После обновления CLI восстановление shim запускается по событиям файловой системы. На всех платформах остаётся резервная проверка каждые пять минут; постоянного опроса файла CLI каждую секунду нет.

| ОС | Событийный триггер | Резервная проверка |
|---|---|---|
| <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> | systemd path-юнит с `PathChanged` | таймер systemd |
| <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> | launchd `WatchPaths` | отдельная задача с `StartInterval` |
| <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> | .NET `FileSystemWatcher`, запускается при установке и входе пользователя | задача планировщика `agy-region-fixer-heal` |

Перед восстановлением серия событий объединяется. Восстановитель ждёт, пока файл перестанет меняться, и проверяет размер (≥ 10 МБ; на Windows ещё и сигнатуру `MZ`). Блокировка, подготовленная копия и проверки отката снижают риск гонок и помогают сохранить предыдущую рабочую копию. Это косвенные признаки готовности: стабильный файл не доказывает, что произвольный установщик закончил обновление.

Если установщик удалил заменяемый файл перед созданием нового, событийный запуск оставляет состояние `Pending`, чтобы не поставить shim в этот промежуток. Если файл так и не появился, ручной запуск или резервная проверка восстановят его из сохранённого бинаря. Управляемые лаунчеры остаются нетронутыми; восстанавливается только обёртка этой утилиты.

На Windows для переноса или переименования вышележащих каталогов, например профиля пользователя, может потребоваться сначала остановить наблюдатель. Резервная проверка каждые пять минут не освобождает открытые дескрипторы каталогов и не разблокирует такой перенос.

Запустить восстановление вручную:

- <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"> `sudo agy-bypass-heal`
- <img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> `bash ~/.agy-region-fixer/heal.sh`
- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> `powershell %USERPROFILE%\.agy-region-fixer\heal.ps1`

## 🔐 Модель безопасности

На Linux heal запускается от root (systemd), а каталог с `agy` обычно принадлежит пользователю. Чтобы пользователь не мог превратить это в запись от root (подложенная ссылка, гонка по временному файлу), действует правило:

- 👤 если пользователь, записанный при установке, может писать в каталог цели, heal работает от его имени (`runuser`/`setpriv`); root может обрабатывать пути, если этому пользователю недоступна запись и в каталог исходного пути, и в каталог цели
- 🚫 если писать в каталог цели может только root, а путь `agy` лежит в каталоге пользователя (например, ссылка на системный файл) — heal **отказывается**, а не выполняет действие от root
- 🔑 подготовленная копия бинаря сохраняет исходных владельца, группу и обычные права доступа; при работе от root сначала применяется `fchown`, затем восстанавливаются права, а файлы с битами `setuid`/`setgid` отклоняются до копирования
- 🧱 `AGY_BYPASS_PREFIX` проверяется: абсолютный путь, не `/` и не `$HOME`, без символов `\ " ' % $`
- 🌐 прокси слушает только `127.0.0.1`, ключи и токены не покидают машину

## 🔧 Настройка

| Переменная | По умолчанию | Назначение | ОС |
|---|---|---|---|
| `AGY_BYPASS_PORT` | автоматически | порт прокси | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"><img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> |
| `AGY_BYPASS_PREFIX` | `/opt/agy-region-fixer` · `~/.agy-region-fixer` | каталог установки | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> |
| `AGY_BYPASS_BIN` | поиск `agy` в `PATH` | путь к бинарю CLI | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> |
| `AGY_ADDON_URL` | raw.githubusercontent.com | откуда брать `addon.py` при pipe-установке | <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"><img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"><img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> |

По умолчанию выбирается случайный свободный порт localhost в диапазоне `49152–65535` и сохраняется в `<каталог установки>/port`. Повторная установка использует этот высокий порт, если он доступен; иначе выбирает другой. `AGY_BYPASS_PORT` явно задаёт порт: если он занят, установка остановится с ошибкой. Фактический адрес выводится на экран и согласованно записывается в настройки прокси и всех обёрток. Ctrl+C прерывает установщик и его временные команды; уже запущенный фоновый прокси работает до запуска uninstall.

```bash
AGY_BYPASS_PORT=8081 bash install.sh          # Linux — с sudo
```
```powershell
$env:AGY_BYPASS_PORT="8081"; powershell -ExecutionPolicy Bypass -File install.ps1
```

## 🧹 Удаление

- <img src="assets/i-linux.svg" height="20" align="absmiddle" alt="Linux"> `sudo /opt/agy-region-fixer/uninstall.sh`
- <img src="assets/i-macos.svg" height="20" align="absmiddle" alt="macOS"> `bash ~/.agy-region-fixer/uninstall.sh`
- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> `powershell -ExecutionPolicy Bypass -File %USERPROFILE%\.agy-region-fixer\uninstall.ps1`

Убирает прокси, задачи и shim; бинарь `agy` возвращается на место — даже если после прерванного апдейта он остался только как `agy.real`.

## 🩺 Диагностика

| ОС | Лог прокси | Журнал сервиса |
|---|---|---|
| <img src="assets/c-linux.svg" height="20" align="absmiddle" alt="Linux"> | `/opt/agy-region-fixer/mitm.log` | `journalctl -u agy-region-fixer -e` |
| <img src="assets/c-macos.svg" height="20" align="absmiddle" alt="macOS"> | `~/.agy-region-fixer/mitm.log` | `~/.agy-region-fixer/launchd.err` |
| <img src="assets/c-windows.svg" height="20" align="absmiddle" alt="Windows"> | `%USERPROFILE%\.agy-region-fixer\mitm.log` | `…\mitm-stdout.log` |

🔎 **Подробный режим:** полный лог всех URL включается файлом `verbose.flag` в каталоге установки (`touch /opt/agy-region-fixer/verbose.flag`; на Windows — создай файл в `%USERPROFILE%\.agy-region-fixer`). Перезапускать прокси не нужно — флаг проверяется на каждый запрос; удалишь файл — режим выключится.

🔬 В подробном режиме аддон пишет ещё и **форму** каждого JSON-ответа Google (`SHAPE <метод> <url> <статус> -> {поле: тип}`): только имена и типы полей, значений нет (кроме перечислений вроде `reasonCode` и `tierId`). Если после установки предупреждение осталось, по этим строкам видно, изменилось ли API — приложи `SHAPE` к issue. Потоковые ответы не разбираются и пишутся как `<streamed, content-type>` (без query-параметров).

Прокси запускает `addon.py` напрямую через Python из venv (`python -I addon.py --port PORT --confdir CA_DIR`) и однократно регистрирует обработчики фильтрации. Автоматическая перезагрузка скриптов mitmdump и ежесекундная проверка файла аддона не используются. Изменения `addon.py` вступают в силу после перезапуска прокси; повторный запуск установщика восстановит файлы и перезапустит его. Свой файл из `AGY_ADDON_URL` по-прежнему может содержать только обработчики mitmproxy: он сохраняется как `custom-addon.py`, а стандартный код запуска однократно загружает его через `--addon`; перехват только `*.googleapis.com` и `ca-bundle.pem` при этом сохраняются. Содержимое остального HTTPS остаётся зашифрованным (сырой TCP-туннель), поэтому HTTP-обработчики запросов и ответов получают в расшифрованном виде только HTTPS-трафик `*.googleapis.com`; метаданные соединений, например имена хостов из `CONNECT`, обработчикам уровня соединения всё равно видны. Свой аддон выполняется как доверенный Python-код внутри процесса прокси — он не изолирован (не в песочнице). Изменения этого файла тоже требуют перезапуска прокси. Для удаления используй скрипт uninstall.

🧪 **Самопроверка:** установщик запускает её сам; повторить можно в любой момент (Windows: `%USERPROFILE%\.agy-region-fixer\venv\Scripts\python.exe`, macOS: `~/.agy-region-fixer`):

```bash
/opt/agy-region-fixer/venv/bin/python -I /opt/agy-region-fixer/addon.py --verify-proxy --port "$(cat /opt/agy-region-fixer/port)" --confdir /opt/agy-region-fixer/ca
```

Она открывает собственные туннели `CONNECT` и в каждой проверке доверяет ровно одному файлу (без curl, системного хранилища и `NO_PROXY`): **A** `www.googleapis.com` перехватывается и проходит проверку через `mitmproxy-ca-cert.pem`; **B** посторонний CA для него отклоняется; **C** `www.google.com` отклоняется одним `mitmproxy-ca-cert.pem` (доказательство прохода насквозь); **D** `www.google.com` и **E** `www.googleapis.com` проходят проверку через `ca-bundle.pem`. Код `0` — всё в порядке, `1` — политика перехвата неверна, `2` — прокси или интернет недоступны (`--strict` превращает `2` в `1`).

## ⚠️ Ограничения

- <img src="assets/i-windows.svg" height="20" align="absmiddle" alt="Windows"> Если Windows-версия CLI использует лаунчер, после установки открой новый терминал, чтобы обновился пользовательский `PATH`. Программы должны находить установленную обёртку `agy.exe` или запускать её по полному пути; абсолютный запуск исходного управляемого лаунчера обходит её. Системная запись `PATH` может иметь приоритет над пользовательской — проверь, какой `agy` находит приложение.
- 🧬 Если Google сменит формат ответа (переименует поле или уйдёт в бинарный proto) — аддон перестанет чистить; чинится одной строкой в `addon.py`.
- 📌 Если `agy` начнёт certificate pinning (Go-клиенты почти никогда) — способ потребует переработки.
- 🏢 `ca-bundle.pem` содержит публичные корни `certifi` и локальный CA прокси, а не системное хранилище доверия, поэтому корней, которые есть только в системе (корпоративный CA, корпоративная TLS-инспекция), в нём нет. Внутри `agy` клиенты, для которых `SSL_CERT_FILE` — *единственное* хранилище доверия, таким корням не доверяют, и в таких сетях их соединения не пройдут проверку сертификата; клиенты, объединяющие `SSL_CERT_FILE` с другими хранилищами, могут их всё же принять.

## ✅ Статус тестирования

Задания GitHub Actions по ссылкам ниже прошли успешно на текущем коде до обновления этих ссылок в README: полная матрица из трёх ОС проверила Python 3.14 в [запуске 52646384516](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516), а Ubuntu дополнительно проверила Python 3.12 в [запуске 52646388498](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646388498) ([задание 162920607976](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646388498/job/162920607976)).

| <img src="assets/c-ubuntu.svg" height="20" align="absmiddle" alt="ubuntu-latest"> | <img src="assets/c-macos-latest.svg" height="20" align="absmiddle" alt="macos-latest"> | <img src="assets/c-windows-latest.svg" height="20" align="absmiddle" alt="windows-latest"> |
|:---:|:---:|:---:|
| [✅ systemd](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928464852) | [✅ launchd](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928414588) | [✅ HKCU Run + schtasks](https://github.com/nazavod777/agy-region-fixer/actions/runs/52646384516/job/162928417392) |

Проверки используют тестовую имитацию CLI и охватывают выбор интерпретатора Python и проверку версии venv, прокси, `ca-bundle.pem`, `addon.py --verify-proxy --strict` (все пять проверок A–E: перехват `*.googleapis.com`, отказ чужого CA, сквозной TLS-туннель для остальных доменов и доверие объединённому бандлу), офлайн-регрессии с реальным TLS (включая потоковую передачу HTTP/1.1 и HTTP/2), автоматическое восстановление по событиям, сценарии наблюдателя и удаление. Настоящий `agy login` и реальные запросы CLI к API Google в CI не проверяются. Windows работает с правами администратора и отключённым контролем учётных записей (UAC), поэтому планировщик задач под обычной учётной записью и настоящий AppExecAlias остаются непроверенными.

Прежняя живая проверка Linux с настоящим CLI и моделью дала `BYPASS_OK`; это исторический результат, а не новая проверка этой версии.

## 🗂️ Структура

```
agy-region-fixer/
├── install.sh      # 🐧🍎 установщик Linux / macOS (+ генерирует heal.sh, uninstall.sh)
├── install.ps1     # 🪟 установщик Windows
├── addon.py        # 🧩 аддон mitmproxy — единственный источник логики чистки
├── assets/         # 🎨 SVG для README
└── .github/workflows/cross-platform-test.yml
```

## 🤝 Авторство

| Роль | Кто |
|---|---|
| 👤 **Автор и мейнтейнер** | [**nazavod777**](https://github.com/nazavod777) |
| 🤖 **Инструменты разработки (ИИ)** | <img src="assets/c-claude.svg" height="20" align="absmiddle" alt="Claude Code"> (Anthropic) · <img src="assets/c-hermes.svg" height="20" align="absmiddle" alt="Hermes"> (агентный харнесс) · модели <img src="assets/c-zai.svg" height="20" align="absmiddle" alt="GLM Z.ai"> · <img src="assets/c-t3code.svg" height="20" align="absmiddle" alt="T3 Code"> (терминал) |

ИИ-инструменты использовались как помощники в разработке — спасибо их командам. Решения, ревью и ответственность за код — на авторе.

## 📄 Лицензия

[MIT](LICENSE)

---

<div align="center"><sub>Нравится проект? Поддержи автора ☕</sub></div>

<div align="center">

<a href="https://nazavod.dev"><img src="assets/site.svg" height="28" alt="nazavod.dev"></a> <a href="https://t.me/bio_nazavod"><img src="assets/telegram.svg" height="28" alt="Telegram"></a> <a href="https://github.com/nazavod777"><img src="assets/github.svg" height="28" alt="GitHub"></a> <a href="https://x.com/nazavod777"><img src="assets/x.svg" height="28" alt="X"></a> <a href="https://antidrain.me"><img src="assets/antidrain.svg" height="28" alt="AntiDrain"></a>

<br><br>
<a href="https://nazavod.dev/coffee/"><img src="assets/coffee.svg" width="300" height="54" alt="Buy me a coffee"></a>

</div>
