# Tasker Web App

A tiny task progress dashboard. Pure Python standard library — no `pip install` needed.
Works on Windows and Linux with Python 3.8+.

<img width="2756" height="1592" alt="image" src="https://github.com/user-attachments/assets/41e92f50-ad2d-454c-9767-ef8026739bd5" />

# Run
Download the Repo and follow:

## on Windows:
Click on
```
run.bat
```

## Linux / macOS:

```
chmod +x run.sh
./run.sh
```

Or directly on either OS: `python server.py` (use `python3` on Linux).

Then open http://localhost:8000

## Configuration

Settings live in `config.json` next to `server.py`. Restart the server after changing it.

| Key              | Default       | Meaning                                         |
|------------------|---------------|-------------------------------------------------|
| `app_name`       | `Tracker`     | Name shown in the header and browser tab        |
| `version`        | `1.0.0`       | Version shown next to the name                  |
| `passcode`       | `2010`        | Passcode that unlocks deleting tasks            |
| `host`           | `127.0.0.1`   | Use `0.0.0.0` to allow other machines           |
| `port`           | `8000`        | Port to listen on                               |
| `increment_step` | `1`           | How much each + / − click adds or removes       |
| `page_size`      | `25`          | Tasks shown per page in the list                |

Overrides: `--host` / `--port` flags or `HOST` / `PORT` env vars win over the file.
`TRACKER_CONFIG` points to a different config file, `TASKS_FILE` to a different data file.


## Usage

- Enter a task name, total number (e.g. 400) and estimated days, then **Add task**.
- Click **+** to add 1 to the count; the percentage and bar update (1 click on a 400 task = +0.25%).
- **−** undoes one step.
- To delete, click **Unlock delete** (top right), enter the passcode, then use the **×** next to a task.
  The server checks the passcode on every delete. Reloading the page locks it again.
- Tasks are saved to `tasks.json` next to `server.py`, so they survive restarts.
- Each task has a Jira-style **priority**: Highest ⇈, High ↑, Medium =, Low ↓, Lowest ⇊
  (default Medium). Click the arrow next to a task to change it. **Show priority counts**
  under the counters reveals open tasks per priority (hidden by default); click one to
  show only that priority. The list also has an **All priorities** dropdown filter.
- The list shows 25 tasks per page (`page_size` in `config.json`). **Show** filters by
  status: all, not started, in progress, completed.
- **Search** filters the list by name. **Group** by creation date, by percentage
  (10% bands, plus a "Completed" group) or not at all. **Sort** by date created or name;
  the arrow button reverses the order. Group/sort choices are remembered per browser.
- The **calendar** shows how many tasks were added each day. Hover a day to see the
  task names, click it to show only those tasks.
- **Export** downloads all tasks as JSON or CSV (CSV opens in Excel).
- **Import** reads a `.json` or `.csv` file and merges it: rows whose `id` matches an
  existing task update it, everything else is added. Nothing is deleted.
  CSV columns: `id,name,priority,total,done,days,created` — only `name,total,days` are required;
  `created` is `YYYY-MM-DD`, `priority` is highest/high/medium/low/lowest (blank = medium).
  Invalid rows are skipped and counted.

## API

- `GET  /api/tasks`
- `POST /api/tasks` `{"name": "...", "total": 400, "days": 10, "priority": "medium"}`
- `POST /api/tasks/<id>/increment` `{"step": 1}` (also `/decrement`)
- `POST /api/tasks/<id>/priority` `{"priority": "high"}`
- `DELETE /api/tasks/<id>` (header `X-Passcode: <passcode>`)
- `POST /api/unlock` `{"passcode": "..."}`
- `GET  /api/export?format=json|csv`
- `POST /api/import` `{"format": "json"|"csv", "content": "<file text>"}`
- `GET  /api/config` (name, version, step; never the passcode)
