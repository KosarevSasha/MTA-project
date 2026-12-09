"""Independent native Windows process-token evidence; no credential handling."""
import ctypes as c
from ctypes import wintypes as w
import json
import sys

from mta_project.authorization import current_identity


def probe():
    if sys.platform != "win32":
        raise RuntimeError("Windows only")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    advapi = c.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.LocalFree.argtypes = [c.c_void_p]
    kernel.LocalFree.restype = c.c_void_p
    advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]
    advapi.OpenProcessToken.restype = w.BOOL
    advapi.GetTokenInformation.argtypes = [
        w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
    advapi.GetTokenInformation.restype = w.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [c.c_void_p, c.POINTER(c.c_void_p)]
    advapi.ConvertSidToStringSidW.restype = w.BOOL

    class SidAndAttributes(c.Structure):
        _fields_ = [("sid", c.c_void_p), ("attributes", w.DWORD)]

    class GroupsHeader(c.Structure):
        _fields_ = [("count", w.DWORD), ("first", SidAndAttributes)]

    def sid_text(sid):
        value = c.c_void_p()
        if not advapi.ConvertSidToStringSidW(sid, c.byref(value)):
            raise c.WinError(c.get_last_error())
        try:
            return c.wstring_at(value)
        finally:
            kernel.LocalFree(value)

    token = w.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, c.byref(token)):
        raise c.WinError(c.get_last_error())

    def info(kind):
        size = w.DWORD()
        advapi.GetTokenInformation(token, kind, None, 0, c.byref(size))
        if c.get_last_error() != 122 or not 0 < size.value <= 1024 * 1024:
            raise RuntimeError("Invalid token information size")
        buffer = c.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, kind, buffer, size, c.byref(size)):
            raise c.WinError(c.get_last_error())
        return buffer

    try:
        user = info(1)
        sid = sid_text(SidAndAttributes.from_buffer(user).sid)
        groups = info(2)
        count = w.DWORD.from_buffer(groups).value
        offset = GroupsHeader.first.offset
        if offset + count * c.sizeof(SidAndAttributes) > len(groups):
            raise RuntimeError("Malformed token groups")
        group_sids = [
            sid_text(SidAndAttributes.from_buffer(
                groups, offset + i * c.sizeof(SidAndAttributes)).sid)
            for i in range(count)
        ]
        elevation = info(20)
        integrity = info(25)
        label = sid_text(SidAndAttributes.from_buffer(integrity).sid)
        if not label.startswith("S-1-16-"):
            raise RuntimeError("Invalid mandatory integrity SID")
        identity = current_identity()
        if identity.platform != "windows":
            raise RuntimeError("Unexpected identity provider")
        return {
            "sid": sid,
            "identity_provider_sid": identity.identifier,
            "elevated": bool(w.DWORD.from_buffer(elevation).value),
            "admin_group_present": "S-1-5-32-544" in group_sids,
            "integrity_rid": int(label.rsplit("-", 1)[1]),
            "group_sids": group_sids,
        }
    finally:
        kernel.CloseHandle(token)


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
