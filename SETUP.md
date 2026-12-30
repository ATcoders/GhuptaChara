# Local setup
Requires Python 3.11+. Windows: extract the ZIP and double-click `start_windows.bat` (not run on Windows in our Linux test environment).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m alembic upgrade head
python -m pytest -q
python -m uvicorn app.main:app --reload --port 8000
```

Visit http://localhost:8000/dashboard for the analyst workspace. See [ingestion](docs/INGESTION.md) to register and collect permission-reviewed feeds.
Set GC_DATABASE_URL in .env to override SQLite location. Do not commit credentials.
For an existing database, back it up before running the migration. No paid APIs are needed. See [research desk and source collection](docs/RESEARCH_DESK.md). For browser tests, install Playwright plus Chromium and set GC_BROWSER_TEST=1; see the audit report.
