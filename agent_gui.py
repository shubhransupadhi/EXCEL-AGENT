"""Desktop window for the Copilot -- a clickable chat interface.

A simple graphical agent window (no command line needed): pick a spreadsheet,
type questions, read answers, and save a report. It is a thin shell around
CopilotSession, so it shares the exact same engine as the CLI and the
terminal agent.

    python agent_gui.py

Uses Tkinter, which ships with standard Python -- no extra install needed.
"""

from __future__ import annotations

import os

from copilot.session import CopilotSession


class CopilotWindow:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import filedialog, scrolledtext

        self.tk = tk
        self.filedialog = filedialog
        self.root = root
        self.session = None

        root.title("AI Spreadsheet Copilot")
        root.geometry("780x620")

        # --- top bar: file picker -----------------------------------------
        top = tk.Frame(root, padx=10, pady=8)
        top.pack(fill="x")
        tk.Button(top, text="Open spreadsheet…", command=self.open_file).pack(side="left")
        self.file_label = tk.Label(top, text="No file loaded", anchor="w", fg="#555")
        self.file_label.pack(side="left", padx=10)
        tk.Button(top, text="Save report", command=self.save_report).pack(side="right")

        # --- transcript ---------------------------------------------------
        self.transcript = scrolledtext.ScrolledText(
            root, wrap="word", state="disabled", font=("Consolas", 10)
        )
        self.transcript.pack(fill="both", expand=True, padx=10, pady=4)
        self.transcript.tag_config("you", foreground="#1F3864", font=("Consolas", 10, "bold"))
        self.transcript.tag_config("copilot", foreground="#2E7D32", font=("Consolas", 10, "bold"))
        self.transcript.tag_config("muted", foreground="#888")

        # --- input bar ----------------------------------------------------
        bottom = tk.Frame(root, padx=10, pady=8)
        bottom.pack(fill="x")
        self.entry = tk.Entry(bottom, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _e: self.send())
        tk.Button(bottom, text="Ask", command=self.send).pack(side="left", padx=6)

        self._say(
            "muted",
            "Welcome. Click 'Open spreadsheet…' to load a file, then ask a "
            "question such as 'Top 10 transaction types' or 'Find TalentBeat_1939'.",
        )

    # -- helpers -----------------------------------------------------------

    def _say(self, tag, text, prefix=None):
        self.transcript.configure(state="normal")
        if prefix:
            self.transcript.insert("end", prefix, tag)
        self.transcript.insert("end", text + "\n\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def open_file(self):
        path = self.filedialog.askopenfilename(
            title="Choose a spreadsheet",
            filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.session = CopilotSession(path)
        except Exception as exc:  # noqa: BLE001
            self._say("muted", f"Could not open the file: {exc}")
            return
        self.file_label.config(text=os.path.basename(path))
        s = self.session.schema
        self._say(
            "muted",
            f"Loaded {os.path.basename(path)} — {s['row_count']} rows, "
            f"{len(self.session.headers)} columns. Planner: {self.session.engine_label}.",
        )

    def send(self):
        q = self.entry.get().strip()
        if not q:
            return
        if self.session is None:
            self._say("muted", "Please open a spreadsheet first.")
            return
        self.entry.delete(0, "end")
        self._say("you", q, prefix="you  ")
        try:
            turn = self.session.ask(q)
        except Exception as exc:  # noqa: BLE001
            self._say("muted", f"Sorry, I couldn't answer that: {exc}")
            return
        self._say("copilot", self._format_turn(turn), prefix="copilot  ")

    def save_report(self):
        if self.session is None or not self.session.history:
            self._say("muted", "Ask a question first, then save its report.")
            return
        path = self.filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel files", "*.xlsx")],
            title="Save analysis report",
        )
        if not path:
            return
        saved = self.session.save_last(output=path)
        self._say("muted", f"Saved report to {saved}")

    @staticmethod
    def _format_turn(turn) -> str:
        lines = [turn.narrative, "", turn.table_title + ":"]
        for i, row in enumerate(turn.table[:12]):
            lines.append("   " + " | ".join(str(c) for c in row))
            if i == 0:
                lines.append("   " + "-" * 36)
        if len(turn.table) > 12:
            lines.append(f"   ... ({len(turn.table) - 1} rows total)")
        return "\n".join(lines)


def main():
    import tkinter as tk

    root = tk.Tk()
    CopilotWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
