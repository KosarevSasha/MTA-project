"""Conservative Windows configuration protection for the trusted MVP install."""
import ctypes
import sys
from contextlib import ExitStack
from ctypes import wintypes
from pathlib import PureWindowsPath

TRUSTED_OWNERS = frozenset({"S-1-5-18", "S-1-5-32-544"})
# DELETE, WRITE_DAC, WRITE_OWNER, generic write/all, maximum allowed,
# write attributes, write extended attributes and delete-child.
MUTATION = 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000 | 0x02000000 | 0x100 | 0x10 | 0x40
WRITE_CONTENT = 0x2 | 0x4
READ_ONLY_MASK = 0x1 | 0x8 | 0x20 | 0x80 | 0x20000 | 0x100000 | 0x80000000 | 0x20000000


class ProtectionError(ValueError):
    """The configuration protection cannot be established."""


def check_acl(owner: str, entries: list[tuple[int, int, int, str]],
              *, ancestor: bool) -> None:
    """Check all ACEs conservatively; deny ACEs never rescue unsafe grants."""
    if owner not in TRUSTED_OWNERS:
        raise ProtectionError("Untrusted owner")
    for kind, flags, mask, sid in entries:
        if kind not in (0, 1) or flags & ~0x1F:
            raise ProtectionError("Unsupported ACE")
        if kind == 1 or flags & 0x08:  # DENY or INHERIT_ONLY on this object
            continue
        if sid in TRUSTED_OWNERS:
            continue
        allowed = READ_ONLY_MASK | (WRITE_CONTENT if ancestor else 0)
        if mask & MUTATION or mask & ~allowed:
            raise ProtectionError("Unsafe permission")


def read_protected(filename: str) -> str:
    """Read from a fixed local NTFS installation; never follow reparse points."""
    if sys.platform != "win32":
        raise ProtectionError("Unsupported configuration protection")
    if filename not in {"mta_authorization.json", "mta_environments.json"}:
        raise ProtectionError("Unknown configuration")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    ptr = ctypes.c_void_p
    handle = wintypes.HANDLE
    dword = wintypes.DWORD
    bool_t = wintypes.BOOL

    def bind(dll, name, args, result):
        fn = getattr(dll, name)
        fn.argtypes = args
        fn.restype = result
        return fn

    create = bind(kernel, "CreateFileW", [
        wintypes.LPCWSTR, dword, dword, ptr, dword, dword, handle,
    ], handle)
    close = bind(kernel, "CloseHandle", [handle], bool_t)
    free = bind(kernel, "LocalFree", [ptr], ptr)
    drive_type = bind(kernel, "GetDriveTypeW", [wintypes.LPCWSTR], wintypes.UINT)
    volume = bind(kernel, "GetVolumeInformationByHandleW", [
        handle, wintypes.LPWSTR, dword, ctypes.POINTER(dword),
        ctypes.POINTER(dword), ctypes.POINTER(dword), wintypes.LPWSTR, dword,
    ], bool_t)
    info = bind(kernel, "GetFileInformationByHandleEx", [
        handle, ctypes.c_int, ptr, dword,
    ], bool_t)
    read = bind(kernel, "ReadFile", [
        handle, ptr, dword, ctypes.POINTER(dword), ptr,
    ], bool_t)
    security = bind(advapi, "GetSecurityInfo", [
        handle, ctypes.c_int, dword, ctypes.POINTER(ptr), ctypes.POINTER(ptr),
        ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr),
    ], dword)
    acl_info = bind(advapi, "GetAclInformation", [
        ptr, ptr, dword, ctypes.c_int,
    ], bool_t)
    get_ace = bind(advapi, "GetAce", [ptr, dword, ctypes.POINTER(ptr)], bool_t)
    valid_sid = bind(advapi, "IsValidSid", [ptr], bool_t)
    sid_length = bind(advapi, "GetLengthSid", [ptr], dword)
    sid_string = bind(advapi, "ConvertSidToStringSidW", [ptr, ctypes.POINTER(ptr)], bool_t)

    class TagInfo(ctypes.Structure):
        _fields_ = [("attributes", dword), ("tag", dword)]

    class AclSize(ctypes.Structure):
        _fields_ = [("count", dword), ("used", dword), ("free", dword)]

    class AceHeader(ctypes.Structure):
        _fields_ = [("kind", ctypes.c_ubyte), ("flags", ctypes.c_ubyte),
                    ("size", ctypes.c_ushort)]

    def stringify(sid):
        converted = ptr()
        if not sid or not valid_sid(sid) or not sid_string(sid, ctypes.byref(converted)):
            raise ProtectionError("Invalid SID")
        try:
            return ctypes.wstring_at(converted)
        finally:
            free(converted)

    def verify(object_handle, *, directory, ancestor):
        tag = TagInfo()
        if not info(object_handle, 9, ctypes.byref(tag), ctypes.sizeof(tag)):
            raise ProtectionError("File attributes unavailable")
        if tag.attributes & 0x400 or bool(tag.attributes & 0x10) != directory:
            raise ProtectionError("Unexpected filesystem object")
        fs = ctypes.create_unicode_buffer(32)
        flags = dword()
        if not volume(object_handle, None, 0, None, None, ctypes.byref(flags), fs, len(fs)):
            raise ProtectionError("Volume unavailable")
        if fs.value.upper() != "NTFS" or not flags.value & 0x8:
            raise ProtectionError("Unsupported volume")
        owner, dacl, descriptor = ptr(), ptr(), ptr()
        status = security(object_handle, 1, 0x5, ctypes.byref(owner), None,
                          ctypes.byref(dacl), None, ctypes.byref(descriptor))
        try:
            if status or not descriptor or not owner or not dacl:
                raise ProtectionError("Security descriptor unavailable")
            size = AclSize()
            if not acl_info(dacl, ctypes.byref(size), ctypes.sizeof(size), 2):
                raise ProtectionError("ACL unavailable")
            entries = []
            for index in range(size.count):
                address = ptr()
                if not get_ace(dacl, index, ctypes.byref(address)) or not address.value:
                    raise ProtectionError("ACE unavailable")
                header = AceHeader.from_address(address.value)
                if header.kind not in (0, 1) or header.size < 16:
                    raise ProtectionError("Unsupported ACE")
                mask = dword.from_address(address.value + 4).value
                sid = ptr(address.value + 8)
                if not valid_sid(sid) or sid_length(sid) > header.size - 8:
                    raise ProtectionError("Malformed ACE")
                entries.append((header.kind, header.flags, mask, stringify(sid)))
            check_acl(stringify(owner), entries, ancestor=ancestor)
        finally:
            if descriptor:
                free(descriptor)

    # Fixed MVP location, deliberately no environment or cwd override.
    root = PureWindowsPath("C:/")
    target = root / "ProgramData" / "MTA" / filename
    if drive_type(str(root)) != 3:  # DRIVE_FIXED
        raise ProtectionError("Not a fixed local drive")
    directories = list(reversed(target.parents))
    with ExitStack() as stack:
        for index, item in enumerate([*directories, target]):
            directory = index < len(directories)
            # READ_CONTROL | FILE_READ_ATTRIBUTES, plus GENERIC_READ for file.
            access = 0x20080 if directory else 0x80020080
            # Hold handles without share-delete; deny concurrent file writers.
            sharing = 3 if directory else 1
            object_handle = create(str(item), access, sharing, None, 3,
                                   0x02200000, None)
            if object_handle in (None, ctypes.c_void_p(-1).value):
                raise ProtectionError("Configuration object unavailable")
            stack.callback(close, object_handle)
            verify(object_handle, directory=directory,
                   ancestor=directory and item != target.parent)
        chunks = bytearray()
        buffer = ctypes.create_string_buffer(8192)
        while True:
            count = dword()
            if not read(object_handle, buffer, len(buffer), ctypes.byref(count), None):
                raise ProtectionError("Configuration read failed")
            if count.value == 0:
                break
            chunks.extend(buffer.raw[:count.value])
            if len(chunks) > 1024 * 1024:
                raise ProtectionError("Configuration exceeds limit")
        return chunks.decode("utf-8")
