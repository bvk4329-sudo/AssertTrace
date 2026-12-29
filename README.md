# AssertTrace

[![Install from PyPI](https://img.shields.io/pypi/v/asserttrace?color=137a52&label=PyPI)](https://pypi.org/project/asserttrace/)
[![Tests](https://github.com/bvk4329-sudo/AssertTrace/actions/workflows/tests.yml/badge.svg)](https://github.com/bvk4329-sudo/AssertTrace/actions/workflows/tests.yml)
[![Python versions](https://img.shields.io/pypi/pyversions/asserttrace)](https://pypi.org/project/asserttrace/)
[![License MIT](https://img.shields.io/badge/license-MIT-137a52)](https://github.com/bvk4329-sudo/AssertTrace/blob/main/LICENSE)

**Find price checks, validations and other assertions that quietly stop running inside passing pytest cases.** Compare two runs locally or in a GitHub pull request.

[**Try the playground**](https://bvk4329-sudo.github.io/AssertTrace/#play) · [Real example PR](https://github.com/bvk4329-sudo/AssertTrace-example/pull/1) · [GitHub Actions](#github-actions) · [Limitations](#limitations)

![Two shop tests pass in both runs, but the student price check disappears when the order list is empty.](https://raw.githubusercontent.com/bvk4329-sudo/AssertTrace/main/demo.gif)

## Quick start

Use Python 3.10 or newer in a virtual environment. No account or API key required.

~~~sh
python -m pip install -U asserttrace
asserttrace demo
~~~

The demo runs a temporary shop project twice and saves **asserttrace-demo.html** in your current directory. To keep an existing report, run **asserttrace demo --out new-demo**.

~~~text
Before   2 tests passed   2 checks ran
After    2 tests passed   1 check ran
Lost: student price check at test_shop.py line 7
~~~

### Why did both tests pass?

~~~python
@pytest.mark.parametrize("customer", ["regular", "student"])
def test_receipt(customer):
    for order in orders(customer):
        assert order["total"] == 100
~~~

The regular customer still has an order. The student has none, so the loop never checks a student price. The regular case still covers the line. AssertTrace compares the two customers separately.

If every customer must have an order, check that first. If empty orders are valid, the finding may be expected. [See the comparison run](https://github.com/bvk4329-sudo/AssertTrace-example/actions/runs/52462276210).

### Try your own project

In a project where pytest already works, install AssertTrace in that same environment. Save a reference run before editing the project.

~~~sh
python -m pip install -U asserttrace
asserttrace record -- -q
~~~

Change your code, or let your coding assistant make a change. Then run the same tests again.

~~~sh
asserttrace compare -- -q
~~~

Read the terminal summary or open **.asserttrace/report.html**. Automation can read **.asserttrace/report.json**. Add **.asserttrace/** to your project's .gitignore. Keep the same dependencies, test selection, parameter IDs and environment for both runs.

## How it works

The pytest plugin observes successful rewritten Python assertions during the test body. It matches direct assertions by their parsed expression and occurrence within each test case. Moving a check to another line usually preserves the match. Each parameter combination gets a separate result. Record and compare run pytest in a fresh process with isolated bytecode caches.

| Finding | How to interpret it |
| --- | --- |
| lost | A previously observed assertion ran zero times in a still-passing case. Check empty inputs, early returns and conditional branches. |
| count changed | Check how many inputs the test received. A change can be legitimate. |
| removed or edited / new or edited | Review the expression change. AssertTrace cannot infer whether it became weaker. |
| missing case / new case | Check selection, removal or renaming. A suggested rename is a guess based on matching expressions. |
| status changed | A case changed between passing, skipped or expected failure states. |
| unstable | Repeated runs disagreed. This case is excluded from definite losses. |
| helper absent | A helper check no longer appears. Compare the helper and its callers. Use the review policy to flag this. |
| limited observation | Some events could not be mapped to direct assertions. Review helper calls manually. |

### Commands

~~~sh
asserttrace record --repeat 3 --force -- -q
asserttrace compare --repeat 3 --fail-on review -- -q
asserttrace history
asserttrace diff --baseline .asserttrace/base.json --current .asserttrace/current.json
pytest --collect-only -q | asserttrace identify
~~~

- **record** refuses to overwrite the baseline without **--force**. A failed pytest run leaves it intact.
- **compare** records the current run, then compares. **diff** reads two saved files without running code.
- **history** lists saved snapshots by local time. Use any two history files with **diff**. Delete old files yourself when no longer needed.
- **identify** maps hashed parameter labels to readable pytest IDs locally. Its output may be sensitive.
- **--repeat** checks stability within each set of runs. Summary totals come from the first run in each set.
- **--out** sets the report and history directory. Set **--baseline** and **--current** separately for custom snapshot paths.
- Pass pytest arguments after **--**, for example **-- -n 2 -q** with pytest-xdist installed. Avoid retries and duplicate node IDs.

| Exit | Meaning |
| --- | --- |
| 0 | No finding selected by the policy |
| 1 | Policy triggered. The default **lost** flags lost assertions. **review** also flags other changes except additions. **none** is informational. |
| 2 | Failed or empty test run, invalid input or command error. Ignore older reports after an error. |

## JavaScript and Java

These adapters use explicit named checks. They do not automatically intercept existing Jest or JUnit assertions. Install the Python package for comparison, then run **asserttrace adapters --out .** in an empty directory to copy both source files. Use Node.js 18+ or a JDK 17+. Both examples expect a fresh output filename on each run.

Save this example as **shop.mjs**.

~~~js
import { AssertTrace } from "./asserttrace.mjs";
const trace = new AssertTrace();
const orders = process.argv[2] === "before" ? [100] : [];
await trace.test("student", ["total"], check => {
  for (const price of orders) check("total", price === 100);
});
trace.save(process.argv[3]);
~~~

~~~sh
node shop.mjs before first.json
node shop.mjs after second.json
asserttrace diff --baseline first.json --current second.json
~~~

Or save this example as **Shop.java**.

~~~java
import java.nio.file.Path;
import java.util.List;

public class Shop {
    public static void main(String[] args) throws Exception {
        var trace = new AssertTrace();
        var orders = args[0].equals("before") ? List.of(100) : List.<Integer>of();
        trace.test("student", List.of("total"), check -> {
            for (int price : orders) check.verify("total", price == 100);
        });
        trace.save(Path.of(args[1]));
    }
}
~~~

~~~sh
javac Shop.java AssertTrace.java
java Shop before java-first.json
java Shop after java-second.json
asserttrace diff --baseline java-first.json --current java-second.json
~~~

Each example should report one lost check and exit with code 1. Declare expected checks up front. Never catch and ignore check failures. Use sequential runs with stable, public labels containing letters, digits, periods, underscores or hyphens. Labels are stored in plain text. The line column displays the check label for these adapters. Compare snapshots from the same runtime.

## GitHub Actions

The included composite action checks out both revisions of a pull request on Linux. It runs pytest at both roots, writes a summary on the workflow run and uploads the HTML and JSON reports. Choose **fail-on: none** for an informational first run or **fail-on: lost** to fail on a disappeared direct assertion. The workflow summary and **asserttrace-results** artifact contain the findings. Use a disposable GitHub-hosted runner with read-only permissions. Install matching test dependencies first. This example assumes your code is importable directly from each checkout.

~~~yaml
name: Check assertions
on: pull_request
permissions:
  contents: read
jobs:
  compare:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      # Install any dependencies your tests need here.
      - uses: bvk4329-sudo/AssertTrace@v0.3.0
        with:
          fail-on: lost
~~~

Pin the action to a reviewed commit for production. For projects with different dependency sets, use separate isolated jobs and compare their snapshots with **diff**. Never run untrusted code with secrets or privileged pull_request_target permissions. Both checkouts in the example share a runner. For independent review, keep the trusted baseline on a separate runner. The example is a diagnostic aid and cannot prevent deliberate tampering.

## Limitations

- Counts measure observation, not correctness. Tests can still make wrong assertions. No automatic source edits.
- Supports direct rewritten Python assert statements in pytest test bodies. Rewritten helper functions inside the project are matched by file, function name, expression and occurrence. Their checks only appear once observed. A missing helper event can mean an edit or a skipped call. Fixture assertions, unittest assertion methods, pytest.raises, plain imported modules without assertion rewriting and multiple assertions on one line can be invisible or ambiguous.
- Reordering identical expressions, changing parameter IDs, plugins or decorators can change matches. Use consistent versions. No guarantee of detection in unsupported configurations.
- No network service or AI key is required for local comparison. Snapshots include test paths, names, counts and fingerprints. Parameter IDs are hashed, not encrypted. Assertion values and explanations are not saved by the recorder. Pytest itself may print sensitive output. Inspect reports before sharing.
- Running tests executes project code. Only use trusted inputs and isolated runners. History is local and unsigned.

## Benchmark notes

On unchanged upstream code, the initial 0.2.0 comparison recorded 19,007 cases with no differences between the paired runs. These are repeatability checks. They do not measure bug detection rates. Timing includes command startup on one Linux machine with Python 3.12 and pytest 8.2.2.

| Source distribution | Scope | Cases | Plain pytest | Record | Compare |
| --- | --- | ---: | ---: | ---: | ---: |
| packaging 24.2 | tests/test_version.py | 18,060 | 19.72s | 23.61s | 25.94s |
| Click 8.1.8 | tests | 650 | 2.14s | 4.30s | 3.74s |
| ItsDangerous 2.2.0 | tests | 297 | 1.22s | 3.51s | 3.01s |

Click included 21 skips and one expected failure. The recorder adds overhead, especially for small suites. To reproduce, extract the PyPI source archives, install test dependencies, put the project’s src directory on PYTHONPATH, set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, and run pytest, record and compare with the same scope and -q.

## Contributing

~~~sh
python -m pip install -e . pytest-xdist
python -m pytest -q
~~~

If AssertTrace helped, a GitHub star helps others find it. [Report a missed check or false alarm](https://github.com/bvk4329-sudo/AssertTrace/issues/new). Include a small synthetic reproduction, the expected outcome and Python and pytest versions. Please leave private test data out of issues. Improvements to helper support, performance measurements and real-world examples are especially welcome.

[MIT license](LICENSE)
