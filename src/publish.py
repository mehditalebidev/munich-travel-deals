"""Publish the report site (site/) to Wasmer Edge with the wasmer CLI."""

import re
import shutil
import subprocess
from pathlib import Path

from config import ROOT

SITE_DIR = ROOT / "site"


def _wasmer() -> str:
    found = shutil.which("wasmer")
    if found:
        return found
    fallback = Path.home() / ".wasmer" / "bin" / "wasmer"
    return str(fallback) if fallback.exists() else "wasmer"


def publish() -> str:
    """Deploy site/ and return the app URL (https://….wasmer.app)."""
    proc = subprocess.run([_wasmer(), "deploy", "--non-interactive"], cwd=SITE_DIR,
                          capture_output=True, text=True, timeout=600)
    out = proc.stdout + proc.stderr
    if proc.returncode != 0:
        raise RuntimeError(f"wasmer deploy exited with {proc.returncode}: {out.strip()[-300:]}")
    if "will be live for" in out:
        raise RuntimeError("Wasmer says the app is temporary (account or plan): " + out.strip()[-200:])
    urls = re.findall(r"https://[a-z0-9-]+\.wasmer\.app", out)
    if not urls:
        raise RuntimeError("wasmer deploy printed no app URL")
    return urls[0]
