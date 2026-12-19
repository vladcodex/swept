# Swept

<img src="assets/swept-logo.png" alt="Swept" width="96" align="right">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#requirements)
[![Version](https://img.shields.io/github/v/release/vladcodex/swept?label=version&color=brightgreen)](https://github.com/vladcodex/swept/releases/latest)
[![UI](https://img.shields.io/badge/UI-EN%20%2F%20RU-lightgrey.svg)](#interface-languages)
[![tests](https://github.com/vladcodex/swept/actions/workflows/tests.yml/badge.svg)](https://github.com/vladcodex/swept/actions/workflows/tests.yml)

**One window to clean, install and tune Windows 10/11 — safely.**

Free and open source, with a dark interface available in **two languages — English and Russian**
(the switch sits in the window header and the choice is remembered between runs):

- 🧹 **Clean** — temp files, browser caches, Windows Update cache, Recycle Bin, logs, dumps and
  game-launcher junk. Analyze first, delete only what you confirm.
- 📦 **Install** — game launchers, browsers, chat apps, office, media, archivers and utilities
  (24 programs), fetched straight from the vendor's own HTTPS CDN, verified by signature or pinned
  hash, installed silently from an isolated folder.
- ⚡ **Optimize** — 19 safe Windows tweaks (telemetry, power plan, background apps, Game DVR,
  widgets, debloat, and official Windows 11 25H2/26H2 policies: AI off, Paint AI, ads, web-free
  search, Start widgets, Delivery Optimization, reserved storage) applied after a system restore
  point where System Protection is enabled — if it is not, the log says why before anything is
  changed — plus a "why is it slow" audit that names the causes with real numbers and measures the
  effect of every change.
- ↩ **Roll back** — every value Swept changes is journalled with its previous state *before* the
  write, so a tweak can be undone on its own instead of rolling the whole machine back; the same
  window lists Windows restore points and can restore to one.
- ⏰ **Schedule** — quiet automatic cleanup: daily or weekly at a chosen time, dry run first,
  a restore point before deletion, and an optional Windows Task Scheduler task that runs Swept
  in the background even when the app is closed.

It also lives in the notification area: the tray icon shows the free space on the system drive and
offers "open", "clean `%TEMP%` and the Recycle Bin" and "quit", while a second launch of the program
brings the already-open window to the front instead of starting a parallel copy.

No telemetry, no bundled offers, no background services — and every deleted file and changed
setting is written to the log. The version chip in the header checks GitHub for a newer release,
but only when you click it: nothing is sent at startup and nothing is downloaded automatically.

**[⬇ Download the latest release](https://github.com/vladcodex/swept/releases/latest)** — either
the portable ZIP (unpack it anywhere and run `Swept.exe`; settings stay in that folder) or the setup
executable (a normal Windows installer with a Start Menu shortcut and a proper uninstaller). What
changed in each version is listed on the releases page.

> **Something went wrong?** [Open an issue](https://github.com/vladcodex/swept/issues/new/choose) —
> there are templates for a crash, for a cleanup that took the wrong file, and for anything you
> want added. The **Log** tab already contains everything needed to reproduce it.

![Swept — Analyze first, delete later](docs/demo.gif)

*Analyze measures and prints every path it would touch. Nothing is deleted until you press Clean.*

![Swept — cleanup tab, English interface](docs/cleanup-en.png)

*Screenshot shows the English interface. The app ships with English and Russian and lets you
switch between them at any time.*

---

## About Swept

**Swept is a single-window maintenance toolkit for Windows 10/11.** Instead of five separate
utilities — a cleaner, a downloader, a tweaker, a scheduler and a log viewer — you get one
portable program with five tabs:

| Tab | What it is for |
|---|---|
| **🧹 Cleanup** | Frees disk space. The category list is built from `winapp2.ini`, so it follows the rule file the community maintains: about a hundred categories on a typical PC — Windows logs and event logs, update leftovers, browser caches, launcher junk — checked by default except the ones that touch passwords, autofill, bookmarks or history. Always analyzes before deleting. Also checks and cleans the WinSxS component store with the official DISM commands. |
| **📦 Install** | A curated catalog of 24 popular programs plus 12 Visual C++ Redistributable packages, fetched from the vendors' own CDNs and verified by signature or pinned hash before anything runs. |
| **⚡ Optimize** | 19 safe Windows tweaks (telemetry, power plan, background apps, Game DVR, debloat, plus Windows 11 25H2/26H2 policies: AI off, Paint AI, ads, web-free search, Start widgets, Delivery Optimization, reserved storage) applied after a restore point where System Protection is on, plus a "why is it slow" audit that names the causes with real numbers and measures the effect. Every change is journalled before it is made, so any item can be undone on its own (`↩`), and the same rollback window lists the Windows restore points. |
| **⏰ Schedule** | Quiet automatic cleanup: daily or weekly, dry run first, restore point before deletion where System Protection is on, optionally driven by a Windows Task Scheduler task that runs Swept headless in the background. |
| **📋 Log** | The full history of every deleted file and changed setting, with reasons for everything that was skipped. |

It also lives in the notification area (free space in the tooltip, quick `%TEMP%` + Recycle Bin
cleanup with a confirmation, open/quit), and starting it twice raises the window that is already
open instead of running a second copy.

**How it works under the hood:**

- Written in **Python** with a **CustomTkinter** dark interface, compiled to a self-contained
  Windows executable — no Python or runtime needs to be installed.
- **Two languages** (English and Russian), switched instantly in the window header and remembered
  between runs, stored per user.
- **Administrator rights are optional**: without them the system-level locations are skipped and
  reported instead of failing silently.
- **Settings live in the registry** (`HKCU\Software\Swept`), with a JSON file as a fallback on
  locked-down systems.
- The scheduled task runs the same executable in a **headless mode** (`Swept.exe --silent-clean`)
  that performs the whole pipeline — restore point, dry run, cleanup — and writes
  `swept_silent_clean.log` next to the binary.
- **A command line that a script can read**: the core module prints JSON on request, writes a report
  (`.json`, `.html` or `.txt` by extension) and returns documented exit codes, so a scheduled task
  can tell "nothing to do" from "some files were refused". See [BUILDING.md](BUILDING.md#command-line).

**Privacy:** no telemetry, no analytics, no bundled offers, no background services. The only
network access is what you start yourself — the HTTPS download from the Install tab, and the update
check you click — and every downloaded byte is verified before it runs.

> **About the SmartScreen warning.** Every build carries an Authenticode signature (`CN=Vladcodex`,
> DigiCert timestamp), but it is a self-signed certificate rather than one chained to a trusted root —
> a commercial certificate costs hundreds of dollars a year and this is a free, open-source project.
> Windows therefore still reports an unknown publisher on first run. The signer is visible under
> *Properties → Digital Signatures*, the full source is public, and the program only ever deletes
> files inside its own whitelisted categories.

---

## Contents

- [About Swept](#about-swept)
- [What it does](#what-it-does)
- [Safety model](#safety-model)
- [Requirements](#requirements)
- [Interface languages](#interface-languages)
- [Limitations](#limitations)
- [Feedback](#feedback)
- [Disclaimer](#disclaimer)
- [Privacy](#privacy)
- [License](#license)

---

## What it does

### 🧹 Cleanup

| Group | Categories |
|---|---|
| Quick cleanup | User temp (`%TEMP%`), system temp (`C:\Windows\Temp`), Windows update cache, `.log` / `.dmp` files, Recycle Bin |
| More places | Explorer thumbnails and icons, font cache, Prefetch, Delivery Optimization cache, GPU shader cache, Office file cache, Discord, Spotify |
| Browser cache | Chrome, Yandex Browser, Edge, Firefox — cache, history, cookies |
| Game launchers | Steam, Epic, Ubisoft Connect, EA App, Battle.net, GOG Galaxy — caches, logs, temp data |

The *More places* group is collapsed into a single line in the window and expands on click, so the
list of categories stays short even as the number of cleanup targets grows.

- **Analyze first, delete later.** The Analyze button only measures; nothing is touched until you press Clean.
- **Scan-only switch.** Even the Clean button can run in simulation mode.
- **Live log** with the full path of every deleted or skipped file.
- Running browsers are detected: you can either skip their data (default) or let Swept close them
  cleanly first — a soft close so tabs and sessions survive, forced only if a process ignores it.

**Component store (WinSxS)** sits at the bottom of the Cleanup tab. This is the one area where
deleting files is not an option: WinSxS is built from hard links to live system components, and
manual removal breaks Windows Update. Swept uses the official DISM commands instead:

| Button | Command | What it does |
|---|---|---|
| Check | `dism /Online /Cleanup-Image /AnalyzeComponentStore` | Measures the store and prints the official verdict |
| Clean WinSxS | `dism /Online /Cleanup-Image /StartComponentCleanup` | Removes superseded update components |

The block answers one question plainly — **cleanup needed: YES / NO** — based on DISM's own
recommendation, and shows the store size, how much cleanup would free, the number of reclaimable
packages and the date of the last cleanup. The **Clean** button stays disabled while DISM says NO.
`/ResetBase` is deliberately not used, so the latest installed update remains uninstallable.
A check takes about a minute; a cleanup takes 5–20 minutes and cannot be interrupted.

### 🧩 Applications

Every program keeps its own junk: a messenger caches images, an editor writes logs, a package
manager stores downloads. The Applications tab lists the programs found on this machine and cleans
only their caches, logs and temporary data — never settings, profiles or documents.

| Built-in rules | What is cleaned |
|---|---|
| Visual Studio Code, Slack, WhatsApp, Signal, Microsoft Teams, Zoom | `Cache`, `Code Cache`, `GPUCache`, `logs` |
| Telegram Desktop | media cache and crash dumps |
| OBS Studio, VLC, qBittorrent, Docker Desktop, Postman | logs, crash dumps, artwork cache |
| Thunderbird, JetBrains IDEs | profile `cache2`, IDE `caches` and `log` |
| npm, pip | package caches and npm debug logs |

- Only programs that are actually installed are shown and checked; **Show undetected** reveals the
  rest. Nothing is scanned until you press Analyze.
- The list has a search box, so a machine with hundreds of rules is still usable.
- Analyze/Clean in the bottom bar work with whatever is checked on this tab; the Cleanup tab keeps
  its own selection.

**The Cleanup list is the rule file.** The tab shows two columns side by side, **System** on the
left and **Applications** on the right, each with its own scroll, so neither list is pushed below
the fold. Both are filled from `winapp2.ini`: Windows sections (`Windows Logs`, `Windows Error
Reporting`, `Windows Notifications`, …) land under System, program rules under Applications.
The controls (scan-only switch, freed space, progress, the largest categories) sit in a strip
under the two columns.
Nothing is parsed while the window opens — the blocks read the file in the background right after
the first frame, so a two-megabyte rule file never delays startup; until it is read the heading
carries no count. Only rules that produced a safe job are listed: categories whose paths all point
into protected locations are shown greyed out as “protected paths only”, and rules for programs
that are not installed stay behind **Show undetected**. **Safe only** is the initial preset: the
built-in Swept categories, community cache/log/temp rules and registry rules that only clear MRU,
recent-file lists, telemetry or caches — with a mandatory `.reg` backup. No browser data, no
personal folders, no application settings, nothing under `System32` or `WinSxS`. Everything else
stays visible but unchecked; **Select detected** and **Select all** are separate explicit choices. Entries that touch credentials, autofill, bookmarks, cookies or history
never start checked even if explicitly enabled in the file. A checkbox is shared with the
Applications tab: one selection, two views.

A section with nothing to show does not render an empty block: it collapses to a single line that
says why — no rule file found, no Windows sections in it, or nothing suitable on this PC — and the
block with its heading appears only once there is at least one row. When rules exist but none of
them is installed here, the **Show undetected** switch stays available, because that is the only
way to reveal them.

The built-in 22 categories still exist in the engine and remain what the **Schedule** tab and the
headless `--silent-clean` run use.

**winapp2.ini support.** The de-facto standard file of community cleanup rules is picked up
automatically — put `winapp2.ini` next to the executable, in `%LOCALAPPDATA%\Swept\`,
`%APPDATA%\Swept\`, `%ProgramData%\Swept\`, or in `%ProgramFiles%\CCleaner\` where CCleaner users
already keep it. The button **Choose winapp2.ini…** points Swept at any file and remembers the path.

A **filtered copy** of the community database ships inside the program as
`assets/rules/winapp2_safe_all.ini` (sections with `Warning=` and credential or autofill paths are
removed), so the Cleanup tab works out of the box. It is a separate data work under
**CC BY-SA 4.0** (attribution + share-alike, see `NOTICE`), not part of the MIT-licensed code. The
full database is maintained by the community at
[github.com/MoscaDotTo/Winapp2](https://github.com/MoscaDotTo/Winapp2). A user copy (`winapp2.ini`
next to the executable or in `%LOCALAPPDATA%\Swept\`) takes priority over the bundled file; when it
is older than the bundled one, the bundled one wins. **Settings → Rule library** has an **Update
library** button that downloads the current `Winapp2.ini` from the community repository, verifies
that it really is a rule file, and asks whether to restart so the new rules are applied in full; the
**↺ Built-in** button returns to the bundled copy.

| Supported | Not supported |
|---|---|
| `FileKey` with `RECURSE`, `REMOVESELF`, several masks via `;`, masks inside the path (`…\Profiles\*\cache2`) | `ExecCmd`, `LangRef` — not needed for cleanup |
| `ExcludeKey` (`FILE`, `PATH`, mask inside a folder) | Registry roots other than `HKCU` / `HKLM` / `HKU\SID`, system branches and short paths — rejected before use |
| `DetectFile` / `Detect` / `DetectOS` and a whitelisted `SpecialDetect` for "is this installed"; `Default=True` enables an entry initially, absence of `Default=` means unchecked | `Warning=` sections are filtered out |
| A trailing `*` in a section name is only a visual Winapp2 marker ("no programmatic effect") — it no longer hides or rejects a rule | |
| `RegKey`: a bare key rule removes only that key; `|RECURSE` clears subkeys with depth-capped, individually re-checked recursion; `|REMOVESELF` also removes the key itself; `|ValueName` deletes one value | |

Rules from a third-party file are untrusted input, so each one passes the same checks as the
built-in categories before it is even offered: a rule pointing at a drive root, `Windows`,
`Program Files`, `ProgramData` or a personal folder is dropped and counted in
"Unsafe rules skipped". The counter is shown in the tab — silently ignoring a rule would be worse
than saying so.

**Registry rules** are handled separately, because deleting from the registry cannot be undone by
an undelete: only `HKCU` and `HKLM` are accepted (the latter requires administrator rights),
system and startup branches are denied together with their subkeys, wildcards and paths that are
too short are refused, and subkey/value enumeration is bounded. Before any deletion the old
value or key content is written to a `registry-backup-YYYYMMDD-HHMMSS.jsonl` file next to the
program in portable mode, otherwise in `%LOCALAPPDATA%\Swept\` — the path is printed in the
Operations log. **Scan only** prepares that same backup file but never writes to the registry.
Rules denied at runtime are counted as skipped rather than silently dropped.

### 📦 Install

No `winget`, no package manager, no bundled downloader — the Install tab fetches each installer
directly from the vendor's own CDN over HTTPS. Seven sets, 24 programs:

| Set | Programs |
|---|---|
| Game launchers | Steam, Epic Games Launcher, EA App, Ubisoft Connect, GOG Galaxy |
| Browsers | Google Chrome, Mozilla Firefox, Yandex Browser, Opera |
| Chat and calls | Telegram, Discord, Zoom, Slack |
| Office | ONLYOFFICE, LibreOffice, SumatraPDF |
| Media | VLC, K-Lite Codec Pack Basic, Spotify |
| Archivers | 7-Zip, WinRAR |
| Utilities | Everything, Notepad++, Microsoft PowerToys |

Plus the **Visual C++ Redistributable** packages 2005–2022 (x64 and x86), installed in sequence.

- The **Choose** button opens a set as a list with checkboxes, so you install exactly what you
  need. Every entry is also reachable by typing its name in the search box.
- **Every download is verified before it runs.** The URL is pinned in the code and the TLS chain
  must be valid. Then the file must either carry a valid Authenticode signature from the expected
  publisher (`Google LLC`, `Mozilla`, `Yandex`, `Opera Norway`, `Ascensio System`, `Spotify AB`,
  `Telegram`, `Discord`, `Zoom`, `Slack`, `VideoLAN`, `win.rar GmbH`, `Krzysztof Kowalczyk`,
  `voidtools`, `NOTEPAD++`, `Document Foundation`, `Microsoft`, `Valve`, `Epic Games`,
  `Electronic Arts`, `Ubisoft`, `GOG`) **or**, for vendors who do not sign their installers at all,
  its SHA-256 must match the hash pinned in the catalog. A failed file is deleted and the install
  refused; an entry with neither a publisher nor a hash is rejected outright.
- **7-Zip and K-Lite are the hash-pinned pair.** Both ship genuinely unsigned installers
  (`NotSigned` under `WinVerifyTrust` *and* `Get-AuthenticodeSignature`), and that check is never
  bypassed. Their URLs are version-specific, so the bytes are fixed and the hash binds exactly the
  artifact that was reviewed — a tighter guarantee than a name in a certificate.
- The installer executes from `%ProgramData%\SweptSecureTemp`, a folder whose ACL allows only
  `SYSTEM` and `Administrators`, and is wiped in a `finally` block whatever the outcome.

**Deliberately missing:** a program is listed only if it can actually be fetched and verified.
**NanaZip** is a `.msixbundle` installed through `Add-AppxPackage` rather than an exe;
**qBittorrent** lives on SourceForge, which answers 403 to a programmatic request;
**Foxit Reader** and **Adobe Acrobat Reader** have no direct file link, only a form page.

### ⚡ Optimize

Nineteen safe tweaks in three groups:

- **Basic settings** — telemetry, advertising ID and suggestions, high-performance power plan, hibernation, background apps, Game DVR, startup delay, visual effects.
- **Full debloat** — built-in promo/game apps (Weather, News, Maps, Skype, Solitaire, Candy Crush…), taskbar widgets and Copilot, web search suggestions, Windows Error Reporting.
- **Windows 11 25H2 / 26H2** (shown on build 26200 and newer) — Windows AI policies (Recall, Click to Do, Settings agent), Paint AI (Cocreator, Generative Fill, Image Creator), Microsoft ads and recommendations (Cloud Content), search without web, cloud, location and suggestions, Start without the Recommended section and with widgets off, Delivery Optimization without P2P sharing, and reserved storage freed with the official DISM command. Each item is a documented Microsoft policy (`WindowsAI`, `Paint`, `CloudContent`, `Windows Search`, `Explorer`, `Dsh`, `DeliveryOptimization`, `NewsAndInterests`) or a stock `powercfg`/DISM call, and every change is journalled for one-click undo like the rest.

Every item states what it changes and whether it needs administrator rights. While the run is
going, the **Progress** panel marks each item live: `⏳` being applied now (with a "3 of 8" counter
and the item name), `✔` done, `⛔` skipped or unavailable — with the reason written right into the
row — and `⚠` failed.

**The audit card** above the list measures the machine and answers a different question — not
"what can I change" but "what slows it down right now": enabled startup programs, free space on
the system drive, RAM in use, the disk type (SSD or HDD), the active power plan and the Windows
settings from the list below. Every cause carries a concrete number — *14 startup programs*,
*12.00 GB free (2%)*, *6 GB of RAM* — so the score can be checked instead of trusted, and a
single button ticks exactly the tweaks that fix what was found. Nothing is applied silently.

After a run the machine is measured again and the card reports the real effect:
*was 41 → now 78 (+37)*. That is the difference between a promise and a measurement.

**Restore point** (`🛡`) — before applying anything, Swept creates a Windows system restore point
(PowerShell `Checkpoint-Computer`), so you can always roll back through *Control Panel → Recovery*.
The same button creates one at any time without applying optimizations. Built-in apps removed by
the debloat step cannot be restored automatically — the app says so and points to Microsoft Store.

**Roll back** (`↩`) — a second, much narrower layer. Before each registry write and each `powercfg`
call, Swept records what the value was: whether it existed, its type and its data. Undo is therefore
not a guess about "what the default should be" but an exact restore of what stood there before.
Two consequences worth knowing:

- Every tweak card gets its own small `↩` button once it has been applied — you can revert one
  setting without touching the rest.
- Re-applying a tweak never overwrites its original snapshot, so undo always returns the machine to
  the state it had before Swept first touched it, not to a half-applied state.

The same window lists the **Windows restore points** with their date, description and number, and
can restore to any of them — that is the wider net: it rolls back drivers, updates and other
programs too, and it reboots the computer. Reading the list requires administrator rights; the app
says so instead of showing an empty list as if there were no points. Values that could not be read
before the change (for example a key protected by the system) are marked as unrestorable rather than
being guessed at, and settings removed by the debloat step are honestly listed as not reversible.

### ⏰ Schedule

Quiet automatic cleanup with no user interaction:

- **Daily or weekly**, at a chosen time (and weekday) — over only the categories you tick.
- **Dry run first.** The scheduled run starts in simulation mode, logs what it would delete,
  and only then performs the real cleanup.
- **Restore point** is created before anything is deleted — the same safety net as Optimize.
- Two ways to run it: an in-app timer while Swept is open, or a **Windows Task Scheduler task**
  registered right from the tab (`schtasks`, administrator rights) that launches Swept headless
  in the background — no window, no interaction. The task is removed from the same tab.
- **Run now** lets you test the whole pipeline manually before trusting it to the schedule.

---

## Safety model

Swept is built around the assumption that a cleaner must never be able to eat your system:

1. **Whitelist first.** A file is deleted only if it is inside a folder produced by the category's
   own job list — never by a free-form path.
2. **Hard blacklist.** `System32`, `WinSxS`, `Fonts`, `servicing`, `Program Files`, the Recycle Bin
   folder itself and similar locations are never entered. Narrow exceptions exist for
   `System32\LogFiles`, `winevt\Logs` and specific Steam cache folders.
3. **Protected files.** `pagefile.sys`, `hiberfil.sys`, `bootmgr`, `ntuser.dat`, `bcd` and friends
   are refused by name.
4. **Dry run by default in the CLI**, one explicit confirmation in the GUI before real deletion.
5. **Errors never stop the run** — a locked file is counted as "skipped", not as a crash.
6. **No network access on its own.** Two things can reach the network, both started by you: the
   HTTPS downloads from the Install tab, and the single GitHub API request the update chip makes
   when you click it. Nothing is sent at startup, and no data is collected of any kind. The update
   request accepts HTTPS only, refuses a redirect to plain HTTP, reads at most 256 KB, and opens the
   returned link only if it is `https` on `github.com` — a tampered answer can make the program say
   "no update", never run something.
7. **Links are never followed.** Junctions, symlinks and other reparse points are skipped during
   scanning and refused during deletion. A `%TEMP%` junction pointing at `Documents` would otherwise
   turn "clear temporary files" into "delete my documents" — so the real target path is checked
   against the whitelist as well, and personal folders (`Documents`, `Desktop`, `Downloads`,
   `Pictures`, OneDrive…) are refused even when they appear inside an allowed root, or as a single
   file whitelisted by name.
8. **No `PATH` lookups for elevated tools.** The packaged app runs as administrator, so `powercfg`,
   `tasklist`, `msiexec` and `powershell` are resolved to their real files in `%SystemRoot%\System32`
   instead of being taken from `PATH`, where a planted executable would inherit elevation.
9. **No shell string ever reaches the OS.** Every external command is an argument vector with
   `shell=False`: the path and each switch are separate list elements, and the switches come from a
   hardcoded catalog rather than from anything typed by the user. There is no `os.system` and no
   `shell=True` anywhere in the program — the scheduled-task helper included.
10. **Downloaded files are not trusted until they prove themselves.** See the two checks above. The
    handle is opened with `FILE_SHARE_READ` and held across verification and launch, and the hash is
    recomputed from disk under that lock, so the binary cannot be swapped in between (TOCTOU).
11. **The staging folder is not writable by users.** `%ProgramData%\SweptSecureTemp` carries a
    protected DACL with `SYSTEM` and `Administrators` only, inheritance disabled — which also blocks
    DLL hijacking from a normal user session.
12. **WinSxS is never touched by the file deleter.** The component store is on the hard blacklist,
    and it is handled only through `dism.exe` taken from `%SystemRoot%\System32` — the command is an
    argument vector with `shell=False`, `ResetBase` is never passed, and the Clean button is disabled
    unless DISM itself answers "cleanup recommended: Yes".
13. **Nothing is changed before it is recorded.** Each registry write and each `powercfg` call stores
    the previous state first — existence, type and data — so a change can be reversed exactly instead
    of being approximated by "the default". A value that could not be read is marked unrestorable
    rather than guessed at. Restore points are handled only through the built-in cmdlets
    (`Get-ComputerRestorePoint`, `Checkpoint-Computer`, `Restore-Computer`), and a restore point
    number is validated as an integer before it goes anywhere near a command line.
14. **Third-party cleanup rules are treated as hostile input.** `winapp2.ini` is written by
    strangers, so every `FileKey` goes through the same root, blacklist and personal-folder checks
    as the built-in categories before it becomes a job; a rule that fails them is dropped and
    counted, not quietly cleaned. `RegKey` rules go through a separate, stricter gate: only
    `HKCU` and elevated `HKLM`, a deny list for system and startup branches, no wildcards, a
    minimum path depth, bounded enumeration and recursion, and a JSONL backup before every
    deletion. Scan-only mode writes nothing to the registry, and rules denied at runtime are
    counted as skipped in the Operations log rather than hidden.

### How these claims are checked

Most points above are covered by the permanent test suite in `tests/`, not by a promise in this
file: the whitelist, the blacklist, the reparse-point escape, the personal-folder refusal, the
update contract, the rollback journal, the `winapp2.ini` parser and its filters, the `RegKey`
policy, the Windows 11 25H2/26H2 tweaks and every fix from the 2026-12-19 security audit each have
their own tests, and the suite runs on every push in GitHub Actions. The GUI and the installer tab
have no automated tests; `TESTING.md` lists those and the other gaps explicitly rather than
pretending the repository contains them.

```bat
pip install -r requirements-dev.txt
python -m pytest
```

The tests build a temporary fake system — their own `%LOCALAPPDATA%`, `%SystemRoot%` and
`Program Files` — so they never touch the real profile of the machine they run on, and a failing
assertion cannot delete anything outside `tmp_path`. A few of them are written specifically to fail
if a safety check is weakened: the junction-escape test makes the allowed directory resolve into
`System32` and expects the delete path to refuse it, and `tests/test_isolation.py` tries to break
out of the sandbox on purpose to prove the guard holds.

What is covered, what is checked by hand, and what is not covered at all is written down in
[TESTING.md](TESTING.md). The list of gaps there is longer than the list of guarantees above,
and that is deliberate.

---

## Requirements

- Windows 10 or 11
- Nothing else — the release is a self-contained `.exe`, no Python or runtime to install
- Administrator rights are optional: without them `C:\Windows\Temp` and the update cache are
  skipped and reported instead of failing silently. The packaged `.exe` requests elevation through
  its manifest.

## Interface languages

Russian and English, switched from a dropdown in the header — **instantly, without restarting**:
every widget is rebuilt in place. The choice is remembered between runs and stored per user, so it
follows you rather than the folder.

## Limitations

- Registry tweaks are written directly; Windows may re-apply some of them after a feature update.
  Undo restores the value Swept recorded, so it cannot undo a change Windows made afterwards.
- The rollback journal is per user and capped at the 64 most recent items. A value that could not be
  read before the change (a key the system protects) is marked unrestorable instead of being
  guessed at, and built-in apps removed by the debloat step cannot be brought back by undo — only
  from the Microsoft Store.
- Restoring a Windows restore point reboots the computer and discards everything installed or
  changed after that point. Reading the list requires administrator rights, and where System
  Protection is off for the system drive there are no points to show — the window says which of the
  two it is instead of displaying an empty list.
- The tray icon depends on Explorer: if the shell is replaced or the notification area is disabled
  by policy, Swept works exactly as before, just without the icon.
- A restore point is **attempted** before the tweaks and before scheduled deletion, but a failed
  attempt does not stop the run. Where System Protection is turned off for the system drive,
  `Checkpoint-Computer` refuses, Swept writes the reason to the log and carries on. If you depend on
  restore points, check that System Protection is enabled before using the Optimize tab.
- Recent Windows 11 builds (24H2 and later) protect some shell values — for example `TaskbarDa` and
  `AllowNewsAndInterests` — at the OS level: the key ACL grants full control, yet the write is
  refused. Swept reports such an item as **unavailable on this Windows build** instead of calling it
  an error or blaming missing administrator rights.
- The Install tab ships a fixed catalog instead of a searchable repository — the list is curated on
  purpose, so the program can never be pointed at an arbitrary address.
- Installers are fetched from the vendor's own servers, so a program disappears from the tab if the
  vendor moves or withdraws its download link.
- An installer whose vendor rotates its signing certificate is refused until the expected publisher
  is updated — the intended trade-off.
- Silent switches are fixed in the catalog. If a vendor changes one, the installer may show its own
  window instead of running quietly; the installation itself still completes.
- **WinSxS cleanup requires administrator rights** and takes real time: about a minute to check,
  5–20 minutes to clean. It cannot be interrupted once started — closing the window leaves DISM
  working in the background. The verdict is whatever DISM reports for your build; Swept only
  translates and displays it.
- The `.exe` is signed with a self-signed certificate (`CN=Vladcodex`), not one chained to a trusted
  root, so SmartScreen may still warn about an unknown publisher on first run.

## Feedback

Three doors, pick the closest one:

| | Open | Use it when |
|---|---|---|
| 🐞 | [Bug report](https://github.com/vladcodex/swept/issues/new?template=bug_report.md) | It crashed, froze, or a button does nothing |
| 🧹 | [Wrong cleanup](https://github.com/vladcodex/swept/issues/new?template=wrong_cleanup.md) | It deleted a file you needed, or flagged a folder it should have skipped |
| 💡 | [Feature request](https://github.com/vladcodex/swept/issues/new?template=feature_request.md) | You want something added, changed or removed |

Questions and general talk go to [Discussions](https://github.com/vladcodex/swept/discussions), in
**Q&A**, **Ideas** or **General**. Bugs in Issues, everything else in Discussions — that is what
keeps the bug list usable.

What makes a report fixable, in order of usefulness:

1. **The Log tab.** Every deleted or skipped path is written there with a reason. Paste the lines
   around the problem; a screenshot of the window rarely says enough.
2. **Your Windows version** (e.g. Windows 11 24H2, build 26100) and whether Swept ran as
   administrator. Half of the "it does nothing" reports come down to these two lines.
3. **What you did right before it happened** — which tab, which category, Analyze or Clean.

The app never sends anything anywhere, so the log stays on your machine and you decide what to paste.

If what you found is a way to make Swept delete something outside the folder a category produced,
that is a security report and not a bug. Do not open a public issue for it — use the private
advisory form described in [SECURITY.md](SECURITY.md).

---

## Disclaimer

Swept deletes files and changes Windows settings. It is built conservatively and tested, but you
use it at your own risk — keep backups of anything you cannot re-download. The authors take no
responsibility for data loss or system damage.

## Privacy

Swept collects nothing and has no backend. [PRIVACY.md](PRIVACY.md) lists exactly what the program
stores on your machine and the only two cases in which it touches the network — the update check
you trigger and the vendor downloads you request.

## License

[MIT](LICENSE) — free to use, modify and redistribute. The app itself is free, with no paid tier
and no bundled offers.

**Model training and repackaging.** MIT covers using the code; it does not grant permission to use
this repository as a training corpus for machine-learning models. That use is reserved under
[NOTICE](NOTICE), along with the project name and icon. Two honest caveats: the reservation is a
statement of intent and a paper trail, not a technical barrier — nothing in a public repository can
technically stop scraping — and releases published before the notice stay under plain MIT, because
an MIT grant cannot be revoked. The released binaries ship compiled bytecode rather than readable
sources, which raises the cost of repackaging but does not make it impossible.

---

*Building from source, the command line and the project layout live in [BUILDING.md](BUILDING.md).*
