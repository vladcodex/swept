#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 vladcodex - https://github.com/vladcodex/swept
# Text and data mining / model training reserved - see NOTICE.
r"""
cleaner_safeio.py — запись файлов из процесса с правами администратора.

Зачем отдельный модуль
----------------------
Swept запускается с повышенными правами и пишет журналы. Каталог, куда идёт
запись, при этом может оказаться под контролем обычного пользователя: в
портативной сборке это папка рядом с exe, а её владелец — тот, кто распаковал
архив. Отсюда две классические ловушки:

* **Ссылка вместо файла.** Если на месте журнала лежит символическая или
  жёсткая ссылка, `open(path, "a")` допишет не в журнал, а в файл, на который
  она указывает, — и допишет от имени администратора. Поэтому перед открытием
  проверяется, что ни сам файл, ни его родительский каталог не являются
  reparse-точками, а число жёстких ссылок сверяется уже на открытом
  дескрипторе (у жёсткой ссылки атрибута reparse нет, путём её не отличить).
* **Каталог, writable для всех.** Пока каталог открыт на запись обычным
  пользователям, любую проверку можно обойти, подложив ссылку между проверкой
  и открытием. Поэтому каталог журнала создаётся с DACL «только SYSTEM и
  Administrators» и проверяется чтением этой DACL обратно.

Для второго правила нужны права администратора. Если их нет (запуск
`--silent-clean` вручную), приватный каталог создать нельзя — тогда журнал
уходит в `%LOCALAPPDATA%`, где пишет тот же пользователь и ссылка ничего не
даёт: границы привилегий там просто нет.

Публичное API
-------------
    is_reparse(path)            -> bool    ссылка ли это
    harden_dir(path)            -> bool    закрыть каталог на запись всем, кроме SYSTEM/Admins
    dir_is_private(path)        -> bool    действительно ли он закрыт
    open_private_log(name)      -> (path, file)   журнал в приватном каталоге
    open_append(path)           -> file    дописать в файл, не проходя по ссылке
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import stat
import sys
import tempfile

IS_WINDOWS = sys.platform == "win32"

# FILE_ATTRIBUTE_REPARSE_POINT: симлинк, junction, точка монтирования.
FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

# Полный доступ (FA) только SYSTEM (SY) и встроенным Administrators (BA),
# наследуемый на файлы и подкаталоги, с флагом P — «не наследовать от
# родителя». Всё остальное (Users, Everyone, Authenticated Users) не получает
# ни одной записи, поэтому подложить ссылку в каталог больше некому.
#
# Владелец (O:BA) задаётся явно: каталог в ProgramData мог быть заранее
# создан обычным пользователем, и тогда он остаётся владельцем — а владелец
# в Windows всегда имеет неявные READ_CONTROL и WRITE_DAC, то есть может
# вернуть себе права после «ужесточения». Проверка владельца — в
# dir_is_private(), смена — в harden_dir().
_SDDL_PRIVATE = "O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"

# Права, дающие возможность создать или подменить файл в каталоге.
# GENERIC_READ сюда НЕ входит намеренно: каталог, из которого посторонние
# могут только читать, по-прежнему приватный — подложить в него ссылку
# нельзя, а лишний запрет на чтение сломал бы, например, антивирус.
_GENERIC_ALL = 0x10000000
_GENERIC_WRITE = 0x40000000
_DELETE = 0x00010000
_WRITE_DAC = 0x00040000
_WRITE_OWNER = 0x00080000
_FILE_WRITE_DATA = 0x00000002
_FILE_APPEND_DATA = 0x00000004
_FILE_WRITE_EA = 0x00000010
_FILE_WRITE_ATTRIBUTES = 0x00000100
# «Удаление дочерних объектов»: право стирать файлы внутри каталога, не имея
# права создавать их. Без него каталог с одной такой ACE считался бы
# приватным, хотя убрать из него чужой файл посторонний может.
_FILE_DELETE_CHILD = 0x00000040

_WRITE_MASK = (_GENERIC_ALL | _GENERIC_WRITE | _DELETE | _WRITE_DAC
               | _WRITE_OWNER | _FILE_WRITE_DATA | _FILE_APPEND_DATA
               | _FILE_WRITE_EA | _FILE_WRITE_ATTRIBUTES
               | _FILE_DELETE_CHILD)

_TRUSTED_SIDS = frozenset({
    "S-1-5-18",     # NT AUTHORITY\SYSTEM
    "S-1-5-32-544",  # BUILTIN\Administrators
})


def _pywin32():
    """Модуль win32security или None, если pywin32 не установлен."""
    if not IS_WINDOWS:
        return None
    try:
        import win32security  # noqa: PLC0415 - необязательная зависимость
    except ImportError:
        return None
    return win32security


def is_elevated() -> bool:
    """True, если процесс запущен с правами администратора.

    Нужен, чтобы отличить два случая: «прав нет, поэтому приватный каталог
    не создался» (тогда запись в профиль пользователя допустима) и «права
    есть, а каталог всё равно не закрылся» (тогда писать в профиль нельзя).
    """
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_reparse(path: str) -> bool:
    """True, если путь — симлинк, junction или иная reparse-точка.

    Проверяется lstat, а не stat: stat пошёл бы по ссылке и вернул атрибуты
    цели, то есть ответ «нет, обычный файл» ровно в том случае, который нас
    интересует.
    """
    if not isinstance(path, str) or not path:
        return False
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _enable_privileges(security) -> None:
    """Включает в текущем процессе SeRestorePrivilege/SeTakeOwnershipPrivilege.

    Сменить владельца объекта на Administrators может только процесс с одной
    из этих привилегий (у администратора они есть, но по умолчанию выключены).
    Ошибки глушим: если прав нет, harden_dir просто вернёт False.
    """
    try:
        import win32api
        import win32con
    except Exception:
        return
    try:
        token = security.OpenProcessToken(
            win32api.GetCurrentProcess(),
            win32con.TOKEN_ADJUST_PRIVILEGES | win32con.TOKEN_QUERY)
    except Exception:
        return
    try:
        for name in (
                getattr(security, "SE_RESTORE_NAME", "SeRestorePrivilege"),
                getattr(security, "SE_TAKE_OWNERSHIP_NAME",
                        "SeTakeOwnershipPrivilege")):
            try:
                luid = security.LookupPrivilegeValue(None, name)
                security.AdjustTokenPrivileges(
                    token, False, [(luid, win32con.SE_PRIVILEGE_ENABLED)])
            except Exception:
                continue
    finally:
        try:
            token.Close()
        except Exception:
            pass


def harden_dir(path: str) -> bool:
    """Закрывает каталог на запись всем, кроме SYSTEM и Administrators.

    Возвращает True только если DACL и владелец действительно применены и
    проверены чтением обратно: SetFileSecurity может «успешно» не сработать
    на каталоге с чужим владельцем, и полагаться на код возврата без проверки
    нельзя.
    """
    security = _pywin32()
    if security is None:
        return False
    try:
        _enable_privileges(security)
        sd = security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            _SDDL_PRIVATE, security.SDDL_REVISION_1)
        security.SetFileSecurity(
            path,
            security.DACL_SECURITY_INFORMATION
            | security.OWNER_SECURITY_INFORMATION,
            sd)
    except Exception:
        return False
    return dir_is_private(path)


def dir_is_private(path: str) -> bool:
    """True, если писать в каталог могут только SYSTEM и Administrators.

    Разбирается именно DACL: наличие наследования от родителя (например,
    `C:\\ProgramData`, где Users может создавать файлы) означает «не приватный»,
    даже если наш ACE на месте. Владелец тоже проверяется: если каталог
    заранее создал обычный пользователь, он остаётся владельцем и может
    вернуть себе WRITE_DAC, даже когда DACL уже подменена.
    """
    security = _pywin32()
    if security is None:
        return False
    try:
        sd = security.GetFileSecurity(
            path,
            security.DACL_SECURITY_INFORMATION
            | security.OWNER_SECURITY_INFORMATION)
        owner = sd.GetSecurityDescriptorOwner()
        if owner is None:
            return False
        if security.ConvertSidToStringSid(owner) not in _TRUSTED_SIDS:
            return False
        control, _revision = sd.GetSecurityDescriptorControl()
        if not control & security.SE_DACL_PROTECTED:
            # DACL наследует ACE от родителя — такой каталог не закрыт.
            return False
        dacl = sd.GetSecurityDescriptorDacl()
        if dacl is None:
            # Пустая DACL означает «доступ всем», а не «доступ никому».
            return False
        for index in range(dacl.GetAceCount()):
            ace = dacl.GetAce(index)
            if len(ace) < 3:
                continue
            _type, mask, sid = ace[0], ace[1], ace[2]
            if sid is None or not mask & _WRITE_MASK:
                continue
            if security.ConvertSidToStringSid(sid) in _TRUSTED_SIDS:
                continue
            return False
        return True
    except Exception:
        return False


def ensure_private_dir(path: str, parent: str | None = None) -> bool:
    """Создаёт каталог (если нужно) и закрывает его на запись посторонним.

    Если передан ``parent`` (например, `%ProgramData%\\Swept` для `logs`),
    сначала ужесточается и проверяется он: иначе владелец родителя мог бы
    переименовать/подменить вложенный каталог, оставаясь хозяином положения.
    """
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return False
        if is_reparse(parent) or not harden_dir(parent):
            return False
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return False
    if is_reparse(path):
        # Каталог-ссылка уводит запись туда, куда указал её автор.
        return False
    return harden_dir(path)


def _long_path(path: str) -> str:
    """Длинная форма пути (без 8.3-имён), без перехода по ссылкам."""
    if not IS_WINDOWS:
        return path
    try:
        buf = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf))
        if 0 < length < len(buf):
            return buf.value
    except Exception:
        pass
    return path


def _final_path_by_handle(handle) -> str | None:
    """Реальный путь объекта по его Win32-дескриптору (None — не вышло)."""
    if not IS_WINDOWS:
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(32768)
        length = kernel32.GetFinalPathNameByHandleW(
            ctypes.c_void_p(handle), buf, len(buf), 0)
        if not length or length >= len(buf):
            return None
        result = buf.value
        if result.startswith("\\\\?\\UNC\\"):
            result = "\\\\" + result[8:]
        elif result.startswith("\\\\?\\"):
            result = result[4:]
        return result
    except Exception:
        return None


def _final_path_from_handle(fd: int) -> str | None:
    """Реальный путь открытого файла по его файловому дескриптору."""
    if not IS_WINDOWS:
        return None
    try:
        import msvcrt
        handle = msvcrt.get_osfhandle(fd)
    except Exception:
        return None
    return _final_path_by_handle(handle)


def open_append(path: str, require_private_parent: bool = False):
    """Открывает файл на дописывание, не проходя по ссылке.

    Бросает OSError, если файл или его каталог — reparse-точка. Флаг O_NOINHERIT
    не даёт унаследовать дескриптор дочерним процессам, O_BINARY сохраняет
    байты как есть (журнал пишется в UTF-8 самим вызывающим).

    Отдельно проверяется число жёстких ссылок. `is_reparse` их НЕ видит: у
    жёсткой ссылки нет атрибута reparse, это просто второе имя того же файла.
    Подложить её в каталог, доступный на запись пользователю, ничего не стоит,
    а дописывание ушло бы в чужой файл — от имени администратора. Поэтому
    счётчик ссылок читается уже с открытого дескриптора: между проверкой пути
    и открытием подменить файл нельзя, дескриптор указывает на конкретный
    объект.

    После открытия сверяется реальный путь по дескриптору: если между
    проверкой и os.open каталог успели подменить на junction или файл — на
    симлинк, дескриптор указывает уже на другой объект, и путь не совпадёт
    с ожидаемым. Для приватного каталога (require_private_parent=True)
    дополнительно проверяется, что он всё ещё закрыт от посторонних.
    """
    parent = os.path.dirname(os.path.abspath(path)) or "."
    if is_reparse(parent) or is_reparse(path):
        raise OSError("журнал или его каталог является ссылкой")
    if require_private_parent and not dir_is_private(parent):
        raise OSError("каталог журнала больше не является приватным")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if os.fstat(fd).st_nlink > 1:
            raise OSError("журнал имеет несколько жёстких ссылок")
        if IS_WINDOWS:
            final = _final_path_from_handle(fd)
            expected = _long_path(os.path.abspath(path))
            if (final is None
                    or os.path.normcase(final) != os.path.normcase(expected)):
                raise OSError("файл открыт не по ожидаемому пути")
    except OSError:
        os.close(fd)
        raise
    return os.fdopen(fd, "a", encoding="utf-8")


@contextlib.contextmanager
def _atomic_open(path: str, mode: str, encoding: str | None = None,
                 newline=None):
    """Общая часть atomic_writer / atomic_writer_bytes."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if is_reparse(directory) or is_reparse(path):
        raise OSError("цель или её каталог является ссылкой")
    fd, tmp_path = tempfile.mkstemp(
        dir=directory, prefix=".swept-", suffix=".tmp")
    handle = None
    try:
        if "b" in mode:
            handle = os.fdopen(fd, mode)
        else:
            handle = os.fdopen(fd, mode, encoding=encoding, newline=newline)
        yield handle
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        handle = None
        os.replace(tmp_path, path)
        tmp_path = ""
    finally:
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@contextlib.contextmanager
def atomic_writer(path: str, encoding: str = "utf-8", newline=None):
    """Пишет файл через временный и подменяет цель только после успеха.

    Зачем не `open(path, "w")`: имя временного файла даёт mkstemp — O_EXCL и
    непредсказуемый суффикс, — поэтому заранее подложенная ссылка вида
    "<имя>.tmp" больше не может увести запись в чужой файл. Прямая запись
    "в лоб" к тому же сначала обрезает цель: обрыв на середине оставил бы
    пустой файл вместо прежнего содержимого.

    Ошибка внутри блока оставляет цель нетронутой, временный файл удаляется.
    """
    with _atomic_open(path, "w", encoding=encoding, newline=newline) as handle:
        yield handle


@contextlib.contextmanager
def atomic_writer_bytes(path: str):
    """То же, что atomic_writer, но в двоичном режиме.

    Нужно для копий баз правил (winapp2.ini бывает в UTF-16 и с любыми
    байтами): текстовая запись изменила бы кодировку, а os.replace по имени
    не идёт по жёсткой ссылке, в отличие от shutil.copy2 / open("wb").
    """
    with _atomic_open(path, "wb") as handle:
        yield handle


def open_private_log(name: str) -> tuple:
    """Открывает журнал в приватном каталоге. Возвращает (путь, файл|None).

    Сначала пробуется `%ProgramData%\\Swept\\logs` с DACL «только SYSTEM и
    Administrators». Если прав не хватает (запуск без повышения), берётся
    `%LOCALAPPDATA%\\Swept\\logs`: там пишет тот же пользователь, границы
    привилегий нет, и ссылка не даёт атакующему ничего нового.

    Никогда не бросает: журнал — вспомогательная вещь, его отсутствие не
    должно ронять очистку. Второй элемент None означает «писать некуда».
    """
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    base_dir = os.path.join(program_data, "Swept")
    private_dir = os.path.join(base_dir, "logs")
    # Родитель тоже ужесточается: иначе владелец Swept (его мог заранее
    # создать обычный пользователь) переименовал бы logs и подложил ссылку.
    if ensure_private_dir(private_dir, parent=base_dir):
        path = os.path.join(private_dir, name)
        try:
            return path, open_append(path, require_private_parent=True)
        except OSError:
            pass

    if is_elevated():
        # Права есть, а приватный каталог всё равно не закрылся: значит,
        # кто-то успел создать его раньше с чужой DACL. Уходить в профиль
        # пользователя в этом случае нельзя — там журнал может оказаться
        # жёсткой ссылкой на чужой файл, и админ допишет в него. Лучше
        # остаться без журнала: очистка от этого не зависит.
        return "", None

    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    fallback_dir = os.path.join(local, "Swept", "logs")
    try:
        os.makedirs(fallback_dir, exist_ok=True)
        path = os.path.join(fallback_dir, name)
        return path, open_append(path)
    except OSError:
        return "", None
