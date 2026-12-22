# Vera Backend

This repository is the independent FastAPI service for Vera. It owns the API, PostgreSQL/pgvector data model, ingestion, retrieval, grounded answers, staff authorization, and review reminders. The React client lives in the neighboring `../Frontend` project in the local workspace and is deployed separately.

## Run the API locally

From this `backend/` directory:

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Edit `.env` with your database URL, LLM provider key, and Clerk backend settings. Keep the Clerk secret key here, and put the publishable key in `../Frontend/.env.local`. Start PostgreSQL with pgvector, then run:

```powershell
alembic -c alembic.ini upgrade head
uvicorn app.main:app --reload
```

The API listens on `http://localhost:8000`; health and API docs are at `/health` and `/docs`.

## Local two-project workspace

When both repositories are checked out as `Vera/Frontend` and `Vera/backend`, use the workspace Compose file from the Vera parent directory:

```powershell
docker compose --env-file backend/.env -f backend/workspace-compose.yml up -d --build
```

The frontend is at `http://localhost:5173`. To deploy separately, deploy this API and its database independently, then set `FRONTEND_ORIGINS` to the frontend's deployed origin. Set the frontend's `VITE_API_BASE_URL` to this API's HTTPS URL.

See [WORKSPACE.md](WORKSPACE.md) for the local cross-project setup. The backend API and its modules are documented in this repository; the frontend has its own README in `../Frontend/README.md`.
