"""Conservative Windows ACL policy tests; platform API tests remain separate."""
import pytest

from mta_project.windows_config import ProtectionError, check_acl

SYSTEM = "S-1-5-18"
ADMINS = "S-1-5-32-544"
USERS = "S-1-5-32-545"


def test_read_only():
    check_acl(SYSTEM, [(0, 0, 0x120089, USERS),
                       (0, 0, 0x1F01FF, ADMINS)], ancestor=False)


@pytest.mark.parametrize("mask", [
    2, 4, 0x10, 0x40, 0x100, 0x10000, 0x40000, 0x80000,
    0x10000000, 0x40000000, 0x02000000,
])
def test_untrusted_mutation(mask):
    with pytest.raises(ProtectionError):
        check_acl(ADMINS, [(0, 0x10, mask, USERS)], ancestor=False)


def test_parent_creation_not_deletion():
    check_acl(SYSTEM, [(0, 0, 2 | 4, USERS)], ancestor=True)
    with pytest.raises(ProtectionError):
        check_acl(SYSTEM, [(0, 0, 0x40, USERS)], ancestor=True)


def test_deny_cannot_rescue_allow():
    with pytest.raises(ProtectionError):
        check_acl(SYSTEM, [(1, 0, 2, USERS), (0, 0, 2, USERS)], ancestor=False)


def test_inherit_only_not_effective():
    check_acl(SYSTEM, [(0, 8, 0x1F01FF, USERS)], ancestor=False)


def test_untrusted_owner():
    with pytest.raises(ProtectionError):
        check_acl(USERS, [], ancestor=False)


def test_unsupported_ace():
    with pytest.raises(ProtectionError):
        check_acl(SYSTEM, [(5, 0, 1, USERS)], ancestor=False)
