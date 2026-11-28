"""Punkt wejścia pakietu CLI umożliwiający wywołanie `python -m coolnet.cli`."""

from __future__ import annotations

from coolnet.cli.main import run_cli

if __name__ == "__main__":
    raise SystemExit(run_cli())