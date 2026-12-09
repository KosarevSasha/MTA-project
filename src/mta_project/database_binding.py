"""CLI-01.2: bind an authorized environment to an existing operational file."""
import stat
from pathlib import Path

from mta_project.authorization import (
    ENVIRONMENTS,
    AuthorizationError,
    authorize_user,
    read_protected_config,
    strict_json,
)
from mta_project.services.stock_correction import AuthorizedTarget


def file_identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not info.st_ino:
        raise AuthorizationError("Invalid database file")
    return info.st_dev, info.st_ino


def parse_bindings(source: str) -> dict[str, tuple[Path, tuple[int, int]]]:
    """Resolve and verify all configured targets; reject aliases across environments."""
    data = strict_json(source)
    if (not isinstance(data, dict) or set(data) != {"schema_version", "environments"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1):
        raise AuthorizationError("Invalid environment configuration")
    environments = data["environments"]
    if not isinstance(environments, dict) or not set(environments) <= ENVIRONMENTS:
        raise AuthorizationError("Invalid environments")
    result = {}
    seen = set()
    for environment, entry in environments.items():
        if not isinstance(entry, dict) or set(entry) != {"database_path"}:
            raise AuthorizationError("Invalid database configuration")
        raw_path = entry["database_path"]
        if not isinstance(raw_path, str) or not raw_path or "\0" in raw_path:
            raise AuthorizationError("Invalid database path")
        try:
            path = Path(raw_path)
            if not path.is_absolute():
                raise AuthorizationError("Relative database path")
            canonical = path.resolve(strict=True)
            if path != canonical:
                raise AuthorizationError("Noncanonical database path")
            identity = file_identity(canonical)
        except (OSError, RuntimeError, ValueError) as error:
            raise AuthorizationError("Database unavailable") from error
        if identity in seen:
            raise AuthorizationError("Duplicate database identity")
        seen.add(identity)
        result[environment] = (canonical, identity)
    return result


def authorize_target(permission: str, environment: str,
                     device_id: str | None = None) -> AuthorizedTarget:
    user = authorize_user(permission, environment, device_id)
    bindings = parse_bindings(read_protected_config("mta_environments.json"))
    if environment not in bindings:
        raise AuthorizationError("Environment not bound")
    path, identity = bindings[environment]
    return AuthorizedTarget(user.operator_id, environment, path, identity)
