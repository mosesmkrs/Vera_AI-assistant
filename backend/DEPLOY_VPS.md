# Deploy Vera to a VPS

The production Compose file runs PostgreSQL/pgvector, the API, the built React
frontend, and Caddy. Only ports 80 and 443 are published; PostgreSQL and the API
are reachable only inside the Compose network. PostgreSQL data and Caddy TLS
certificates persist in named volumes.

## 1. Prepare a domain and VPS

Use a Linux VPS with Docker Engine and the Docker Compose plugin installed. Add
DNS `A` records for your domain (and `www` if desired) pointing to the VPS public
IPv4 address. Allow inbound TCP ports 22, 80, and 443 in the VPS firewall/provider
firewall. Caddy obtains and renews the HTTPS certificate automatically after DNS
resolves to the VPS.

## 2. Clone the repository on the VPS

SSH to the VPS, install Docker using the official instructions for its Linux
distribution, then clone the repository and enter it:

```sh
git clone https://github.com/mosesmkrs/Vera_AI-assistant.git vera
cd vera
```

## 3. Configure production secrets

Create the private environment file from the template:

```sh
cp backend/.env.example backend/.env
nano backend/.env
```

Set these values in `backend/.env`:

```dotenv
POSTGRES_DB=vera
POSTGRES_USER=vera
POSTGRES_PASSWORD=REPLACE_WITH_RANDOM_HEX_PASSWORD
DATABASE_URL=postgresql+asyncpg://vera:REPLACE_WITH_RANDOM_HEX_PASSWORD@db:5432/vera
DATABASE_URL_DOCKER=postgresql+asyncpg://vera:REPLACE_WITH_RANDOM_HEX_PASSWORD@db:5432/vera
JWT_SECRET=REPLACE_WITH_A_LONG_RANDOM_SECRET
DOMAIN=vera.your-domain.example
VITE_CLERK_PUBLISHABLE_KEY=pk_live_REPLACE_ME
CLERK_SECRET_KEY=sk_live_REPLACE_ME
CLERK_ISSUER=https://your-instance.clerk.accounts.dev
CLERK_JWKS_URL=https://your-instance.clerk.accounts.dev/.well-known/jwks.json
CLERK_JWT_AUDIENCE=
LLM_API_KEY=REPLACE_ME
INITIAL_ADMIN_EMAIL=your-verified-clerk-email@example.com
INITIAL_ADMIN_NAME=Vera Administrator
FRONTEND_BASE_URL=https://vera.your-domain.example
FRONTEND_ORIGINS=https://vera.your-domain.example
```

Generate random hex strings on the VPS with `openssl rand -hex 32`. Use the same
database password in `POSTGRES_PASSWORD`, `DATABASE_URL`, and
`DATABASE_URL_DOCKER`; hex avoids URL escaping issues. Set the Clerk issuer and
JWKS URL to the same production Clerk instance as the publishable and secret
keys. `CLERK_JWT_AUDIENCE` can stay empty unless you configured an audience for
your session tokens. Fill in SMTP settings if email notifications are enabled.
Keep `backend/.env` private and
never commit it.

## 4. Build and start the database

Run these commands from the repository root:

```sh
docker compose --env-file backend/.env -f backend/compose.production.yml build
docker compose --env-file backend/.env -f backend/compose.production.yml up -d db
```

## 5. Apply migrations and provision the first administrator

```sh
docker compose --env-file backend/.env -f backend/compose.production.yml run --rm api alembic upgrade head
docker compose --env-file backend/.env -f backend/compose.production.yml run --rm api python scripts/bootstrap_initial_admin.py
```

Then start the application and reverse proxy:

```sh
docker compose --env-file backend/.env -f backend/compose.production.yml up -d
docker compose --env-file backend/.env -f backend/compose.production.yml ps
docker compose --env-file backend/.env -f backend/compose.production.yml logs -f api caddy
```

Open `https://vera.your-domain.example`. The API docs are at
`https://vera.your-domain.example/docs`; health is at `/health`.

## Update and backup

For an update, pull the desired commit, rebuild, run migrations, then restart:

```sh
git pull
docker compose --env-file backend/.env -f backend/compose.production.yml build
docker compose --env-file backend/.env -f backend/compose.production.yml run --rm api alembic upgrade head
docker compose --env-file backend/.env -f backend/compose.production.yml up -d
```

Back up PostgreSQL regularly to storage outside the VPS. A one-off logical
backup can be written to the current directory with:

```sh
docker compose --env-file backend/.env -f backend/compose.production.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > vera-backup.sql
```

The named `postgres_data` volume survives container recreation but is not a
backup. Test restoring backups before relying on them.
