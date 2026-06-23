# AI Spreadsheet Copilot

A domain-independent assistant that answers natural-language questions about
**any** spreadsheet — any columns, any headers, any subject — and writes the
answer back into an Excel file. No Microsoft Excel license required.

It is the in-house replacement for Microsoft Copilot / Excel "Analyze Data":

```
User question  ->  Internal GPT (planning)  ->  Python engine (calculation)  ->  Excel report
```

## How it works

The model never touches your raw data and never does math. It only decides
*what* to do; a generic Python engine does the actual work.

```
spreadsheet.xlsx
  -> parser        turn rows into generic records (handles header-less sheets)
  -> schema        sample real values from the WHOLE sheet
  -> planner       question -> step-by-step plan   (GPT, or built-in offline planner)
  -> engine        a composable Frame pipeline (mini-pandas)
  -> report        write an "AI_Analysis" report into an .xlsx
```

There is **no domain-specific code** anywhere — no `if "Transaction Type"`,
no `if domain == "banking"`. Everything is discovered at runtime.

### Composable engine (the important part)

Every operation is `Frame -> Frame`, so steps chain without limit — including
steps that keep transforming an already-grouped table. That is what lets it
answer compositional questions like *"top 5 merchants among EBC cards with
approval rate above 80%"*:

```
filter (Card Type = EBC)
  -> group (Merchant Name, metric = approval_rate)
  -> filter (approval_rate > 80)        <- HAVING on a computed column
  -> sort (approval_rate desc)
  -> limit (5)
```

Actions: `search`, `filter`, `group` (metrics: count/sum/avg/min/max/median/**ratio**),
`distinct`, `sort`, `limit`, `compare`, `statistics`, `select`, `summary`.

## Setup (one time)

```powershell
pip install -r requirements.txt
```

## Run it

```powershell
# 1. (optional) make a test spreadsheet
python make_sample.py

# 2. ask questions
python main.py sample.xlsx "Top 10 transaction types"
python main.py sample.xlsx "Find TalentBeat_1939"
python main.py sample.xlsx "Show all EBC transactions"
python main.py sample.xlsx "Show average Amount by Region"
python main.py sample.xlsx "Compare Approved vs Declined by Card Type"
python main.py sample.xlsx "Show min max average Amount"
python main.py sample.xlsx "Summarize this spreadsheet"
```

By default the answer is written to a **new** file next to the original
(`sample_AI_Analysis.xlsx`) so your source file is never modified.

| Option | Effect |
| --- | --- |
| `--sheet "Name"` | Analyse a specific tab (default: first tab) |
| `--inplace` | Add the `AI_Analysis` tab into the original file |
| `--output path.xlsx` | Write results to a specific file |

## Run it INSIDE Excel (live integration)

The standalone tool above always works. If you also want a button and a
formula **inside Excel itself** (like Microsoft Copilot's panel), use the
xlwings integration. Windows + Microsoft Excel required.

**One-time setup:**

```powershell
pip install xlwings
xlwings addin install      # adds an "xlwings" tab to Excel's ribbon
```

Then point xlwings at this folder so Excel can find the code. In Excel, open
the **xlwings** ribbon tab and set:

- **Interpreter / Conda**: leave default if `python` is on your PATH
- **PYTHONPATH**: the full path to this project folder
- **UDF Modules**: `excel_copilot`

Click **Import Functions** once (enables the `=COPILOT()` formula).

**Two ways to use it from Excel:**

1. **Ribbon button** — type your question in cell **B1**, then click
   **Run main** on the xlwings tab. The answer (with a chart) appears in a
   new **AI_Analysis** sheet in the same workbook.

2. **Formula** — type into any cell and the answer spills into the grid:

   ```
   =COPILOT("top 5 merchants by amount")
   =COPILOT("average amount by region")
   =COPILOT("summarize this spreadsheet")
   ```

Both read whatever data you currently have open — any columns, any subject —
and never need the file saved first. The same engine powers the standalone
tool and the in-Excel version, so results are identical.

## Run it INSIDE LibreOffice Calc (live integration)

If your company uses **LibreOffice Calc**, you get the same thing as a toolbar
button with an "Enter your AI prompt" box (this is the screenshot UX). It uses
LibreOffice's built-in Python macros — no extra install, no `xlwings`.

**One-time setup:**

1. Copy `libreoffice_copilot.py` into your LibreOffice user scripts folder:
   `%APPDATA%\LibreOffice\4\user\Scripts\python` (create `Scripts\python` if missing).
2. Open that copied file and edit the one `PROJECT_DIR` line to point at this
   project folder (the folder containing `copilot/`).
3. Restart LibreOffice Calc.
4. (Optional toolbar button) **Tools → Customize → Toolbars** (or **Menus**),
   add the `ask_copilot` macro, and name it "AI assistant".

**Use it:** open any sheet, click the button (or **Tools → Macros → … →
ask_copilot**), type your question, and read the answer in the new
`AI_Analysis` sheet. Same engine as everything else, so results are identical.

## Connecting the internal GPT model

Until you set these, the tool runs fully offline with the built-in planner.
When you have the model's details, set environment variables — **no code
changes needed**:

```powershell
$env:COPILOT_LLM_BASE_URL = "https://your-internal-gpt/v1"
$env:COPILOT_LLM_API_KEY  = "your-key"
$env:COPILOT_LLM_MODEL    = "internal-gpt"
```

The connector speaks the OpenAI-compatible chat format. If your internal
model uses a different shape, the only file to adapt is
`copilot/llm/client.py`.

## Project layout

```
copilot/
  config.py             settings from environment variables
  app.py                orchestrator (formerly ask_ai)
  spreadsheet/
    parser.py           xlsx -> generic records
    schema.py           schema discovery (whole-sheet sampling)
  llm/
    client.py           internal GPT wrapper (retry + token limit)
    planner.py          GPT planner + offline planner
    summarizer.py       result -> business narrative
  engine/
    ops.py              search/filter/distinct/aggregate/statistics/compare/sort/limit
    pipeline.py         runs a multi-step plan
  dashboard/
    report.py           result -> table
    writer.py           table -> .xlsx (AI_Analysis sheet)
main.py                 command-line entry point
agent.py                terminal chat front-end
agent_gui.py            desktop chat window (Tkinter)
excel_copilot.py        live in-Excel integration (xlwings: button + =COPILOT())
libreoffice_copilot.py  live in-LibreOffice-Calc integration (macro button + prompt)
copilot/runner.py       shared engine entry point (used by both buttons)
make_sample.py          generates a test spreadsheet
```

## Offline planner vs GPT

The offline planner handles the common shapes (top-N, find, filter by value,
numeric filters, distinct, statistics, grouped metrics, compare, summary).
The internal GPT model makes intent understanding far more robust on messy,
free-form questions. The engine, results, and report are identical either way.
```
