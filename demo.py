"""Two test cases pass twice. On the second run only one checks the total."""

import subprocess
import sys
import tempfile
from pathlib import Path

TEST = """import pytest
from shop import orders

@pytest.mark.parametrize("customer", ["regular", "student"])
def test_receipt(customer):
    for order in orders(customer):
        assert order["total"] == 100
"""


def demo():
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "test_shop.py").write_text(TEST)
        for command, key, expected in [
            ("record", "student", 0),
            ("compare", "guest", 1),
        ]:
            (folder / "shop.py").write_text(
                "def orders(customer):\n"
                '    data = {"regular": [{"total": 100}], "'
                + key
                + '": [{"total": 100}]}\n'
                "    return data.get(customer, [])\n"
            )
            p = subprocess.run(
                [sys.executable, "-m", "asserttrace", command, "--", "-q"],
                cwd=folder,
                check=False,
            )
            if p.returncode != expected:
                raise SystemExit("Unexpected result. Check the installation.")
        output = Path("asserttrace-demo.html")
        if output.exists():
            raise SystemExit("Demo finished. Existing report left untouched.")
        output.write_bytes((folder / ".asserttrace/report.html").read_bytes())
        print("Demo complete. Open", output)


if __name__ == "__main__":
    demo()
