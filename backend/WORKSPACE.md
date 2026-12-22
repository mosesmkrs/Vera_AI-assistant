# Vera workspace

The Vera workspace contains two independent application repositories:

```text
Vera/
  Frontend/   React + Vite + Clerk client
  backend/    FastAPI + PostgreSQL/pgvector API
```

Each application has its own `.git` directory, dependencies, environment template, and README. Use `git -C Frontend ...` for frontend changes and `git -C backend ...` for API changes. The local workspace Compose file lives at `backend/workspace-compose.yml` and runs both apps for development; production services can be deployed independently.

## Configure local development

1. Configure `backend/.env` from `backend/.env.example`. This file is used by Compose and backend configuration. Add the Clerk issuer, JWKS URL, and secret key. Keep the Clerk secret private.
2. Configure `Frontend/.env.local` from `Frontend/.env.example` with `VITE_CLERK_PUBLISHABLE_KEY` and `VITE_API_BASE_URL=http://localhost:8000`.
3. In the Clerk dashboard, allow the local origin `http://localhost:5173`. The verified email of the first Clerk admin must match the existing Vera admin account.

## Start the stack

Run these commands from the `Vera/` workspace directory:

```powershell
docker compose --env-file backend/.env -f backend/workspace-compose.yml up -d db
alembic -c backend/alembic.ini upgrade head
```

Set `INITIAL_ADMIN_EMAIL` in `backend/.env` to the initial administrator's verified Clerk email. Then provision that account once:

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/bootstrap_initial_admin.py
```

Start the API and frontend:

```powershell
docker compose --env-file backend/.env -f backend/workspace-compose.yml up -d --build api frontend
docker compose --env-file backend/.env -f backend/workspace-compose.yml ps
```

Open `http://localhost:5173` for the student chat or staff workspace. Stop the stack while retaining the database volume with:

```powershell
docker compose --env-file backend/.env -f backend/workspace-compose.yml down
```

Backend tests and lint can be run from `backend/`; frontend dependencies and build commands are documented in `Frontend/README.md`.
