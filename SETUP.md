# Local setup
Requires Python 3.11+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m alembic upgrade head
python -m pytest -q
python -m uvicorn app.main:app --reload --port 8000
```

Visit http://localhost:8000/health and http://localhost:8000/docs.
Set GC_DATABASE_URL in .env to override SQLite location. Do not commit credentials.
Phase 1 implements only the foundation, not collection or analytics.
