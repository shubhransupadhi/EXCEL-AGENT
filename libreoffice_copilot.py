"""Run the AI Spreadsheet Copilot INSIDE LibreOffice Calc.

This is the LibreOffice equivalent of `excel_copilot.py` -- it adds an "AI
Assistant" action that pops up an "Enter your AI prompt" box (exactly like the
toolbar button in the reference screenshot), runs the SAME engine on whatever
sheet you currently have open, and writes the answer into an "AI_Analysis"
sheet in the same document. Your original data is never modified.

It reuses `copilot.runner.analyse`, so the LibreOffice button, the Excel button,
and the standalone tool all share one brain.

--------------------------------------------------------------------------
INSTALL (one time)
--------------------------------------------------------------------------
1. Find your LibreOffice user "python scripts" folder. On Windows it is:
       %APPDATA%\\LibreOffice\\4\\user\\Scripts\\python
   Create that 'Scripts\\python' folder if it doesn't exist, then copy THIS
   file into it.
2. Edit the PROJECT_DIR line below so it points at this project folder (the
   folder that contains the 'copilot' package). It is the only line to change.
3. Restart LibreOffice Calc. The macro now appears under:
       Tools > Macros > Organize Macros > Python... > (this file) > ask_copilot
4. (Optional, to get the toolbar button from the screenshot)
   Tools > Customize > Toolbars (or Menus) > add the 'ask_copilot' macro and
   give it the name "AI assistant".

--------------------------------------------------------------------------
USE
--------------------------------------------------------------------------
Open any spreadsheet, click the button (or run the macro), type a question
("top 5 merchants by amount", "average amount by region", "summarize this
sheet"), and read the answer in the new AI_Analysis sheet.
"""

import os
import sys

# >>> EDIT THIS to the folder that contains the 'copilot' package <<<
PROJECT_DIR = r"C:\Users\KIIT\Desktop\AGENT REPLACER"

if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

RESULT_SHEET = "AI_Analysis"


# --------------------------------------------------------------------------
# Macro entry point (this is the name you bind to the toolbar button).
# --------------------------------------------------------------------------

def ask_copilot(*args):
    """Prompt for a question, run the copilot on the open sheet, show results."""
    doc = XSCRIPTCONTEXT.getDocument()  # noqa: F821 - injected by LibreOffice
    ctx = XSCRIPTCONTEXT.getComponentContext()  # noqa: F821

    try:
        sheet = doc.CurrentController.ActiveSheet
    except Exception:
        _msgbox("Open a spreadsheet first.")
        return

    question = _ask_question("Enter your AI prompt:")
    if not question or not question.strip():
        return  # user cancelled or left it blank

    try:
        rows = _read_used_grid(sheet)
        from copilot.runner import analyse
        result = analyse(rows, question.strip())
    except Exception as exc:  # noqa: BLE001 - report cleanly inside Calc
        _msgbox("Copilot error:\n\n%s" % exc)
        return

    _write_results(doc, question.strip(), result)


g_exportedScripts = (ask_copilot,)  # only expose the entry point in the macro list


# --------------------------------------------------------------------------
# Reading the open sheet.
# --------------------------------------------------------------------------

def _read_used_grid(sheet):
    """Return the sheet's used area as a list of rows (list of cell values)."""
    cursor = sheet.createCursor()
    cursor.gotoStartOfUsedArea(False)
    cursor.gotoEndOfUsedArea(True)
    addr = cursor.RangeAddress
    rng = sheet.getCellRangeByPosition(
        addr.StartColumn, addr.StartRow, addr.EndColumn, addr.EndRow
    )
    # getDataArray returns numbers as float, text as str, empty cells as "".
    return [list(row) for row in rng.getDataArray()]


# --------------------------------------------------------------------------
# Writing the answer into a new sheet.
# --------------------------------------------------------------------------

def _write_results(doc, question, result):
    sheets = doc.Sheets
    if sheets.hasByName(RESULT_SHEET):
        sheets.removeByName(RESULT_SHEET)
    sheets.insertNewByName(RESULT_SHEET, 0)
    sheet = sheets.getByName(RESULT_SHEET)

    def put(col, row, value):
        sheet.getCellByPosition(col, row).setString(str(value))

    engine = "Internal GPT model" if result["engine"] == "gpt" else "Offline planner"
    put(0, 0, "AI Spreadsheet Copilot")
    put(0, 2, "Question"); put(1, 2, question)
    put(0, 3, "Planner"); put(1, 3, engine)
    put(0, 5, "Analysis"); put(0, 6, result["narrative"])
    put(0, 8, result["title"])

    table = result["table"]
    start = 9
    if table:
        ncols = max(len(r) for r in table)
        data = []
        for r in table:
            padded = list(r) + [""] * (ncols - len(r))
            data.append(tuple(_cell(v) for v in padded))
        rng = sheet.getCellRangeByPosition(0, start, ncols - 1, start + len(data) - 1)
        rng.setDataArray(tuple(data))

    try:
        doc.CurrentController.setActiveSheet(sheet)
    except Exception:
        pass


def _cell(value):
    """setDataArray accepts float for numbers and str for everything else."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return float(value)
    return str(value)


# --------------------------------------------------------------------------
# Tiny dialog helpers (input box + message box), matching the screenshot.
# --------------------------------------------------------------------------

def _ask_question(prompt):
    """Show an input box and return the typed text (or '' if cancelled)."""
    try:
        from scriptforge import CreateScriptService
        bas = CreateScriptService("Basic")
        answer = bas.InputBox(prompt, "AI Assistant", "")
        return answer or ""
    except Exception:
        return _ask_question_awt(prompt)


def _msgbox(text, title="AI Assistant"):
    try:
        from scriptforge import CreateScriptService
        CreateScriptService("Basic").MsgBox(text, 0, title)
    except Exception:
        pass  # never let a dialog failure crash the macro


def _ask_question_awt(prompt):
    """Fallback input box built directly with UNO awt (no ScriptForge)."""
    import uno  # noqa: F401 - ensures the UNO bridge is loaded
    ctx = XSCRIPTCONTEXT.getComponentContext()  # noqa: F821
    smgr = ctx.ServiceManager

    dialog_model = smgr.createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialogModel", ctx)
    dialog_model.Width, dialog_model.Height = 220, 70
    dialog_model.Title = "AI Assistant"

    label = dialog_model.createInstance("com.sun.star.awt.UnoControlFixedTextModel")
    label.PositionX, label.PositionY, label.Width, label.Height = 6, 6, 208, 12
    label.Label = prompt
    dialog_model.insertByName("lbl", label)

    edit = dialog_model.createInstance("com.sun.star.awt.UnoControlEditModel")
    edit.PositionX, edit.PositionY, edit.Width, edit.Height = 6, 22, 208, 14
    dialog_model.insertByName("txt", edit)

    ok = dialog_model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    ok.PositionX, ok.PositionY, ok.Width, ok.Height = 60, 46, 45, 16
    ok.Label, ok.PushButtonType = "OK", 1  # 1 = OK
    dialog_model.insertByName("ok", ok)

    cancel = dialog_model.createInstance("com.sun.star.awt.UnoControlButtonModel")
    cancel.PositionX, cancel.PositionY, cancel.Width, cancel.Height = 112, 46, 45, 16
    cancel.Label, cancel.PushButtonType = "Cancel", 2  # 2 = Cancel
    dialog_model.insertByName("cancel", cancel)

    dialog = smgr.createInstanceWithContext(
        "com.sun.star.awt.UnoControlDialog", ctx)
    dialog.setModel(dialog_model)
    toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
    dialog.setVisible(False)
    dialog.createPeer(toolkit, None)

    result = dialog.execute()  # 1 = OK, 0 = Cancel
    text = dialog.getControl("txt").getText() if result == 1 else ""
    dialog.dispose()
    return text
