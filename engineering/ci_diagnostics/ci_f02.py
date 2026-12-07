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
        code = """
import sqlite3
from pathlib import Path
from mta_project.maintenance import migrations as m

print('module:', m.__file__, flush=True)
print('resource:', m.RESOURCE_ROOT, flush=True)
print('expected lexical:', Path.cwd() / 'installed', flush=True)
print('expected resolved:', (Path.cwd() / 'installed').resolve(), flush=True)
print('lexical containment:', m.RESOURCE_ROOT.is_relative_to(Path.cwd() / 'installed'), flush=True)
print('resolved containment:', m.RESOURCE_ROOT.is_relative_to((Path.cwd() / 'installed').resolve()), flush=True)
assert m.RESOURCE_ROOT.is_relative_to(Path.cwd() / 'installed')
path = Path('wheel-test.db')
with sqlite3.connect(path) as conn:
    for name in m.BASELINE_FILES:
        conn.executescript((m.RESOURCE_ROOT / name).read_text(encoding='utf-8'))
assert m.inspect(path) == 0
assert m.apply_baseline(path, Path('backup.db'))
assert m.inspect(path) == 1
assert m.plan(path) == [2, 3, 4, 5, 6, 7, 8]
assert m.apply_pending(path, Path('before-v2.db')) == [2, 3, 4, 5, 6, 7, 8]
assert m.inspect(path) == 8
assert m.inspect(Path('before-v2.db')) == 1
assert m.plan(path) == []
print('Wheel resource smoke test passed')
"""
        subprocess.run([sys.executable, "-c", code], cwd=root, env=env, check=True)


if __name__ == "__main__":
    main()
