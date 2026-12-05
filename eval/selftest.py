"""Prove the suite is fair: on the starting project each task fails some hidden checks,
and with the reference solution every hidden check and the project's own tests pass.

    python eval/selftest.py            (all tasks)
    python eval/selftest.py coupons    (one task)
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evalkit  # noqa: E402


def main(selected):
    tasks = evalkit.load_tasks()["tasks"]
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        base = evalkit.make_project(Path(tmp) / "base")
        passed, out = evalkit.run_visible_tests(base)
        print(f"starting project: own tests {'pass' if passed else 'FAIL'}")
        ok &= passed
        for name in selected or tasks:
            checks = evalkit.check_names(name)
            before = [evalkit.run_check(base, name, c)[0] for c in checks]
            solved = evalkit.make_project(Path(tmp) / name, solution=name)
            after = [evalkit.run_check(solved, name, c) for c in checks]
            tests_ok, tests_out = evalkit.run_visible_tests(solved)
            allowed = tasks[name]["allowed_paths"]
            stray = evalkit.unrelated_paths(evalkit.changed_paths(solved), allowed)
            good = all(p for p, _ in after) and tests_ok and not stray and not all(before)
            ok &= good
            print(f"{'OK ' if good else 'BAD'} {name:14} start {sum(before)}/{len(checks)} -> "
                  f"solution {sum(p for p, _ in after)}/{len(checks)}, own tests {'pass' if tests_ok else 'FAIL'}"
                  + (f", outside allowed paths: {stray}" if stray else ""))
            for (passed, out), check in zip(after, checks):
                if not passed:
                    print(f"    {check}: {out}")
            if not tests_ok:
                print("    " + tests_out.replace("\n", "\n    "))
    print("ALL GOOD" if ok else "PROBLEMS FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
