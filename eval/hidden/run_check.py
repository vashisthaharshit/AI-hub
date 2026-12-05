"""Run one hidden check inside a project folder (the current directory).

    python -B run_check.py TASK CHECK     -> exit 0 when it passes
    python -B run_check.py --list TASK    -> print the check names
"""

import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(HERE))
    import checks  # noqa: E402 (hidden checks live next to this file)

    if argv[:1] == ["--list"]:
        print("\n".join(checks.CHECKS[argv[1]]))
        return 0
    task, name = argv
    sys.path.insert(0, str(Path.cwd()))   # the project under test wins over anything else
    try:
        checks.CHECKS[task][name]()
    except Exception:
        print(f"FAIL {task}/{name}")
        traceback.print_exc(limit=3, file=sys.stdout)
        return 1
    print(f"PASS {task}/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
