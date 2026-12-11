"""Run lint + tests (the project's `make check`). Exit code is non-zero on failure."""

from __future__ import annotations

import subprocess
import sys

STEPS = [
    [sys.executable, "-m", "ruff", "check", "."],
    [sys.executable, "-m", "ruff", "format", "--check", "."],
    [sys.executable, "-m", "pytest", "-q"],
]


def main() -> int:
    """Run every step; stop at the first failure."""
    for cmd in STEPS:
        print("$", " ".join(cmd[2:]), flush=True)
        result = subprocess.run(cmd, check=False)  # noqa: S603 - fixed commands
        if result.returncode != 0:
            return result.returncode
    print("check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
