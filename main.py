"""Entry point: desktop GUI, offline demo, or a headless search."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from designations.demo import DemoContext, demo_store  # noqa: E402
from designations.exporter.files import export_assignments  # noqa: E402
from designations.scraper.search import search_assignments  # noqa: E402


def run_headless(export: str | None) -> int:
    """Run both demo searches and print the results, without opening a window."""
    demo, store = DemoContext(), demo_store()
    data = store.load()
    found = []
    for kind in ("ARBITRO", "UDC"):
        result = search_assignments(
            demo.date_from, store.people_as_objects(data), data["competitions"], data["groups"],
            request_delay_seconds=0, person_kind=kind, end_date_str=demo.date_to,
            client_factory=demo.client_factory,
        )
        found += result.assignments
        for a in result.assignments:
            print(f"{a.game.date_text} {a.game.time_text} | {a.competition_name} | {a.role} | "
                  f"{a.person.display_name} | {a.game.home} - {a.game.away}")
    if export:
        print(f"Exported: {export_assignments(found, export)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and start the GUI or the headless demo."""
    parser = argparse.ArgumentParser(description="FIP designation finder")
    parser.add_argument("--demo", action="store_true", help="use the fictional data in sample_data/, no network")
    parser.add_argument("--no-gui", action="store_true", help="print demo results to the console (requires --demo)")
    parser.add_argument("--export", metavar="FILE", help="with --no-gui, write results to a .csv or .json file")
    args = parser.parse_args(argv)
    if args.no_gui:
        if not args.demo:
            parser.error("--no-gui is only available together with --demo")
        return run_headless(args.export)

    from designations.gui.app import run
    if args.demo:
        run(demo_store(), DemoContext())
    else:
        run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
