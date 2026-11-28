"""Retake the README screenshots (docs/images/*.png) from your running AI-Hub.

Uses Playwright with the Edge or Chrome already on your computer, so nothing
big is downloaded. Pictures are 1080x675 at 2x (2160x1350 PNG), like the
existing ones. Nothing in AI-Hub is changed: for the Brain plan picture, the
plan of a task that already ran is shown as if it hadn't run yet, only inside
the screenshot browser.

    pip install playwright
    aihub                                    # in another terminal, if it isn't running
    python backend/scripts/take_screenshots.py --workspace brain-test

Options:
    --url        where AI-Hub runs (default http://127.0.0.1:8000)
    --workspace  workspace name to open (default: the first one)
    --task       text from the start of the Brain task to show (default: the
                 newest task whose plan ran with Antigravity, else the newest that ran)
    --out        output folder (default docs/images next to this repo's README)
    --only       comma-separated subset: home,new-task,brain-plan,run
"""

import argparse
import json
import sys
from pathlib import Path

try:
    from playwright.sync_api import Page, Route, sync_playwright
except ImportError:
    sys.exit("Playwright isn't installed. Run:  pip install playwright")

REPO = Path(__file__).resolve().parents[2]
SHOTS = ("home", "new-task", "brain-plan", "run")


def launch(p):
    """Edge, then Chrome, then Playwright's own Chromium (if installed)."""
    for channel in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=channel) if channel else p.chromium.launch()
        except Exception:  # noqa: BLE001 - try the next browser
            continue
    sys.exit("No browser found. Install Edge or Chrome, or run:  playwright install chromium")


def settle(page: Page, ms: int = 1800) -> None:
    """Wait for data, fonts and the entrance animations."""
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(ms)


def snap(page: Page, out: Path, name: str) -> None:
    path = out / f"{name}.png"
    page.screenshot(path=str(path))
    print(f"  saved {path.relative_to(REPO) if path.is_relative_to(REPO) else path}")


def pick_task(page: Page, wanted: str | None) -> dict:
    tasks = page.evaluate("fetch('/api/brain/tasks').then(r => r.json())")
    ran = [t for t in tasks if t.get("plan") and t.get("execution")]
    if wanted:
        ran = [t for t in tasks if t["request"].lower().startswith(wanted.lower())]
    if not ran:
        sys.exit("No Brain task with a plan that ran. Run one first, or pass --task.")

    def has_antigravity(t: dict) -> bool:
        return any(s.get("agent_id") == "antigravity" for s in (t.get("execution") or {}).get("steps", {}).values())

    return next((t for t in ran if has_antigravity(t)), ran[0])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--workspace")
    ap.add_argument("--task")
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "images")
    ap.add_argument("--only", default=",".join(SHOTS))
    args = ap.parse_args()
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    args.out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = launch(p)
        page = browser.new_page(viewport={"width": 1080, "height": 675}, device_scale_factor=2, color_scheme="dark")
        try:
            page.goto(args.url)
        except Exception:  # noqa: BLE001
            sys.exit(f"Can't open {args.url}. Is AI-Hub running? Start it with:  aihub")
        settle(page, 2500)
        print("Taking screenshots:")

        if "home" in only:
            snap(page, args.out, "home")

        # open the workspace (Manual: the new-task form)
        cards = page.locator(".ws-card")
        card = cards.filter(has_text=args.workspace) if args.workspace else cards
        if card.count() == 0:
            sys.exit(f"No workspace named {args.workspace!r}.")
        card.first.click()
        settle(page)
        if "new-task" in only:
            snap(page, args.out, "new-task")

        if only & {"brain-plan", "run"}:
            task = pick_task(page, args.task)
            page.locator(".mode-switch button").nth(1).click()   # Brain
            settle(page, 800)
            item = page.locator(".chat-item").filter(has_text=task["request"][:40])

            if "brain-plan" in only:
                # Show the plan as before it ran (only in this browser): drop the execution.
                def as_planned(route: Route) -> None:
                    response = route.fetch()
                    data = response.json()
                    data["execution"] = None
                    if data.get("plan"):
                        data["plan"]["problems"] = []
                    route.fulfill(response=response, body=json.dumps(data))

                pattern = f"**/api/brain/tasks/{task['id']}"
                page.route(pattern, as_planned)
                item.first.click()
                page.wait_for_selector(".route-map")
                settle(page, 1200)
                # "The plan" at the top, so the sticky Run bar doesn't cover the map
                page.evaluate("document.querySelector('.bt-section-title')?.scrollIntoView({block: 'start'})")
                page.wait_for_timeout(300)
                page.mouse.move(5, 660)   # no hover effects in the picture
                snap(page, args.out, "brain-plan")
                page.unroute(pattern)

            if "run" in only:
                # The task as it really is, then the run of its first Antigravity step (or the first step).
                page.locator(".mode-switch button").nth(1).click()
                page.locator(".new-task-button").click()
                settle(page, 500)
                item.first.click()
                page.wait_for_selector(".step-row")
                steps = task["execution"]["steps"]
                step_id = next((sid for sid, s in steps.items() if s.get("agent_id") == "antigravity" and s.get("run_id")),
                               next(sid for sid, s in steps.items() if s.get("run_id")))
                title = next(s["title"] for s in task["plan"]["steps"] if s["id"] == step_id)
                page.locator(".step-row").filter(has_text=title).get_by_role("button", name="Open run").click()
                page.wait_for_selector(".run-feed")
                settle(page, 2500)
                page.mouse.move(5, 660)
                snap(page, args.out, "run")

        browser.close()
    print("Done. Check the pictures, then commit docs/images.")


if __name__ == "__main__":
    main()
