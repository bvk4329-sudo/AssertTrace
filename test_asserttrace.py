"""End-to-end tests always run against disposable projects."""

import json
import os
import subprocess
import sys

import pytest

import asserttrace as at

SOURCE = """import pytest
from shop import orders
@pytest.mark.parametrize('name',['regular','private-student'])
def test_order(name):
    for order in orders(name):
        assert order == 100
"""


def invoke(folder, *args, code=0):
    env = dict(os.environ)
    for key in (
        "PYTEST_ADDOPTS",
        "PYTEST_PLUGINS",
        "PYTEST_CURRENT_TEST",
        "PYTEST_XDIST_WORKER",
    ):
        env.pop(key, None)
    p = subprocess.run(
        [sys.executable, "-m", "asserttrace", *args],
        cwd=folder,
        env=env,
        check=False,
        text=True,
        capture_output=True,
        encoding="utf8",
        errors="replace",
    )
    assert p.returncode == code, p.stdout + p.stderr
    return p.stdout + p.stderr


def sample(tmp_path):
    (tmp_path / "test_orders.py").write_text(SOURCE)
    (tmp_path / "shop.py").write_text("def orders(name): return [100]")
    return tmp_path / ".asserttrace"


@pytest.mark.parametrize("flags", [[], ["-n", "2"]])
def test_real_regression(tmp_path, flags):
    if flags:
        pytest.importorskip("xdist")
    dest = sample(tmp_path)
    invoke(tmp_path, "record", "--", "-q", *flags)
    assert "private-student" not in (dest / "base.json").read_text()
    (tmp_path / "shop.py").write_text(
        "def orders(name): return [100] if name=='regular' else []"
    )
    invoke(tmp_path, "compare", "--", "-q", *flags, code=1)
    r = json.loads((dest / "report.json").read_text())
    assert r["before"]["passed"] == r["after"]["passed"] == 2
    assert r["before"]["observations"] == 2 and r["after"]["observations"] == 1
    assert [row["kind"] for row in r["changes"]] == ["lost"]
    assert "private-student" not in (dest / "report.html").read_text()
    assert "lost" in invoke(tmp_path, "diff", "--fail-on", "none")
    assert invoke(tmp_path, "history").count("observations") == 2


def test_repeated(tmp_path):
    dest = sample(tmp_path)
    invoke(tmp_path, "record", "--repeat", "2")
    invoke(tmp_path, "compare", "--repeat", "2")
    assert json.loads((dest / "report.json").read_text())["changes"] == []
    assert len(at.group_at(dest / "base.json")) == 2


def test_preserve(tmp_path):
    dest = sample(tmp_path)
    invoke(tmp_path, "compare", code=2)
    invoke(tmp_path, "record")
    old = (dest / "base.json").read_bytes()
    invoke(tmp_path, "record", code=2)
    (tmp_path / "test_orders.py").write_text("def test_broken(): assert False")
    invoke(tmp_path, "record", "--force", code=2)
    assert old == (dest / "base.json").read_bytes()
    invoke(tmp_path, "diff", "--current", str(dest / "base.json"), code=2)


def test_states(tmp_path):
    file = tmp_path / "test_more.py"
    file.write_text(
        "import pytest\ndef test_a(): assert 1\ndef test_b(): assert 2\ndef test_c(): assert 3\n"
    )
    invoke(tmp_path, "record")
    file.write_text(
        "import pytest\ndef test_a(): pytest.skip()\ndef test_d(): assert 2\ndef test_c(): assert 4\n"
    )
    out = invoke(tmp_path, "compare", "--fail-on", "review", code=1)
    assert all(
        x in out
        for x in [
            "status changed",
            "skipped",
            "Possible rename",
            "removed or edited",
            "new or edited",
        ]
    )


def test_helpers_and_lines(tmp_path):
    file = tmp_path / "test_more.py"
    file.write_text(
        "def helper(): assert True\nclass TestA:\n    def test_a(self):\n        helper()\n        assert (\n            1 == 1\n        )\n"
    )
    invoke(tmp_path, "record")
    file.write_text("\n\n" + file.read_text())
    out = invoke(tmp_path, "compare")
    assert (
        "limited observation" not in out
        and "'observations': 2" in out
        and "removed or edited" not in out
    )


def fake(n):
    return {
        "cases": {
            "test": {
                "status": "passed",
                "checks": {"a": {"hits": n, "line": 3}},
                "unmapped": 0,
            }
        }
    }


@pytest.mark.parametrize(
    "a,b,kind", [(2, 0, "lost"), (2, 1, "count changed"), (0, 2, "count changed")]
)
def test_counts(a, b, kind):
    assert at.compare(fake(a), fake(b))[0]["kind"] == kind


def test_unstable():
    assert at.stable_compare([fake(1), fake(0)], [fake(0)])[0]["kind"] == "unstable"


def test_escape():
    assert "<script>" not in at.render(
        {
            "before": {},
            "after": {},
            "changes": [dict.fromkeys(["kind", "test", "detail", "line"], "<script>")],
        }
    )


def test_bad_input(tmp_path):
    (tmp_path / "bad").write_text("{")
    invoke(tmp_path, "diff", "--baseline", "bad", code=2)
    invoke(tmp_path, "record", "--repeat", "0", code=2)


def test_identify(monkeypatch, capsys):
    import io

    node = "test_orders.py::test_price[student]"
    monkeypatch.setattr(sys, "argv", ["asserttrace", "identify"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(node))
    assert at.main() == 0
    assert capsys.readouterr().out.strip() == at.identity(node) + " = " + node


def test_no_tests(tmp_path):
    invoke(tmp_path, "record", code=2)
    assert not (tmp_path / ".asserttrace/base.json").exists()


def test_empty_loop_count(tmp_path):
    f = tmp_path / "test_loop.py"
    f.write_text("def test_loop():\n    for i in range(5):\n        assert i >= 0")
    invoke(tmp_path, "record")
    f.write_text(f.read_text().replace("range(5)", "range(2)"))
    assert "count changed" in invoke(tmp_path, "compare")
    invoke(tmp_path, "diff", "--fail-on", "review", code=1)


def test_skipped_helper(tmp_path):
    f = tmp_path / "test_call.py"
    f.write_text("def check(): assert 1\ndef test_case(): check()\n")
    invoke(tmp_path, "record")
    f.write_text("def check(): assert 1\ndef test_case(): pass\n")
    assert "helper absent" in invoke(tmp_path, "compare", "--fail-on", "review", code=1)


def test_decorated(tmp_path):
    f = tmp_path / "test_decorated.py"
    f.write_text("""from functools import wraps
def wrap(f):
    @wraps(f)
    def run(): return f()
    return run

@wrap
def test_wrapped():
    assert 1
""")
    assert "'observations': 1" in invoke(tmp_path, "record")


@pytest.mark.parametrize("runtime", ["node", "java"])
def test_adapters(tmp_path, runtime):
    import shutil
    from pathlib import Path

    if not shutil.which(runtime):
        pytest.skip("runtime absent")

    def execute(*cmd, success=True):
        result = subprocess.run(
            cmd, cwd=tmp_path, capture_output=True, text=True, check=False
        )
        assert (result.returncode == 0) == success, result.stderr

    if runtime == "node":
        shutil.copy(Path(__file__).with_name("asserttrace.mjs"), tmp_path)
        (
            tmp_path / "run.mjs"
        ).write_text("""import { AssertTrace } from './asserttrace.mjs';
const trace = new AssertTrace();
await trace.test('orders',['total'],check => {
  if (process.argv[2]!=='empty') check('total',process.argv[2]!=='bad');
});
trace.save(process.argv[3]);
""")
        cmd = ["node", "run.mjs"]
    else:
        shutil.copy(Path(__file__).with_name("AssertTrace.java"), tmp_path)
        (tmp_path / "Shop.java").write_text("""import java.nio.file.Path;
import java.util.List;
public class Shop {
 public static void main(String[] args) throws Exception {
   var trace=new AssertTrace();
   trace.test("orders",List.of("total"),check -> {
     if (!args[0].equals("empty")) check.verify("total",!args[0].equals("bad"));
   });
   trace.save(Path.of(args[1]));
 }
}""")
        execute("java", "com.sun.tools.javac.Main", "AssertTrace.java", "Shop.java")
        cmd = ["java", "Shop"]
    execute(*cmd, "full", "first.json")
    execute(*cmd, "empty", "later.json")
    execute(*cmd, "bad", "bad.json", success=False)
    assert not (tmp_path / "bad.json").exists()
    assert "lost" in invoke(
        tmp_path, "diff", "--baseline", "first.json", "--current", "later.json", code=1
    )


def test_skip_marker(tmp_path):
    f = tmp_path / "test_marker.py"
    f.write_text("def test_case(): assert True")
    invoke(tmp_path, "record")
    f.write_text(
        "import pytest\n@pytest.mark.skip(reason='optional')\ndef test_case(): assert True"
    )
    assert "skipped" in invoke(tmp_path, "compare")


def test_installed_demo(tmp_path):
    output = invoke(tmp_path, "demo")
    assert "1 check ran" in output and "student price check" in output
    report = tmp_path / "asserttrace-demo.html"
    assert "lost" in report.read_text(encoding="utf8")
    assert not (tmp_path / ".asserttrace").exists()
    report.write_text("keep")
    invoke(tmp_path, "demo", code=2)
    assert report.read_text() == "keep"
    assert "0.3.0" in invoke(tmp_path, "--version")


def test_demo_out(tmp_path):
    invoke(tmp_path, "demo", "--out", "my folder")
    assert (tmp_path / "my folder" / "asserttrace-demo.html").exists()
