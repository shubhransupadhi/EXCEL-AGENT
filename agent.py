"""Interactive agent -- a conversational window for the Copilot.

Load a spreadsheet once, then chat with it. The session remembers the
conversation, so follow-up questions refine the previous answer.

    python agent.py "yourfile.xlsx"
    python agent.py                 (it will ask for the file path)

Inside the chat:
    <just type a question>      e.g. Top 10 transaction types
    save [path.xlsx]            write the last answer to an .xlsx report
    context                     show what the agent currently remembers
    open <file.xlsx>            load a different spreadsheet
    help                        show this help
    exit                        quit
"""

from __future__ import annotations

import argparse
import sys

from copilot.session import CopilotSession

HELP = """Commands:
  <question>          ask anything about the sheet (e.g. "Find TalentBeat_1939")
  save [path.xlsx]    save the last answer as an Excel report
  context             show the agent's current memory of this conversation
  open <file.xlsx>    load a different spreadsheet
  help                show this help
  exit                quit

Follow-ups: start with "now"/"also"/"and" or mention "those/these/them" to
refine the previous answer, e.g.  ->  "now only the EBC ones"."""


def _render(turn) -> None:
    print()
    print(f"copilot | {turn.plan.get('intent', '')}"
          + ("  (follow-up)" if turn.followup else ""))
    print("-" * 60)
    print(turn.narrative)
    print("-" * 60)
    print(turn.table_title + ":")
    for i, row in enumerate(turn.table[:12]):
        print("  " + " | ".join(str(c) for c in row))
        if i == 0:
            print("  " + "-" * 40)
    if len(turn.table) > 12:
        print(f"  ... ({len(turn.table) - 1} rows total)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Interactive AI Spreadsheet agent")
    parser.add_argument("file", nargs="?", help="Path to the .xlsx spreadsheet")
    parser.add_argument("--sheet", default=None, help="Sheet name to analyse")
    args = parser.parse_args(argv)

    # Make console output safe for any characters in the data (Windows
    # consoles default to a limited codepage that crashes on e.g. box chars
    # or currency symbols).
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    path = args.file or input("Path to .xlsx file: ").strip().strip('"')

    try:
        session = CopilotSession(path, args.sheet)
    except FileNotFoundError:
        print(f"File not found: {path}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"Could not open the spreadsheet: {exc}", file=sys.stderr)
        return 1

    print("=" * 60)
    print("AI Spreadsheet Copilot - interactive agent")
    print("=" * 60)
    print(session.context_summary())
    print('\nType a question, or "help". Type "exit" to quit.')

    while True:
        try:
            q = input("\nyou > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return 0

        if not q:
            continue
        low = q.lower()

        if low in ("exit", "quit", ":q"):
            print("Goodbye.")
            return 0
        if low in ("help", "?"):
            print(HELP)
            continue
        if low in ("context", "memory"):
            print(session.context_summary())
            continue
        if low.startswith("save"):
            parts = q.split(maxsplit=1)
            out = parts[1].strip().strip('"') if len(parts) > 1 else None
            try:
                saved = session.save_last(output=out)
                print(f"Saved report to: {saved}")
            except ValueError as exc:
                print(exc)
            continue
        if low.startswith("open "):
            target = q[5:].strip().strip('"')
            try:
                session.load(target)
                print(f"Loaded {target}")
                print(session.context_summary())
            except Exception as exc:  # noqa: BLE001
                print(f"Could not open {target}: {exc}")
            continue

        try:
            turn = session.ask(q)
            _render(turn)
        except Exception as exc:  # noqa: BLE001
            print(f"Sorry, I couldn't answer that: {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
