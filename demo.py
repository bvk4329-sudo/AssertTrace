"""Run the bundled AssertTrace demonstration."""

from pathlib import Path

from asserttrace import demo

if __name__ == "__main__":
    raise SystemExit(demo(Path.cwd()))
