"""CLI-01.1: strict registry, OS identity and protected configuration."""
import ctypes
import json
import os
import re
import stat
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path


class AuthorizationError(ValueError):
    """Fail closed without exposing configuration details."""


PERMISSIONS = frozenset({
    "stock_correction.preview", "stock_correction.apply", "stock_correction.history",
})
ROLES = {
    "OPERATOR": frozenset(),
    "ENGINEER": PERMISSIONS,
    "DEVELOPER": PERMISSIONS,
}
ENVIRONMENTS = frozenset({"DEV", "TEST"})


@dataclass(frozen=True)
class Identity:
    platform: str
    identifier: int | str


@dataclass(frozen=True)
class User:
    operator_id: str
    display_name: str
    enabled: bool
    role: str
    os_identities: tuple[Identity, ...]
    allowed_environments: frozenset[str]


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuthorizationError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_value):
    raise AuthorizationError("Nonstandard JSON constant")


def strict_json(source: str):
    try:
        return json.loads(source, object_pairs_hook=_unique_pairs,
                          parse_constant=_reject_constant)
    except (ValueError, RecursionError) as error:
        raise AuthorizationError("Invalid configuration") from error


def _fields(value, expected):
    if not isinstance(value, dict) or set(value) != expected:
        raise AuthorizationError("Invalid configuration fields")


def _text(value):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise AuthorizationError("Invalid text")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise AuthorizationError("Invalid text") from error
    return value


def _identity(value):
    if not isinstance(value, dict):
        raise AuthorizationError("Invalid identity")
    platform = value.get("platform")
    if platform == "linux":
        _fields(value, {"platform", "uid"})
        uid = value["uid"]
        if type(uid) is not int or not 0 <= uid < 2**32 - 1:
            raise AuthorizationError("Invalid UID")
        return Identity("linux", uid)
    if platform == "windows":
        _fields(value, {"platform", "sid"})
        sid = _text(value["sid"])
        if not re.fullmatch(r"S-1-(0|[1-9][0-9]*)(-(0|[1-9][0-9]*)){1,15}", sid):
            raise AuthorizationError("Invalid SID")
        numbers = [int(part) for part in sid.split("-")[2:]]
        if numbers[0] >= 2**48 or any(n >= 2**32 for n in numbers[1:]):
            raise AuthorizationError("Invalid SID range")
        return Identity("windows", sid)
    raise AuthorizationError("Unsupported identity")


def parse_registry(source: str) -> tuple[User, ...]:
    data = strict_json(source)
    _fields(data, {"schema_version", "users"})
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise AuthorizationError("Unsupported registry version")
    if not isinstance(data["users"], list):
        raise AuthorizationError("Invalid users")
    users = []
    operators = set()
    identities = set()
    for entry in data["users"]:
        _fields(entry, {"operator_id", "display_name", "enabled", "role",
                        "os_identities", "allowed_environments"})
        operator = _text(entry["operator_id"])
        name = _text(entry["display_name"])
        role = _text(entry["role"])
        enabled = entry["enabled"]
        if operator in operators or role not in ROLES or type(enabled) is not bool:
            raise AuthorizationError("Invalid user")
        raw_ids = entry["os_identities"]
        if not isinstance(raw_ids, list) or not raw_ids:
            raise AuthorizationError("Missing identities")
        ids = tuple(_identity(item) for item in raw_ids)
        if len(set(ids)) != len(ids) or identities.intersection(ids):
            raise AuthorizationError("Duplicate identity")
        raw_envs = entry["allowed_environments"]
        if not isinstance(raw_envs, list):
            raise AuthorizationError("Invalid environments")
        envs = frozenset(_text(item) for item in raw_envs)
        if not envs <= ENVIRONMENTS or len(envs) != len(raw_envs):
            raise AuthorizationError("Invalid environments")
        operators.add(operator)
        identities.update(ids)
        users.append(User(operator, name, enabled, role, ids, envs))
    return tuple(users)


def _windows_identity() -> Identity:
    """Read the process TokenUser; reject impersonation instead of guessing."""
    if sys.platform != "win32":
        raise AuthorizationError("Unsupported identity provider")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    handle = wintypes.HANDLE
    dword = wintypes.DWORD
    pointer = ctypes.c_void_p
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = handle
    kernel.GetCurrentThread.argtypes = []
    kernel.GetCurrentThread.restype = handle
    kernel.CloseHandle.argtypes = [handle]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [pointer]
    kernel.LocalFree.restype = pointer
    advapi.OpenThreadToken.argtypes = [handle, dword, wintypes.BOOL,
                                       ctypes.POINTER(handle)]
    advapi.OpenThreadToken.restype = wintypes.BOOL
    advapi.OpenProcessToken.argtypes = [handle, dword, ctypes.POINTER(handle)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        handle, ctypes.c_int, pointer, dword, ctypes.POINTER(dword),
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [pointer, ctypes.POINTER(pointer)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL

    token = handle()
    if advapi.OpenThreadToken(kernel.GetCurrentThread(), 8, True, ctypes.byref(token)):
        kernel.CloseHandle(token)
        raise AuthorizationError("Impersonation not supported")
    if ctypes.get_last_error() != 1008:  # ERROR_NO_TOKEN
        raise AuthorizationError("Thread identity unavailable")
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise AuthorizationError("Process identity unavailable")
    try:
        size = dword()
        if advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size)):
            raise AuthorizationError("Unexpected token size response")
        if ctypes.get_last_error() != 122 or not 0 < size.value <= 65536:
            raise AuthorizationError("Token size unavailable")
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise AuthorizationError("TokenUser unavailable")
        # TOKEN_USER begins with SID_AND_ATTRIBUTES, whose first member is PSID.
        sid = ctypes.cast(buffer, ctypes.POINTER(pointer)).contents
        converted = pointer()
        if not sid or not advapi.ConvertSidToStringSidW(sid, ctypes.byref(converted)):
            raise AuthorizationError("SID unavailable")
        try:
            return _identity({"platform": "windows", "sid": ctypes.wstring_at(converted)})
        finally:
            kernel.LocalFree(converted)
    finally:
        kernel.CloseHandle(token)


def current_identity() -> Identity:
    if sys.platform == "linux":
        uid = os.getuid()
        if uid != os.geteuid():
            raise AuthorizationError("Changed process identity")
        return Identity("linux", uid)
    if sys.platform == "win32":
        return _windows_identity()
    # No fallback to environment variables or names.
    raise AuthorizationError("Unsupported identity provider")


def _check_linux_object(info, *, directory: bool):
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise AuthorizationError("Unprotected configuration")


def _read_linux(path: Path) -> str:
    if sys.platform != "linux":
        raise AuthorizationError("Unsupported configuration protection")
    # Walk from the root using directory descriptors; never follow links.
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise AuthorizationError("Invalid configuration path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", directory_flags)
    try:
        _check_linux_object(os.fstat(fd), directory=True)
        for part in path.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = child
            _check_linux_object(os.fstat(fd), directory=True)
        file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                          dir_fd=fd)
        try:
            _check_linux_object(os.fstat(file_fd), directory=False)
            with os.fdopen(file_fd, "r", encoding="utf-8", closefd=False) as source:
                return source.read()
        finally:
            os.close(file_fd)
    finally:
        os.close(fd)


def read_protected_config(filename: str) -> str:
    if filename not in {"mta_authorization.json", "mta_environments.json"}:
        raise AuthorizationError("Unknown configuration")
    try:
        if sys.platform == "linux":
            return _read_linux(Path("/etc/mta") / filename)
        if sys.platform == "win32":
            from mta_project.windows_config import read_protected

            return read_protected(filename)
        raise AuthorizationError("Unsupported configuration protection")
    except (OSError, UnicodeError, ValueError) as error:
        raise AuthorizationError("Configuration unavailable") from error


def check_permission(users: tuple[User, ...], identity: Identity,
                     permission: str, environment: str,
                     device_id: str | None = None) -> User:
    """MVP scope: all devices in the separately authorized database."""
    if permission not in PERMISSIONS or environment not in ENVIRONMENTS:
        raise AuthorizationError("Access denied")
    matches = [user for user in users if identity in user.os_identities]
    if len(matches) != 1:
        raise AuthorizationError("Access denied")
    user = matches[0]
    if not user.enabled or permission not in ROLES[user.role]:
        raise AuthorizationError("Access denied")
    if environment not in user.allowed_environments:
        raise AuthorizationError("Access denied")
    return user


def authorize_user(permission: str, environment: str,
                   device_id: str | None = None) -> User:
    identity = current_identity()
    users = parse_registry(read_protected_config("mta_authorization.json"))
    return check_permission(users, identity, permission, environment, device_id)
