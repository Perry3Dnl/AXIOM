"""Hosted Windows/POSIX relay configuration and filesystem regression checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

host = str(Path(sys.argv[1]).resolve())
base_env = {k: v for k, v in os.environ.items() if not k.startswith("AXIOM_DHMP")}
with tempfile.TemporaryDirectory(prefix="axiom-port-é測試-") as tmp:
    root = Path(tmp) / "not yet created"
    def describe(extra):
        result = subprocess.run([host, "--describe"], env=dict(base_env, **extra),
                                capture_output=True, text=True, timeout=15, check=True)
        return json.loads(result.stdout)["services"]["Relay"]["offered"]
    assert describe({}) is False
    valid = dict(AXIOM_DHMP_MAILBOX=str(root), AXIOM_DHMP_ME="one", AXIOM_DHMP_PEER="two")
    assert describe(valid) is True
    assert not root.exists(), "--describe must not write a mailbox"
    for change in ({"AXIOM_DHMP_ME": "one/escape"}, {"AXIOM_DHMP_PEER": "../escape"},
                   {"AXIOM_DHMP_PEER": "one"}, {"AXIOM_DHMP_MAILBOX": ""}):
        assert describe(dict(valid, **change)) is False, change
print("PASS relay description, Unicode configuration and side-effect-free authority checks")
