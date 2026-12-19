# Testing

This file exists because someone asked a fair question: *what is your test plan?*
Not "is it tested" — every project says that — but what exactly is checked, how, and
what is left unchecked.

The short version: the delete path, the rule parsers, the tweak journal, the CLI, restore-point
parsing and the security-audit regressions are covered by automated tests and run in CI. The GUI,
the installer and the DISM/powercfg calls on a real system are not. That gap is real and it is
listed below rather than hidden.

## How to run the automated part

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
```

585 tests pass in about eighteen seconds; one test skips on the development machine because
its sandbox intercepts `os.rmdir` and moves directories to the Recycle Bin instead of removing
them (the test probes for that and skips; CI runs it normally). CI runs the same suite (plus
`bandit -ll` and `pip-audit -r requirements.txt`) on `windows-latest` with Python 3.12 and 3.13
on every push and pull request (`.github/workflows/tests.yml`).

## What the automated tests cover

| Area | File | What is asserted |
|---|---|---|
| Protected zones | `tests/test_protection.py` | Windows subdirectories, `Program Files`, `ProgramData`, Start Menu, critical files by name (`pagefile.sys`, `ntldr`, `bootmgr`…), service folders on any drive, `$Recycle.Bin`, UNC and device-namespace paths, trailing dots and short 8.3 names |
| Narrow exceptions | `tests/test_protection.py` | `System32\LogFiles`, `winevt\Logs`, Steam cache and `steamapps\downloading` are *allowed*; `steamapps\common` game saves are not |
| Root checks | `tests/test_protection.py` | A drive root, a single-level path, the profile, `%APPDATA%` itself are refused as cleanup roots; a real cache directory is accepted |
| Personal folders | `tests/test_protection.py` | `Documents`, `Desktop`, `Downloads`, OneDrive outside the profile are flagged sensitive; another user's profile is refused |
| Whitelist | `tests/test_whitelist.py` | A path enters the whitelist only through a directory the category produced, or through an explicit file job; `C:\Temp\a` is not inside `C:\Temp\ab`; ADS paths, NUL bytes and device prefixes are refused |
| Junction escape | `tests/test_whitelist.py` | When the allowed directory resolves into `System32`, the delete path refuses the file even though the path looks like it sits inside an allowed folder |
| Delete hot path | `tests/test_clean_opt.py` | Reparse detection from a single `lstat`, read-only files deleted without a redundant `chmod`, lazy retry on access denied, sharing-violation retries, missing-file statuses, dry run, the fast path for many allowed directories, and the string helpers behind the danger checks |
| Sandbox self-test | `tests/test_isolation.py` | Writing, deleting, replacing, `os.open` for write and network connections outside `tmp_path` raise before anything happens; writes inside `tmp_path` still work |
| Settings | `tests/test_settings.py` | File storage, round trip, missing value, broken JSON, and atomic writes with no predictable temporary name |
| Update check | `tests/test_update.py` | The version parser (a date in a release title is not a version), `is_newer`, the URL allowlist, and the contract that `check()` reports every failure as a status instead of raising |
| Version single source | `tests/test_version.py` | `cleaner_version.py`, the GUI title, the update fallback and `installer/setup.iss` all agree on one version number |
| Rollback journal | `tests/test_clean_opt.py`, `tests/test_optimize_2526.py`, `tests/test_security_audit_fixes.py` | A snapshot is taken *before* the write and holds the previous value; a second run never overwrites the original snapshot; undo restores an existing value, deletes one that did not exist, and refuses to guess; only whitelisted tweak targets and value types are accepted from the journal |
| Windows 11 25H2/26H2 tweaks | `tests/test_optimize_2526.py` | The seven new policies (Windows AI, Paint AI, Cloud Content, search, Start/widgets, Delivery Optimization, reserved storage) are gated on build 26200, need administrator rights, write the documented values, and undo restores old values or deletes new ones; reserved storage calls DISM with the right state and handles already-disabled/unknown/denied output |
| `winapp2.ini` engine | `tests/test_apps_rules.py` | Parsing sections and keys, ignoring `ExecCmd`/`SpecialDetect`, broken `RegKey` entries counted, dangerous paths (protected system dirs, drive roots, personal folders, UNC, device prefixes) rejected before scanning, duplicate rules collapsed, credential sections and `Warning=` sections filtered out |
| `RegKey` policy | `tests/test_registry.py` | Rule parsing, `HKCU`/elevated `HKLM`/`HKU\SID` rules, protected system and startup branches denied together with their parents, Swept's own settings protected, `WOW6432Node` not bypassing the deny list, bad rule dicts rejected |
| Registry backups | `tests/test_backup.py` | The `.reg` snapshot and the append-only JSONL journal are written in full, appending never follows a reparse target, nothing touches the file before the first write, no temp files are left behind |
| Safe IO | `tests/test_safeio.py` | The private log directory, the atomic writer (no leftover temp files, failure keeps old content, predictable decoy untouched, reparse target refused), and `open_append` refusing reparse targets, reparse parents and hardlinked files |
| Security audit 2026-12-19 | `tests/test_security_audit_fixes.py` | One regression class per finding: undo journal whitelist (H-1), backup hardlink/reparse and byte-exact rules copy (M-1), absolute `powercfg.exe` path (M-2), rules write-target allowlist (M-3), private directory owner/DACL checks (L-1), handle-based delete (L-2), rules SHA-256 pin |
| Report export | `tests/test_report.py` | CSV/JSON shape, BOM for Excel, CRLF line endings, truncation marker, CSV formula-injection neutralisation, denied-hint texts, no temp files left |
| System tool paths | `tests/test_diagnose.py` | `powershell.exe` and other stock tools resolve to an absolute path inside `System32` and never from `PATH` |
| Schedule values | `tests/test_schedule.py` | Hour, minute and weekday from the registry must be integers in range; anything else falls back to defaults, so nothing injects into the generated PowerShell task script |
| Journal encoding and storage | `tests/test_journal.py` | Bytes and multi-string values round-trip through JSON; a snapshot is written before the first change, a second run never overwrites it, broken JSON is treated as an empty journal, undo restores an old value or deletes a new one and leaves entries it could not restore, power GUIDs are pattern-checked and powercfg/DISM are never really called |
| CLI contract | `tests/test_cli.py` | `--clean` without `--yes` cancels with exit code 4 on EOF, Ctrl-C, an empty answer or an explicit "no", and never starts cleaning; usage errors, version/list and a bad report directory are reported instead of raising |
| Single instance | `tests/test_single_instance.py` | A named mutex is taken and released, a taken mutex returns immediately, a zero timeout checks once, and a bad name never raises |
| Size and progress parsing | `tests/test_parsing.py` | Gigabytes, comma decimals, Cyrillic units, negative values and ranges, DISM progress lines and real output shapes |
| Restore point parsing | `tests/test_restore.py` | JSON object/array/empty and broken output, entries without a sequence number or with an infinite one, integer validation of a point number, "protection disabled" detection and point descriptions |

The tests build a temporary fake system — their own `%LOCALAPPDATA%`, `%SystemRoot%`,
`Program Files` — inside `tmp_path`. The `sandbox_guard` fixture in `tests/conftest.py`
additionally wraps `os.remove`, `os.replace`, `os.rename`, `os.chmod`, `os.open` for write,
`builtins.open` for write and `socket.connect`, so any attempt to change anything outside
`tmp_path` fails the test before the operation runs.

## Does the suite actually catch anything

A green test suite proves nothing on its own, so two parts of it exist specifically to
attack the code:

* **`tests/test_isolation.py`** (9 tests) deliberately tries to write, delete, replace,
  open for write and open a socket outside `tmp_path`. If the guard in `conftest.py`
  stops blocking those calls, this file fails and the rest of the suite can no longer be
  trusted.
* **`tests/test_security_audit_fixes.py`** (35 tests) reproduces each attack from the
  2026-12-19 audit (`docs/security-audit-2026-12-19.md`) in memory or in `tmp_path`: a
  forged journal entry pointing at `HKCR`/`HKCU\Run`, a hardlinked backup target, a
  rule-import destination outside the allowed roots, a private directory owned by a
  foreign SID, a delete path swapped after opening. The fixes were written until these
  tests passed; before the fixes the same scenarios were confirmed as working attacks in
  isolated PoCs.

## What is checked by hand before a release

Not automated. This is the part the author runs on a real machine, and it is the weakest
part of the process — there is one person and no second pair of eyes.

1. Build with `python build.py`, run the packaged binary, not the source.
2. Analyze on a fresh Windows 11 VM, then compare the file count and size in the log
   against `%TEMP%` and `%LOCALAPPDATA%` measured in Explorer.
3. Run a full clean on that VM with a snapshot taken beforehand. Restore the snapshot and
   confirm the profile is intact.
4. Create a junction inside a temp folder pointing at `Documents`, run cleanup, confirm
   the junction is skipped and the documents are still there.
5. Install and uninstall through the installer; confirm the registry key is removed and
   no files are left in `Program Files`.
6. Check the signature: `Get-AuthenticodeSignature` on both the binary and the installer,
   and confirm the timestamp is present.
7. Run the portable build with `swept.portable` next to the exe and confirm nothing is
   written to the registry.
8. Verify the published SHA-256 against the downloaded file.
9. Apply a tweak, press `↩` on its card and confirm the previous value is back in `regedit`
   (or `python cleaner_optimize.py --journal` before and after). On a Windows 11 25H2/26H2
   machine, apply the new group and confirm the policies appear under `HKLM\SOFTWARE\Policies`
   and that reserved storage returns after undo.
10. Hide the window to the tray, double-click the icon, confirm it returns; start the exe a
    second time and confirm the second copy raises the first window instead of opening.

## What is not covered at all

Stated plainly, because this is the list that matters:

* **The GUI.** No tests. Threading between the scan worker and the widget updates is
  verified by using the program, not by assertions.
* **Real registry writes and deletions.** `tests/test_registry.py` and
  `tests/test_optimize_2526.py` check parsing and policy against in-memory fakes; no test
  deletes a real registry key or applies a real tweak.
* **An actual system restore.** `tests/test_restore.py` checks the JSON parsing, sequence
  validation, protection marker and refusal paths, but no test creates a real restore point or
  calls `Restore-Computer`: that reboots the machine.
* **The tray icon.** `cleaner_tray.py` has no automated tests: it is a `ctypes` wrapper
  around `Shell_NotifyIcon`, and checking it means looking at the notification area —
  clicking the menu, hiding the window, restarting Explorer. Done by hand, per release.
* **The rollback window.** The journal itself is tested, but the dialog that drives it
  (list, per-item undo, restore point list, restore) is checked by using it.
* **The installer tab.** Downloading from vendor CDNs, signature and hash verification,
  silent-install argument vectors — checked by installing the programs, not by tests.
* **The DISM and `powercfg` wrappers.** The argument vectors are built with `shell=False`
  and `ResetBase` is never passed, and the new tweaks are tested against stubbed
  `_run`/`winreg`; nothing runs a real DISM or `powercfg` call in the suite.
* **The 19 tweaks on a real system.** Each is applied on a VM and reverted by hand.
* **Elevation.** Whether the app behaves correctly when UAC is declined is checked
  manually and only on one machine.
* **Windows 10.** Development and testing happen on Windows 11. Windows 10 is supported
  in the sense that the code paths are the same, not in the sense that it is tested.
* **The Operations log.** `cleaner_log.py` has no dedicated tests: the collapsed
  repeated-denials policy and the 3000-line cap in the GUI are not asserted. The log
  writer in `cleaner_safeio.open_private_log` is covered, the formatter is not.

## If you find something

The most useful report is a path that gets deleted although it should not.

Open an issue with the category you had selected, and the lines from the Operations log tab.
During a clean that log writes every path it removes or refuses, with the full path, so it says
*what* happened rather than *how much*. It lives in the window: capped at 3000 lines, held in
memory, not written to a file, and there is no export button. Select the text and copy it.

That missing export is a known annoyance and the log formatter itself has no dedicated tests.

A reproduction beats a verdict.
