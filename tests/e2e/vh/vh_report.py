"""The step table of a virtual-handheld run: one row per step, PASS / FAIL / SKIP / INFO, written as results.json and a Markdown table, exit 1 on any FAIL.
Steps come from this module (`Report.add`) and from the browser drivers (`install-steps.json`, `connect-steps.json`, parsed by `from_browser`)."""
import json
import os
import time

PASS, FAIL, SKIP, INFO = "PASS", "FAIL", "SKIP", "INFO"


class Report:
    def __init__(self):
        self.rows = []
        self.t0 = time.time()

    def add(self, phase, step, status, detail="", evidence=""):
        assert status in (PASS, FAIL, SKIP, INFO), status
        self.rows.append({"phase": phase, "step": step, "status": status, "detail": str(detail)[:300], "evidence": evidence, "t": round(time.time() - self.t0, 1)})
        print(f"{status:<5} [{phase}] {step}" + (f"  ({str(detail)[:140]})" if detail else ""), flush=True)
        return status == PASS

    def check(self, phase, step, ok, detail="", evidence=""):
        return self.add(phase, step, PASS if ok else FAIL, detail, evidence)

    def from_browser(self, phase, path):
        """Rows from a driver's `{steps: [{id, ok, detail, shot}]}` file; a driver that died before writing it is one FAIL row."""
        try:
            with open(path) as f:
                steps = json.load(f)["steps"]
        except (OSError, ValueError, KeyError):
            return self.add(phase, "browser driver produced no steps", FAIL, os.path.basename(path))
        for s in steps:
            self.add(phase, s["id"], SKIP if s.get("skip") else PASS if s["ok"] else FAIL, s.get("detail", ""), s.get("shot", ""))
        return all(s["ok"] for s in steps)

    def counts(self):
        c = {PASS: 0, FAIL: 0, SKIP: 0, INFO: 0}
        for r in self.rows:
            c[r["status"]] += 1
        return c

    @property
    def exit_code(self):
        return 1 if any(r["status"] == FAIL for r in self.rows) else 0

    def markdown(self, title="Virtual handheld run"):
        c = self.counts()
        out = [f"# {title}", "", f"{c[PASS]} pass, {c[FAIL]} fail, {c[SKIP]} skipped, {c[INFO]} notes", "", "| # | Phase | Step | Result | Detail |", "|---|---|---|---|---|"]
        for i, r in enumerate(self.rows, 1):
            d = r["detail"].replace("|", "/").replace("\n", " ")
            out.append(f"| {i} | {r['phase']} | {r['step']} | {r['status']} | {d} |")
        return "\n".join(out) + "\n"

    def steps_table(self, title="Install flow end to end"):
        """The table of docs/install-flow-e2e.md: one row per step with what was expected (the step's own wording), what was seen, the result and the time into the run."""
        c = self.counts()
        mark = {PASS: "pass", FAIL: "FAIL", SKIP: "blocked", INFO: "note"}
        out = ["| Step | Phase | Expected | Seen | Result | Time (s) |", "|---|---|---|---|---|---|"]
        for i, r in enumerate(self.rows, 1):
            seen = r["detail"].replace("|", "/").replace("\n", " ") or "-"
            out.append(f"| {i} | {r['phase']} | {r['step'].replace('|', '/')} | {seen} | {mark[r['status']]} | {r.get('t', '')} |")
        return f"{c[PASS]} pass, {c[FAIL]} fail, {c[SKIP]} blocked, {c[INFO]} notes\n\n" + "\n".join(out) + "\n"

    def save(self, outdir, title="Virtual handheld run"):
        with open(os.path.join(outdir, "results.json"), "w") as f:
            json.dump({"counts": self.counts(), "rows": self.rows}, f, indent=1)
        with open(os.path.join(outdir, "results.md"), "w") as f:
            f.write(self.markdown(title))
