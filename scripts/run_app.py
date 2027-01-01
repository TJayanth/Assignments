"""Start the reviewer screen on this machine only. Needs what run_agent.py needs."""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"  # nothing leaves the machine

from generate_data import DEFAULT_DB, load_cases  # noqa: E402
from triage import ui  # noqa: E402
from triage.memory import Memory  # noqa: E402
from triage.retrieval import DocumentIndex  # noqa: E402
from triage.review import Desk  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--memory", type=Path, default=ROOT / "generated" / "memory.db",
                        help="delete this file to start with no reviewer history")
    parser.add_argument("--cases", type=Path, default=ROOT / "generated" / "cases" / "app")
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error(f"{args.db} is missing: run scripts/generate_data.py first")

    desk = Desk(args.db, args.cases, Memory(args.memory), DocumentIndex())
    screen = ui.build(desk, load_cases()["date"])
    # Gradio's run history would keep the report as typed, before masking, in the browser.
    screen.launch(server_name="127.0.0.1", server_port=args.port, share=False,
                  max_file_size="10mb", run_history=False, footer_links=[])


if __name__ == "__main__":
    main()
