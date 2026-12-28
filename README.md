# AssertTrace

**Find checks that quietly stop running inside passing Python tests.**

[Interactive demo](https://bvk4329-sudo.github.io/AssertTrace/) · [Quick start](#quick-start) · [How it works](#how-it-works) · [GitHub Actions](#github-actions) · [Limitations](#limitations)

Python 3.10+ · pytest 8.2–9.x · MIT · Release candidate 0.2.0

A shop returns no orders for students after a code change. Both customer tests still pass because the loop runs zero times for students. A regular customer still reaches the same line, so the coverage report can stay at 100%.

~~~python
@pytest.mark.parametrize("customer", ["regular", "student"])
def test_receipt(customer):
    for order in orders(customer):
        assert order["total"] == 100
~~~

| Result in the included demo | Original | After change |
| --- | ---: | ---: |
| Passing tests | 2 | 2 |
| Regular customer checks | 1 | 1 |
| Student checks | 1 | **0** |

AssertTrace points to the test and line that lost a check. If a customer must have orders, check that the list is nonempty before testing each order.

## Quick start

Use a virtual environment with Python 3.10 or newer. Only run tests in projects you trust. The demo uses a temporary folder.

~~~sh
git clone https://github.com/bvk4329-sudo/AssertTrace.git
cd AssertTrace
python -m pip install .
python demo.py
~~~

Open **asserttrace-demo.html** in your browser. Filter by **lost** to see the missing check. The demo leaves any existing report untouched.

### Try your own project

In a project where pytest already works, install AssertTrace in that same environment. Save a reference run before editing the project.

~~~sh
python -m pip install git+https://github.com/bvk4329-sudo/AssertTrace.git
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

The included composite action checks out both revisions of a pull request on Linux. It runs pytest at both roots, writes a summary on the workflow run and uploads the HTML and JSON reports. Use a disposable GitHub-hosted runner with read-only permissions. Install matching test dependencies first. This example assumes your code is importable directly from each checkout.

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
      - uses: bvk4329-sudo/AssertTrace@main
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

## Contributing

~~~sh
python -m pip install -e . pytest-xdist
python -m pytest -q
~~~

Include a small synthetic reproduction, the expected outcome and Python and pytest versions. Please leave private test data out of issues. Improvements to helper support, performance measurements and real-world examples are especially welcome.

[MIT license](LICENSE)
