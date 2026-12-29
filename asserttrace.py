"""Observe rewritten pytest assertions. Never persist their explanations or values."""

import argparse
import ast
import hashlib
import html
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import pytest

VERSION = "0.3.0"


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()[:20]


def identity(node):
    # Parameter IDs may contain user data.
    prefix, sep, param = node.partition("[")
    return prefix + ("[" + digest(param) + "]" if sep else "")


def declarations(item):
    """Return direct assertion locations, ignoring nested functions."""
    try:
        lines, start = inspect.getsourcelines(item.obj)
        import textwrap

        root = ast.parse(textwrap.dedent("".join(lines))).body[0]
    except (AttributeError, OSError, SyntaxError, TypeError, IndexError):
        return {}
    found = {}

    def visit(n):
        if isinstance(n, ast.Assert):
            found.setdefault(start + n.lineno - 1, []).append(digest(ast.dump(n.test)))
        elif not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for child in ast.iter_child_nodes(n):
                visit(child)

    for statement in getattr(root, "body", []):
        visit(statement)
    return {line: values[0] for line, values in found.items() if len(values) == 1}


def pytest_addoption(parser):
    parser.addoption("--asserttrace-result", help="Internal snapshot destination")


def pytest_configure(config):
    if config.getoption("--asserttrace-result"):
        if (
            not config.getini("enable_assertion_pass_hook")
            or config.getoption("assertmode") != "rewrite"
        ):
            raise pytest.UsageError(
                "AssertTrace requires assertion rewriting and the pass hook"
            )
        config.pluginmanager.register(Observer(config), "asserttrace-recorder")


class Observer:
    def __init__(self, config):
        self.config = config
        self.cases = {}
        self.helpers = {}
        self.parsed = {}
        self.active = None
        self.ambiguous = False

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        key = identity(item.nodeid)
        if key in self.cases:
            self.ambiguous = True
        self.cases[key] = {"status": "incomplete", "checks": {}, "unmapped": 0}
        self.test_code = getattr(
            inspect.unwrap(getattr(item, "obj", None)), "__code__", None
        )
        if self.test_code not in self.parsed:
            self.parsed[self.test_code] = declarations(item) if self.test_code else {}
        self.locations = self.parsed[self.test_code]
        seen = Counter()
        self.by_line = {}
        for line, sig in sorted(self.locations.items()):
            seen[sig] += 1
            label = sig + "-" + str(seen[sig])
            self.by_line[line] = label
            self.cases[key]["checks"][label] = {"line": line, "hits": 0}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        self.active = item
        try:
            yield
        finally:
            self.active = None

    def pytest_assertion_pass(self, item, lineno, orig, expl):
        if item is not self.active:
            return
        case = self.cases[identity(item.nodeid)]
        # Match the actual emitter, even when a wrapper or helper runs the assertion.
        frame = sys._getframe(1)
        while frame and frame.f_code.co_name != "_call_assertion_pass":
            frame = frame.f_back
        emitter = frame.f_back.f_code if frame and frame.f_back else None
        if emitter and emitter is self.test_code and lineno in self.by_line:
            case["checks"][self.by_line[lineno]]["hits"] += 1
            return
        if emitter and emitter is not self.test_code:
            key = (emitter, lineno)
            if key not in self.helpers:
                self.helpers[key] = self.helper_site(emitter, lineno)
            site = self.helpers[key]
            if site:
                sig, path = site
                ref = case["checks"].setdefault(
                    sig, {"line": lineno, "file": path, "hits": 0}
                )
                ref["hits"] += 1
                return
        case["unmapped"] += 1

    def helper_site(self, code, line):
        try:
            path = Path(code.co_filename).resolve()
            relative = path.relative_to(self.config.rootpath).as_posix()
            import tokenize

            with tokenize.open(path) as stream:
                tree = ast.parse(stream.read())
            nodes = sorted(
                (n for n in ast.walk(tree) if isinstance(n, ast.Assert)),
                key=lambda n: n.lineno,
            )
            match = [n for n in nodes if n.lineno == line]
            if len(match) != 1:
                return None
            expr = ast.dump(match[0].test)
            index = sum(n.lineno < line and ast.dump(n.test) == expr for n in nodes)
            return "helper-" + digest(
                f"{relative}/{code.co_name}/{expr}/{index}"
            ), relative
        except (ValueError, OSError, SyntaxError):
            return None

    def pytest_runtest_logreport(self, report):
        case = self.cases.get(identity(report.nodeid))
        if case is None or hasattr(report, "node"):
            return
        if report.when == "call" or report.outcome != "passed":
            case["status"] = "xfail" if hasattr(report, "wasxfail") else report.outcome

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        data = getattr(node, "workeroutput", {}).get("asserttrace")
        if error or not data:
            self.ambiguous = True
            return
        cases, problem = data
        self.ambiguous |= problem or bool(self.cases.keys() & cases.keys())
        self.cases.update(cases)

    def pytest_sessionfinish(self, session, exitstatus):
        if hasattr(self.config, "workeroutput"):
            self.config.workeroutput["asserttrace"] = (self.cases, self.ambiguous)
            return
        snapshot = {
            "schema": 1,
            "time": int(time.time()),
            "pytest": pytest.__version__,
            "cases": self.cases,
            "exit": int(exitstatus),
            "ambiguous": self.ambiguous,
        }
        Path(self.config.getoption("--asserttrace-result")).write_text(
            json.dumps(snapshot), encoding="utf8"
        )


def run(args):
    with tempfile.TemporaryDirectory() as directory:
        dest = Path(directory) / "run.json"
        # Isolate bytecode so previous assertion-rewriting configuration cannot leak in.
        command = [
            sys.executable,
            "-X",
            "pycache_prefix=" + directory,
            "-m",
            "pytest",
            "-p",
            "asserttrace",
            *args,
            "-o",
            "enable_assertion_pass_hook=true",
            "--asserttrace-result",
            str(dest),
        ]
        result = subprocess.run(command, check=False)
        if result.returncode or not dest.exists():
            raise ValueError("pytest failed or collected no tests. Baseline unchanged.")
        return load(dest)


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf8"))
    if (
        data["schema"] != 1
        or data["exit"] != 0
        or data["ambiguous"]
        or not data["cases"]
    ):
        raise ValueError("Incomplete or duplicate test run. Use one run per case.")
    return data


def compare(before, after):
    old, new = before["cases"], after["cases"]
    rows = []

    def note(kind, key, line="-", detail=""):
        rows.append({"kind": kind, "test": key, "line": line, "detail": detail})

    added = set(new) - set(old)
    signatures = defaultdict(list)
    for key in sorted(added):
        signatures[tuple(sorted(new[key]["checks"]))].append(key)
    for key in sorted(old.keys() | new.keys()):
        if key in added:
            note("new case", key, detail=new[key]["status"])
            continue
        prev = old[key]
        a = prev["checks"]
        if key not in new:
            matches = signatures[tuple(sorted(a))]
            note(
                "missing case",
                key,
                detail="Possible rename to " + matches[0]
                if a and len(matches) == 1
                else "Check collection filters or deletions.",
            )
            continue
        curr = new[key]
        if curr["status"] != "passed" or prev["status"] != "passed":
            if curr["status"] != prev["status"]:
                note(
                    "status changed",
                    key,
                    detail=prev["status"] + " → " + curr["status"],
                )
            continue
        b = curr["checks"]
        if curr["unmapped"] or prev["unmapped"]:
            note(
                "limited observation",
                key,
                detail="Helper or unsupported assertion. Inspect manually.",
            )
        for sig in sorted(a.keys() | b.keys()):
            if sig not in a:
                note("new or edited", key, b[sig]["line"], f"{b[sig]['hits']} observed")
            elif sig not in b:
                if sig.startswith("helper-"):
                    note(
                        "helper absent",
                        key,
                        a[sig]["line"],
                        "Previously seen in "
                        + a[sig]["file"]
                        + ". Check for a skipped call or an edited helper.",
                    )
                    continue
                note(
                    "removed or edited",
                    key,
                    a[sig]["line"],
                    "Location in baseline. Review test changes.",
                )
            else:
                x, y = a[sig]["hits"], b[sig]["hits"]
                if x != y:
                    lost = x > 0 and y == 0
                    note(
                        "lost" if lost else "count changed",
                        key,
                        b[sig]["line"],
                        (b[sig]["file"] + " " if "file" in b[sig] else "")
                        + f"{x} → {y}"
                        + (
                            ". Check empty inputs, conditional paths or early returns."
                            if lost
                            else ""
                        ),
                    )
    return rows


def stable_compare(bases, runs):
    rows = compare(bases[0], runs[0])

    def state(s, key):
        c = s["cases"].get(key)
        if c:
            return (
                c["status"],
                {k: v["hits"] for k, v in c["checks"].items()},
                c["unmapped"],
            )

    unstable = set()
    for group in (bases, runs):
        for s in group[1:]:
            for key in group[0]["cases"].keys() | s["cases"].keys():
                if state(s, key) != state(group[0], key):
                    unstable.add(key)
    return [r for r in rows if r["test"] not in unstable] + [
        dict(
            kind="unstable",
            test=k,
            line="-",
            detail="Repeated runs disagree. Investigate before comparing.",
        )
        for k in sorted(unstable)
    ]


def stats(s):
    cases = s["cases"]
    return {
        "cases": len(cases),
        "passed": sum(c["status"] == "passed" for c in cases.values()),
        "observations": sum(
            v["hits"] for c in cases.values() for v in c["checks"].values()
        ),
        "unmapped": sum(c["unmapped"] for c in cases.values()),
    }


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(text, encoding="utf8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def render(report):
    def esc(value):
        return html.escape(str(value))

    cards = "".join(
        f"<section>{esc(k.title())}<b>{report['before'][k]} → {v}</b></section>"
        for k, v in report["after"].items()
    )
    table = "".join(
        "<tr>"
        + "".join(
            "<td>" + esc(row[k]) + "</td>" for k in ("kind", "test", "line", "detail")
        )
        + "</tr>"
        for row in report["changes"]
    )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AssertTrace comparison</title>
<style>body{font:16px/1.5 system-ui;background:#f2f6f9;color:#12283b;margin:5%}header{color:#08685b;font-weight:700;letter-spacing:2px}
main{display:flex;gap:1em;flex-wrap:wrap}section{background:white;padding:1em;flex:1;border-top:4px solid #098573}b{display:block;font-size:1.6em}
table{width:100%;border-collapse:collapse;background:white}td,th{text-align:left;padding:12px;border-bottom:1px solid #ccd9e2;overflow-wrap:anywhere}td:first-child{font-weight:bold;color:#8e3a16}input{padding:10px;margin:20px 0}th{background:#12283b;color:white}</style>
<header>ASSERTTRACE / COMPARISON</header><h1>What changed inside passing tests?</h1>
<p>Baseline → current run. Counts describe observed checks, not proof of correctness.</p><main>"""
        + cards
        + """</main>
<input type=search aria-label="Filter results" placeholder="Filter by test or finding" oninput="document.querySelectorAll('tbody tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase()))">
<table><thead><tr><th>Finding</th><th>Test case</th><th>Line or label</th><th>Evidence</th></tr></thead><tbody>"""
        + (table or '<tr><td colspan="4">No observed changes.</td></tr>')
        + "</tbody></table></html>"
    )


def save_group(dest, group):
    write(dest, json.dumps({"runs": group}, indent=2))


def group_at(dest):
    group = json.loads(Path(dest).read_text(encoding="utf8"))["runs"]
    if not group or any(
        s["schema"] != 1 or s["exit"] or s["ambiguous"] or not s["cases"] for s in group
    ):
        raise ValueError("Invalid snapshots")
    return group


DEMO_TEST = """import pytest
from shop import orders

@pytest.mark.parametrize("customer", ["regular", "student"])
def test_receipt(customer):
    for order in orders(customer):
        assert order["total"] == 100
"""


def demo(out):
    """Exercise the actual recorder in an isolated, disposable shop."""
    output = out / "asserttrace-demo.html"
    if output.exists():
        raise ValueError(f"{output} already exists. Use --out with another directory.")
    env = dict(
        os.environ,
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_ADDOPTS="",
        PYTEST_PLUGINS="",
    )
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "test_shop.py").write_text(DEMO_TEST, encoding="utf8")
        (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf8")
        for command, key, expected in [
            ("record", "student", 0),
            ("compare", "guest", 1),
        ]:
            (folder / "shop.py").write_text(
                "def orders(customer):\n"
                '    data = {"regular": [{"total": 100}], "'
                + key
                + '": [{"total": 100}]}\n'
                "    return data.get(customer, [])\n",
                encoding="utf8",
            )
            result = subprocess.run(
                [sys.executable, "-m", "asserttrace", command, "--", "-q"],
                cwd=folder,
                env=env,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
            if result.returncode != expected:
                raise ValueError(
                    "Demo could not verify the sample. "
                    + result.stdout[-500:]
                    + result.stderr[-500:]
                )
        reports = folder / ".asserttrace"
        report = json.loads((reports / "report.json").read_text(encoding="utf8"))
        before, after = report["before"], report["after"]
        if not (
            before["passed"] == after["passed"] == 2
            and before["observations"] == 2
            and after["observations"] == 1
            and [r["kind"] for r in report["changes"]] == ["lost"]
        ):
            raise ValueError("Unexpected demo result. No report written.")
        out.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write((reports / "report.html").read_bytes())
        print("Before   2 tests passed   2 checks ran")
        print("After    2 tests passed   1 check ran")
        print(
            "Lost: student price check at test_shop.py line",
            report["changes"][0]["line"],
        )
        print("The order list was empty, so the loop skipped the price check.")
        print("Open", output.resolve())
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="Put pytest options after --"
    )
    parser.add_argument(
        "command",
        choices=[
            "demo",
            "record",
            "compare",
            "history",
            "diff",
            "identify",
            "adapters",
        ],
    )
    parser.add_argument("--version", action="version", version="AssertTrace " + VERSION)
    parser.add_argument("--baseline", default=".asserttrace/base.json")
    parser.add_argument("--current", default=".asserttrace/current.json")
    parser.add_argument("--out", type=Path, default=Path(".asserttrace"))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument(
        "--force", action="store_true", help="replace existing baseline"
    )
    parser.add_argument("--fail-on", choices=["lost", "review", "none"], default="lost")
    tokens = sys.argv[1:]
    split = tokens.index("--") if "--" in tokens else len(tokens)
    args = parser.parse_args(tokens[:split])
    tests = tokens[split + 1 :]
    try:
        if args.command == "demo":
            return demo(
                args.out
                if "--out" in tokens or any(t.startswith("--out=") for t in tokens)
                else Path.cwd()
            )
        if args.command == "adapters":
            from importlib.metadata import distribution

            package = distribution("asserttrace")
            for name in ("asserttrace.mjs", "AssertTrace.java"):
                src = next((f for f in package.files or [] if f.name == name), None)
                path = Path(src.locate()) if src else Path(__file__).with_name(name)
                dest = args.out / name
                if dest.exists() and not args.force:
                    raise ValueError(f"{dest} exists. Use --force to replace.")
                write(dest, path.read_text(encoding="utf8"))
                print(dest)
            return 0
        if args.command == "identify":
            for line in sys.stdin:
                node = line.strip()
                if "::" in node:
                    print(identity(node), "=", node)
            return 0
        if args.repeat < 1:
            parser.error("repeat must be positive")
        history = args.out / "history"
        if args.command == "history":
            for p in sorted(history.glob("*.json")):
                print(p.stem, stats(group_at(p)[0]))
            return 0
        base = Path(args.baseline)
        paths = [
            base,
            Path(args.current),
            args.out / "report.json",
            args.out / "report.html",
        ]
        if len({p.resolve() for p in paths}) != len(paths):
            raise ValueError("Use distinct input and output files.")
        if args.command == "record":
            if base.exists() and not args.force:
                raise ValueError("Baseline exists. Use --force to replace it.")
            before = None
        else:
            before = group_at(base)
        if args.command == "diff":
            after = group_at(args.current)
        else:
            after = [run(tests) for _ in range(args.repeat)]
            save_group(
                history
                / (
                    time.strftime("%Y%m%d-%H%M%S")
                    + "-"
                    + uuid.uuid4().hex[:6]
                    + ".json"
                ),
                after,
            )
            save_group(base if before is None else args.current, after)
        if before is None:
            print("Recorded", base, stats(after[0]))
            if not stats(after[0])["observations"]:
                print("Warning: no supported passing assertions observed.")
            return 0
        if len({r.get("runtime", "pytest") for r in before + after}) != 1:
            raise ValueError("Cannot compare snapshots from different runtimes")
        rows = stable_compare(before, after)
        report = {"before": stats(before[0]), "after": stats(after[0]), "changes": rows}
        write(args.out / "report.json", json.dumps(report, indent=2))
        write(args.out / "report.html", render(report))
        print("AssertTrace", report["before"], "→", report["after"])
        for r in rows:
            print(r["kind"], r["test"], "line", r["line"], r["detail"])
        print("Report:", args.out / "report.html")
        if not report["after"]["observations"]:
            print("Warning: no supported passing assertions observed.")
        return int(
            any(
                r["kind"] == "lost"
                and args.fail_on != "none"
                or args.fail_on == "review"
                and r["kind"] not in {"new case", "new or edited"}
                for r in rows
            )
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        print("AssertTrace:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
