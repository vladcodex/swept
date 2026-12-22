# Аудит безопасности Swept — 2026-12-19

Объект: `G:\win11 cleaner` (Swept, рабочее дерево с незакоммиченными правками,
включая твики Windows 11 25H2/26H2 и оптимизацию очистки от 19.12.2026).
Режим проверки: **только изолированно** — статический анализ исходников,
штатные анализаторы, PoC в памяти и во временных каталогах `.build/`.
Реальный реестр, службы, задачи, DISM/powercfg и файлы вне `.build/` не
затрагивались.

---

## 1. Как проверялось

| Что | Результат |
| --- | --- |
| `bandit -r .` (19 483 строки кода) | 141 Low, **0 Medium, 0 High** (в основном B110 try/except/pass) |
| `ruff check --select S` | 131 находка: S110/S112 (глушение исключений), 8×S603 — все 8 вызовов `subprocess` проверены вручную |
| ручной разбор | путь удаления, реестр и журнал отката, бэкап, импорт/загрузка правил, установщик, обновление, диагностика, планировщик, повышение прав, `ctypes`/`ShellExecuteW` |
| изолированные PoC | `.build/sec_poc.py` — подмена `winreg`/настроек в памяти, файлы только в `.build/sec_poc_*` |
| `pip-audit` | в `.build/venv312` не установлен, не запускался |

---

## 2. Находки

### H-1 (High). Подделанный журнал отката → запись в HKCR/HKU от администратора

`cleaner_optimize.py:401-434` (`_undo_reg_entry`), `:171-213`
(`_UNDO_HKLM_TARGETS`), `:227-233` (`_init_hives`), `:295-308`
(`_journal_load`), `:516-531` (`undo_all`), `cleaner_gui.py:1108-1112,
1181-1186, 5789`, `cleaner_optimize.py:1552-1566` (CLI `--undo-all`).

Журнал отката (`TweakJournal`) хранится в `HKCU\Software\Swept` (или в
`settings.json` портативной сборки) — то есть в месте, куда пишет любой
процесс пользователя. Для HKLM сделана проверка по белому списку
`_UNDO_HKLM_TARGETS`, но она срабатывает **только если `hive == "HKLM"`**:

```python
if str(entry.get("hive") or "").upper() == "HKLM":
    target = (path.strip("\\").lower(), name.lower())
    if target not in _UNDO_HKLM_TARGETS:
        return False, "hk target is not a tweak value"
```

При этом `_HIVE_BY_NAME` принимает ещё `HKCR` и `HKU`. Запись с
`"hive": "HKCR"` или `"hive": "HKU"` проходит без каких-либо ограничений:
`path`, `name`, `type` и `value` берутся из JSON, `CreateKeyEx` создаёт
ключи, `SetValueEx` пишет значения, `exists: false` — удаляет значения.
Ключ журнала тоже произвольный: `undo_all()` обходит все ключи
`journal_snapshot()`, а кнопка «Отменить всё» включается при любом
непустом журнале.

**PoC (изолированно, FakeWinreg):** в журнал положены 4 записи; HKLM
`...\CurrentVersion\Run` отвергнута, а приняты и записаны:
- `HKU\.DEFAULT\Software\Microsoft\Windows\CurrentVersion\Run` → `SysUpdater`;
- `HKU\S-1-5-21-…\Software\Microsoft\Windows\CurrentVersion\Run` → `Updater`;
- `HKCR\Software\Classes\ms-settings\shell\open\command` → `DelegateExecute`;
- `HKCR\exefile\shell\open\command` → `Injected` (ключ `totally_made_up_key`).

Итог PoC: `restored: 4, failed: 1`, 4 записи в HKCR/HKU.

**Сценарий:** низкопривилегированный процесс пользователя (или вредонос от
его имени) пишет поддельный `TweakJournal` в HKCU/`settings.json`. Админ
открывает Swept (запущен с правами администратора) и нажимает «Отменить»
или «Отменить всё» (подтверждение показывает обычный текст отката) — либо
запускает CLI `--undo-all`. Происходит запись в HKU/HKCR от админа:
Run-ключи чужих/системного кустов, `.DEFAULT`, классы COM и т. п.
Это локальное повышение привилегий/закрепление (CWE-269, CWE-915).

**Исправление:** ограничить откат теми ветками, которые реально пишут твики
(HKLM — белый список, HKCU — свои значения); `HKCR`, `HKU`, `HKCC`
отвергать полностью. Дополнительно: проверять `type` по белому списку
(`REG_DWORD`/`REG_SZ`), ключ журнала — по списку `OPTIMIZATIONS`,
ограничить размер записей. В идеале — хранить журнал в приватном каталоге
(`%ProgramData%\Swept`, см. L-2) и подписывать/защищать его.

---

### M-1 (Medium). Бэкап перезаписывает файл по ссылке (`shutil.copy2`)

`cleaner_backup.py:31-33, 90-111` (`create_full_backup`), вызов из
`cleaner_gui.py:7692-7712` (кнопка «Бэкап», процесс с правами админа).

Папка бэкапа — `%LOCALAPPDATA%\Swept\Swept-Backup` (в портативной сборке —
рядом с exe), то есть доступна на запись обычному пользователю. Файлы
`settings.json`, `registry.jsonl`, `.reg`, `backup-info.json` пишутся через
`safeio.atomic_writer` (проверка reparse + `mkstemp` + `os.replace`), но
копия базы правил — обычным `shutil.copy2`:

```python
shutil.copy2(ini_path, os.path.join(folder, RULES_FILE))
```

`copy2` открывает цель на запись и идёт по символической/жёсткой ссылке.
Атакующий заранее создаёт `Swept-Backup\winapp2.ini` как ссылку на
админ-доступный файл (жёсткая ссылка не требует привилегий; симлинк — при
Developer Mode/админе), админ нажимает «Бэкап» — цель перезаписывается
содержимым активной базы правил.

**PoC:** в `.build/sec_poc_*` создан `Swept-Backup\winapp2.ini` как жёсткая
ссылка на `victim.cfg`; `create_full_backup()` вернул `ok: True`,
`victim.cfg` заменён на содержимое ini-файла (проверено). С симлинком
поведение то же.

**Исправление:** писать копию правил через `safeio.atomic_writer`
(или `open(..., "wb")` после проверки `is_reparse` + `st_nlink == 1`);
проверять `is_reparse(folder)` до `makedirs`; в идеале — не писать бэкапы
в пользовательский каталог из привилегированного процесса.

---

### M-2 (Medium). Поиск `powercfg` по короткому имени в диагностике (PATH/каталог exe)

`cleaner_diagnose.py:418-427` (`_active_power_plan`), `:138-147` (`_run`).

```python
code, out = _run(["powercfg", "/getactivescheme"], timeout=10)
```

Это ровно тот шаблон, который уже исправлен для PowerShell (M-3 прошлого
аудита): `CreateProcess` для имени без пути ищет сначала в каталоге
приложения (в портативной сборке он принадлежит пользователю), затем в
текущем каталоге, и только потом в System32. Подложенный рядом с
`Swept.exe` (или в CWD) `powercfg.exe` выполнится с правами администратора
при открытии вкладки «Диагностика».

**PoC:** перехват `_run` показывает `argv[0] == "powercfg"` (без пути
System32). Остальные вызовы утилит (`dism`, `powercfg` в оптимизации,
`taskkill`, `tasklist`, `powershell`) идут через `core.system_tool`.

**Исправление:** `core.system_tool("powercfg.exe")` (одна строка); в
идеале — линтер, запрещающий строковые имена exe в `subprocess`.

---

### M-3 (Medium). `Apps.IniPath` / `Apps.RulesDir` из HKCU → запись файла от админа

`cleaner_apps.py:1242-1272` (`import_target`), `:1293-1376`
(`import_rules`), `:1787-1906` (`download_rules`), `:1755-1784`
(`rules_url`), `cleaner_settings.py:419-462`, `cleaner_gui.py:884-922,
4566-4608`.

`import_target()` первым делом возвращает путь из настройки `Apps.IniPath`
(`HKCU\Software\Swept` или `settings.json`), если такой файл существует —
без ограничения каталога (запрет Program Files/SystemRoot есть только в
ветке `active_rules_path()`). При импорте пакета правил
(`import_rules`, кнопка «Импортировать») привилегированный процесс
дописывает/перезаписывает файл по этому пути текстом, собранным из
выбранного пакета (после `filter_safe_rules`, но строки тела секций
приходят из пакета). Аналогично `_download_library` берёт папку из
`Apps.RulesDir` и пишет в `<папка>\winapp2.ini`; URL базы `Apps.RulesUrl`
разрешён на любой `github.com`/`raw.githubusercontent.com`.

**PoC:** `cleaner_settings._settings` с `Apps.IniPath = <tmp>/victim.cfg`;
`apps.import_rules(pkg.ini)` вернул `path == victim.cfg`, исходное
содержимое заменено на `ORIGINAL CONTENT\n\n[Some Cache]…`.

**Сценарий:** пользовательский процесс меняет `Apps.IniPath` на
существующий админ-доступный файл (например, конфиг/скрипт), админ
импортирует правила — файл перезаписывается от админа. Требует действия
админа (импорт/загрузка), но настройка подменяется незаметно.

**Исправление:** для привилегированной записи не доверять путям из
пользовательских настроек: разрешить импорт только в
`library_path()`/каталог Swept или проверять, что цель — файл правил Swept
(маркер в шапке) и лежит в разрешённом каталоге; для `download_rules(dest)`
проверять, что `dest` остаётся внутри разрешённого базового каталога;
`Apps.RulesDir`/`Apps.IniPath` нормализовать и ограничить allowlist-ом
каталогов.

---

### L-1 (Low). Приватный каталог в ProgramData: владелец не проверяется

`cleaner_safeio.py:132-197, 200-227, 270-305`; `cleaner_installer.py:132-185,
1369-1388`.

`C:\ProgramData` по ACL разрешает `BUILTIN\Users` создавать подкаталоги
(`(CI)(WD,AD,WEA,WA)` — проверено `icacls`). `ensure_private_dir` создаёт
`ProgramData\Swept\logs`, но `harden_dir` только заменяет DACL и проверяет
её чтением; **владелец не меняется** и не проверяется. Атакующий может
заранее создать `ProgramData\Swept` (и/или `logs`) — он остаётся
владельцем, а владелец объекта в Windows всегда имеет неявные
`READ_CONTROL` и `WRITE_DAC`. После `harden_dir`/`dir_is_private` он может
вернуть себе права, переименовать `logs` (как владелец родителя с
`DELETE_CHILD`) и подложить ссылку. `open_append` проверяет reparse-точки
до `os.open` (окно TOCTOU) и не проверяет, что родительский каталог всё ещё
приватный; `nlink > 1` ловит только жёсткие ссылки.

Практический потолок: дописывание строк журнала (пути файлов) в файл с
фиксированным именем `silent-clean.log`/иным именем журнала, порча/подмена
журнала, DoS. Аналогичная картина с `SweptSecureTemp` установщика: если
каталог создан атакующим, он остаётся владельцем; риск снижен двойной
проверкой подписи/хеша и read-lock на файл.

**Исправление:** одноуровневый каталог (`ProgramData\SweptLogs`) или
ужесточение и родителя `Swept`; устанавливать владельца
`SYSTEM`/`Administrators` (`SetNamedSecurityInfo` с `OWNER_SECURITY_INFORMATION`)
и проверять SID владельца в `dir_is_private`; в `open_append` проверять
приватность родителя и открывать через `CreateFileW` с
`FILE_FLAG_OPEN_REPARSE_POINT` и сверкой финального пути по дескриптору.

---

### L-2 (Low / известно). TOCTOU при удалении (M-2 прошлого аудита)

`cleaner_core.py:2686-2805` (`safe_delete_file`), `:2083-2151`
(`_in_allowed`). Удаление по-прежнему идёт по имени: `_in_allowed` +
`is_reparse_point` + `os.remove`. Окно сужено (один `lstat`, ленивый
`chmod`), но подмена каталога на junction между проверкой и `os.remove`
теоретически возможна. Лечится только удалением по дескриптору
(`CreateFileW` + `SetFileInformationByHandle`).

### Прочие открытые пункты прошлого аудита (без изменений)

- **H-1 (прошлый):** портативная сборка с `--uac-admin` (`build.py:224`) —
  каталог запуска доступен пользователю, PyInstaller грузит DLL/pyd из
  него. Задокументировано в `BUILDING.md`, структурно не закрыто.
- **L-1 (прошлый):** база правил скачивается без подписи/пина SHA-256
  (`cleaner_apps.py:1787-1906`); ущерб ограничен фильтрами
  `filter_safe_rules`/`_job_allowed`/`registry.allowed`.
- **M-4 (прошлый):** `requirements.txt` — точные версии (`==`), но без
  хешей/lock-файла; `pip install --require-hashes` не зафиксирован в сборке.
- **Твики 25H2/26H2:** новых дыр не добавили; расширение
  `_UNDO_HKLM_TARGETS` ограничено фиксированными policy-значениями (данные
  значения по-прежнему из журнала, но это лишь политики, не повышение прав).
  Основная проблема — H-1 выше (обход белого списка через HKCR/HKU).

---

## 3. Что проверено и работает хорошо

- Нет `shell=True`, `os.system`, `eval`, `exec`, `pickle`; все `subprocess` —
  списком аргументов; пути к утилитам — через `system_tool`, кроме M-2.
- Удаление: чёрный/белый списки, отказ на UNC/device/ADS/зарезервированные
  имена/8.3/хвостовые точки, reparse-точки не обходятся, `_in_allowed`
  сверяет реальные пути (оптимизация 19.12 сохранена).
- Реестр (очистка): запрет SYSTEM/SAM/Policies/Run/Explorer/Uninstall и их
  родителей, канонизация `WOW6432Node`, лимиты обхода, бэкап до удаления,
  `dry_run` ничего не пишет.
- Установщик: TLS 1.2/1.3, `trust_env = False`, только HTTPS + проверка
  после редиректа, `WinVerifyTrust` + `Get-AuthenticodeSignature`, сверка
  издателя по словам в CN/O/OU, пин SHA-256 для неподписанных, `O_EXCL`,
  read-lock и повторная проверка перед запуском, DACL-проверка каталога.
- Правила: zip не распаковывается, zip-slip невозможен, лимиты размера и
  числа записей, `ExecCmd`/`SpecialDetect` не исполняются, URL allowlist и
  повторная проверка после редиректа.
- Планировщик: значения из HKCU валидируются числами, скрипт передаётся
  через `-EncodedCommand` (без временного `.ps1`), `_ps_quote`.
- Отчёты: CSV formula injection экранируется, HTML экранируется.
- Обновление: только проверка версии, `safe_url` (https + github.com), без
  автоскачивания.
- Настройки/журналы/отчёты: `atomic_writer` (`mkstemp` + `os.replace` +
  проверка reparse), журнал silent-clean — приватный каталог.

---

## 4. Рекомендованный порядок исправлений

1. **H-1** — запретить в `_undo_reg_entry` все ветки кроме HKCU и
   whitelisted HKLM (несколько строк, закрывает повышение прав).
2. **M-2** — `system_tool("powercfg.exe")` в `cleaner_diagnose.py:420`.
3. **M-1** — `atomic_writer`/проверка ссылок для `winapp2.ini` в бэкапе.
4. **M-3** — не доверять `Apps.IniPath`/`Apps.RulesDir` при записи из
   привилегированного процесса.
5. **L-1** — владелец SYSTEM/Admins для приватных каталогов + проверка
   родителя в `open_append`.
6. **L-2** — удаление по дескриптору (плановый шаг 3 архитектуры).

---

## 5. Изоляция проверки

- PoC `.build/sec_poc.py`: `winreg` и `cleaner_settings` подменены
  объектами в памяти; файловые сценарии — только в собственных временных
  каталогах `.build/sec_poc_*` (удалены после прогона); `powercfg` не
  запускался (перехвачен `_run`).
- Реальный реестр, ProgramData, задачи планировщика, DISM/powercfg и
  сетевые соединения не затрагивались.

---

## 6. Статус исправлений (2026-12-19, после аудита)

Все находки, кроме структурной H-1 прошлого аудита (портативная сборка с
`--uac-admin`), исправлены. Изменения покрыты изолированными тестами
`tests/test_security_audit_fixes.py` (35 тестов) и обновлёнными
`tests/test_clean_opt.py`, `tests/test_safeio.py`.

| Находка | Статус | Что сделано |
| --- | --- | --- |
| H-1 (High) | исправлено | `cleaner_optimize.py`: откат принимает только `HKCU`/`HKLM` (`_UNDO_ALLOWED_HIVES`), цели — только из `_UNDO_HKLM_TARGETS` / нового `_UNDO_HKCU_TARGETS`; белый список типов `_UNDO_ALLOWED_TYPES` (1/2/3/4/7/11) и проверка значения по типу; лимиты пути/имени/строки/списка и `_UNDO_MAX_ENTRIES=256`; неизвестные ключи журнала отбрасываются в `journal_snapshot()` и `undo_optimization()`; записи `power`/`hibernate`/`reserved_storage` принимаются только под своим ключом (`_UTIL_KIND_KEYS`). Повторный PoC 1: `restored: 0, failed: 4`, принятых записей — 0. |
| M-1 (Medium) | исправлено | `cleaner_safeio.py`: добавлен `atomic_writer_bytes()` (`mkstemp` + `os.replace`, проверка reparse цели/каталога, двоичный режим). `cleaner_backup.py`: `winapp2.ini` копируется байт в байт через `atomic_writer_bytes()`, папка бэкапа и её родитель проверяются на reparse до `makedirs`. Повторный PoC 2: `victim overwritten: False`. |
| M-2 (Medium) | исправлено | `cleaner_diagnose.py:420`: `core.system_tool("powercfg.exe")` вместо короткого имени. Повторный PoC 4: `argv[0] == C:\WINDOWS\System32\powercfg.exe`. |
| M-3 (Medium) | исправлено | `cleaner_apps.py`: `_rules_write_roots()` + `_rules_target_allowed()` — запись правил разрешена только в `%LOCALAPPDATA%\Swept`, `%APPDATA%\Swept`, профиль пользователя, TEMP/TMP и точный путь `library_path()`; `import_target()` игнорирует недопустимый `Apps.IniPath`; `import_rules()` и `download_rules()` отвергают цель вне списка (`RulesImportError`/`RulesDownloadError` с кодом `write`) до чтения/записи и до сети. В портативной сборке разрешён только сам `winapp2.ini` рядом с exe, но не произвольные файлы в подкаталогах. Повторный PoC 3: `victim changed: False`. |
| L-1 (Low) | исправлено | `cleaner_safeio.py`: SDDL с владельцем `O:BA`, включение `SeRestorePrivilege`/`SeTakeOwnershipPrivilege`, `dir_is_private()` проверяет SID владельца; `ensure_private_dir(path, parent=...)` ужесточает `ProgramData\Swept` перед `logs`; `open_append(require_private_parent=True)` проверяет приватность родителя и сверяет реальный путь по дескриптору (`GetFinalPathNameByHandleW`). `cleaner_installer.py`: `_read_acl*` возвращает владельца, `_ensure_secure_dir()` отвергает недоверенного владельца `SweptSecureTemp`. |
| L-2 (Low) | исправлено | `cleaner_core.py`: удаление через `_delete_by_handle()` — `CreateFileW` с `FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS`, проверка атрибутов и реального пути по дескриптору, `SetFileInformationByHandle(FileDispositionInfo)`, снятие «только чтение» через `FileBasicInfo` на том же дескрипторе; повторы при `winerror 32` и статусы сохранены. `_delete_one()` — точка подмены для тестов. |
| L-1 прошлого аудита (правила без пина) | частично | Добавлен необязательный пин SHA-256 `Apps.RulesSha256` (`cleaner_settings.get_rules_sha256/set_rules_sha256`); `download_rules()` сверяет хеш скачанных байт до фильтрации и замены (`RulesDownloadError("hash")`), добавлены переводы `settings.library_err_hash`. Подписи у файла сообщества нет; без заданного пина защита — HTTPS + `filter_safe_rules`. |
| M-4 прошлого аудита (зависимости) | исправлено | Сгенерирован `requirements.lock` из PyPI: точные версии прямых и транзитивных зависимостей с SHA-256 всех wheel-файлов; проверен `pip install --dry-run --no-index --require-hashes --only-binary :all: -r requirements.lock`. Обновлены `requirements.txt` и `BUILDING.md`. |
| H-1 прошлого аудита (портативная сборка) | остаётся | Структурно: портативный exe с `requireAdministrator` запускается из каталога, доступного пользователю. Задокументировано в `BUILDING.md`; для устранения нужно разделять UI и привилегированный worker либо собирать портативную версию с `--no-admin` и распаковывать в защищённый каталог. |

Проверка после исправлений (изолированно): `pytest` — **482 passed, 1 skipped**
(local-песочница перехватывает `os.rmdir`, поэтому тест удаления пустого каталога
пропускается; в обычной среде и в CI он выполняется). Из 482 тестов 35 — новые
регрессионные по этому аудиту, ещё 135 — сохранённые из HEAD тесты CLI,
одиночного запуска, разбора размеров/DISM, точек восстановления и журнала,
адаптированные под изоляцию и белый список отката; дублирующие проверки
защиты удалены после переноса уникальных случаев в изолированные файлы. `ruff check` — без замечаний,
`bandit -r . -ll` — 0 находок Medium/High, `pip-audit -r requirements.txt` —
"No known vulnerabilities found".
