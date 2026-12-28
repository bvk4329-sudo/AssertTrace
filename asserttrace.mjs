// Explicit check instrumentation for Node.js, using only built-in modules.
import { writeFileSync } from "node:fs";

const label = /^[a-zA-Z0-9_.-]{1,120}$/;
export class AssertTrace {
  #cases = Object.create(null);
  #failed = false;

  async test(name, checks, body) {
    if (typeof name !== "string" || !label.test(name) || this.#cases[name] ||
        !Array.isArray(checks) || checks.length === 0 || new Set(checks).size !== checks.length ||
        checks.some(k => typeof k !== "string" || !label.test(k))) {
      this.#failed = true;
      throw new Error("Use unique, public case and check labels");
    }
    const entries = Object.create(null);
    for (const id of checks) entries[id] = { line: id, hits: 0 };
    const record = this.#cases[name] = { status: "incomplete", checks: entries, unmapped: 0 };
    const check = (id, ok) => {
      if (record.status !== "incomplete" || !Object.hasOwn(entries, id) || ok !== true) {
        this.#failed = true;
        throw new Error("Failed or undeclared check");
      }
      entries[id].hits++;
    };
    await body(check);
    record.status = "passed";
  }

  save(path) {
    const cases = Object.values(this.#cases);
    if (this.#failed || !cases.length || cases.some(c => c.status !== "passed"))
      throw new Error("Incomplete run");
    writeFileSync(path, JSON.stringify({ runs: [{
      schema: 1, exit: 0, time: Math.floor(Date.now()/1000),
      ambiguous: false, cases: this.#cases, runtime: "node"
    }]}), {flag:"wx"});
  }
}
