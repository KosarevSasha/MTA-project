"""Environment configuration for the MTA server."""

import os


def load_env_file(path):
    """Load KEY=VALUE lines into os.environ; variables already set win."""
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.read().splitlines()
    except FileNotFoundError:
        return False
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)
    return True


def get_listen_host():
    return os.getenv("UVICORN_HOST", "127.0.0.1")


def get_listen_port():
    return int(os.getenv("UVICORN_PORT", "8001"))
