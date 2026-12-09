"""Test-only console entrypoint; actual CLI receives original console handles."""
import json
import sys
from pathlib import Path

# -I excludes script directory. Import the sibling probe explicitly.
import importlib.util
spec = importlib.util.spec_from_file_location(
    "windows_token_probe", Path(__file__).with_name("windows_token_probe.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
from mta_project.cli import main

if __name__ == "__main__":
    evidence = module.probe()
    evidence["stdin_tty"] = sys.stdin.isatty()
    evidence["stdout_tty"] = sys.stdout.isatty()
    print("MTA_TOKEN " + json.dumps(evidence, sort_keys=True), flush=True)
    if not evidence["stdin_tty"] or evidence["elevated"] or evidence["admin_group_present"]:
        raise SystemExit(90)
    raise SystemExit(main(sys.argv[1:]))
