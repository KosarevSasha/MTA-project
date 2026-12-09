"""Verify the built wheel outside the checkout (run with the DEV interpreter)."""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main():
    wheel = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        installed = root / "installed"
        installed.mkdir()
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(installed)
        env = {**os.environ, "PYTHONPATH": str(installed)}
        import configparser

        entries = list(installed.glob("*.dist-info/entry_points.txt"))
        assert len(entries) == 1
        metadata = configparser.ConfigParser()
        metadata.read(entries[0], encoding="utf-8")
        assert metadata["console_scripts"]["mta-cli"] == "mta_project.cli:main"
        subprocess.run([sys.executable, "-m", "mta_project.cli", "--help"],
                       cwd=root, env=env, check=True)
        code = """
import sqlite3
from pathlib import Path
from mta_project.maintenance import migrations as m

installed = (Path.cwd() / 'installed').resolve()
assert Path(m.__file__).resolve().is_relative_to(installed)
assert m.RESOURCE_ROOT.resolve().is_relative_to(installed)
print('Wheel module:', Path(m.__file__).resolve(), flush=True)
print('Wheel resources:', m.RESOURCE_ROOT.resolve(), flush=True)
path = Path('wheel-test.db')
with sqlite3.connect(path) as conn:
    for name in m.BASELINE_FILES:
        conn.executescript((m.RESOURCE_ROOT / name).read_text(encoding='utf-8'))
assert m.inspect(path) == 0
assert m.apply_baseline(path, Path('backup.db'))
assert m.inspect(path) == 1
assert m.plan(path) == [2, 3, 4, 5, 6, 7, 8, 9, 10]
assert m.apply_pending(path, Path('before-v2.db')) == [2, 3, 4, 5, 6, 7, 8, 9, 10]
assert m.inspect(path) == 10
assert m.inspect(Path('before-v2.db')) == 1
assert m.plan(path) == []
print('Wheel resource smoke test passed')
"""
        subprocess.run([sys.executable, "-c", code], cwd=root, env=env, check=True)


if __name__ == "__main__":
    main()
