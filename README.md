# Vera — AI Knowledge Assistant

Vera is an AI knowledge assistant for helping students get clear, reliable answers from an institution’s approved information. Its goal is to make policies, procedures, dates, and other official guidance easier to find while keeping answers tied to authoritative sources.

## Product overview

The assistant is intended to answer questions using an institution’s maintained knowledge base. Administrators and assistants manage source documents; the system indexes approved material, retrieves relevant passages, and uses those passages to prepare answers. Answers should include their supporting sources. When the available material is missing, unclear, or contradictory, Vera should make that uncertainty visible and route the question for human follow-up instead of presenting a guess as policy.

The expected lifecycle is:

1. An administrator or assistant adds a document and its metadata.
2. The document is reviewed and approved before it becomes authoritative.
3. Approved documents are split into searchable passages and indexed.
4. A student asks a question; Vera retrieves relevant passages and drafts a source-grounded answer.
5. If evidence is insufficient or conflicting, Vera records the reason and escalates the question for human review.
6. The response and any follow-up are recorded so the institution can review the service and improve its knowledge base.

Document status and replacement history are part of the design. A newer document can supersede an older one, while withdrawn or rejected material can be kept out of the active knowledge base. Expiry dates are intended to help identify information that may need review.

## Project status

Development is proceeding in stages. **Stages 1–7 are implemented at the backend-module/API level.** The repository provides the backend scaffold, PostgreSQL/pgvector setup, SQLAlchemy models and migrations, an approval-gated ingestion module, three retrieval strategies, evidence validation, grounded student answers with abstention, and JWT-protected admin workflows for content review and escalated questions. The frontend and evaluation harness remain future stages.

## Current architecture

- **API:** Python 3.12, FastAPI
- **Database:** PostgreSQL 16 with the `pgvector` extension
- **Persistence:** async SQLAlchemy with Alembic migrations
- **Vector representation:** 768-dimensional embeddings, intended for multilingual-e5-base
- **Local orchestration:** Docker Compose
- **Tests and linting:** pytest and Ruff

The database foundation includes:

- `admin_users` for administrator and assistant identities
- `documents` for source metadata, approval state, expiry, and supersession history
- `document_chunks` for document passages and their vector embeddings
- `questions_log` for questions, evidence status, escalation details, answers, and notification state
- `student_conversations` for clarification turns and pending reconstructed-question confirmation

### Document freshness reviews

Expiry and review are separate controls. `expiry_date` is the date content stops being valid. `review_due_date` is when an administrator must verify that active content remains current. Newly published material defaults to a 365-day review interval; staff answers default to 90 days. These defaults are controlled by `DOCUMENT_REVIEW_INTERVAL_DAYS` and `STAFF_ANSWER_REVIEW_INTERVAL_DAYS`. The initial migration backfills existing active documents with the same intervals. Documents past their review date are excluded from retrieval until an administrator confirms them or withdraws them.

Admins can see items due within 30 days (including overdue items) at `GET /admin/content/review-due?within_days=30`. Use `POST /admin/content/{document_id}/review` with `{"decision":"confirm"}` to confirm an item and schedule the next review, or `{"decision":"withdraw"}` to remove it from retrieval. The confirmation can include `review_interval_days` (1–3650) or an explicit future `review_due_date`. If the content has changed, submit a new document and supersede the old one instead of confirming unchanged content.

Review reminders go to the document author. Run `python backend/scripts/send_document_review_reminders.py --dry-run` to preview, or run without `--dry-run` to send reminders for active items due within `DOCUMENT_REVIEW_REMINDER_DAYS` (default 30). The command sends a reminder once and repeats it every `DOCUMENT_REVIEW_REMINDER_REPEAT_DAYS` (default 7) until an admin reviews or withdraws the document. Schedule it daily with Windows Task Scheduler or cron; the API does not run a background scheduler itself. SMTP settings must be configured for email delivery. The review-due admin queue remains available if email is unavailable.

### Student clarification and question confirmation

`POST /ask` searches approved source passages before deciding whether to ask for clarification. When the excerpts support a general answer, Vera answers directly. It asks at most one targeted follow-up only when retrieved approved sources show materially different cases and a missing detail determines which one applies. If no relevant evidence is retrieved, Vera does not invent a clarification and follows the direct insufficient-evidence escalation path. A clarification response includes a reminder to add relevant context and be specific, plus a `conversation_id` and `next_step: "clarify"`. After the student replies, Vera forms a standalone question and searches without asking another clarification. If the question is still unsupported, Vera shows the reconstructed wording and asks whether that is what the student meant. `question_confirmation: "yes"` sends that wording to staff; `"no"` asks the student to restate or correct the question. That restatement is treated as a final request, searched on its own, and answered or escalated directly without another confirmation. This confirmation checks Vera's understanding; it is not permission to share a question. Responses include `next_step` (`answer`, `clarify`, `confirm_question`, or `complete`). A clarification response uses `evidence_status: "not_checked"` because no final answer assessment has been completed yet; the retrieved excerpts are used to decide whether a follow-up is useful. The optional `student_contact` is retained with the conversation and attached to a staff escalation for the later notification workflow. Because clarification assessment uses the configured LLM, set `LLM_API_KEY`, `LLM_PROVIDER` (`openai` or `anthropic`), and `LLM_MODEL` before using `/ask`.

Example clarification turn:

```powershell
$first = Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask `
  -ContentType 'application/json' `
  -Body '{"question":"What is the cost?"}'

# If next_step is "clarify", reuse the returned conversation_id:
$second = Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask `
  -ContentType 'application/json' `
  -Body (@{
    conversation_id = $first.conversation_id
    question = 'Parking costs'
  } | ConvertTo-Json)

# If next_step is "confirm_question", confirm the reconstructed wording:
Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask `
  -ContentType 'application/json' `
  -Body (@{
    conversation_id = $second.conversation_id
    question_confirmation = 'yes'
  } | ConvertTo-Json)
```

Apply the conversation table migration with `alembic -c backend/alembic.ini upgrade head` before restarting the API.

The ingestion module accepts PDF and UTF-8 `.txt` files or typed text. Pending documents retain extracted/source text for review. Calling the shared indexing function requires an active document with approval metadata; successful indexing writes linked chunks and embeddings, then clears the pending text. PDF uploads are text-extracted only; scanned-image OCR and object-storage upload are not implemented yet.

The retrieval module exposes keyword search using PostgreSQL full-text search, embedding search using pgvector cosine similarity, and hybrid search using Reciprocal Rank Fusion. All three return ranked chunks with document citation metadata and filter out inactive, not-yet-effective, and expired documents. The Stage 6 `/ask` endpoint calls hybrid search before evidence validation.

The evidence validation module rechecks each retrieved chunk against its stored document, including approval status and effective/expiry dates. It estimates retrieval confidence, marks weak evidence as insufficient, and checks for relevant conflicts between authority offices. The `/ask` API uses this assessment to answer, escalate clear unsupported questions directly, or confirm a reconstructed question after clarification.



For a quick local answer-path check, a helper seeds one clearly labeled approved test document into the configured database. It uses the configured embedding model and removes the test document, chunks, test admin (when unused), and any answer logs linked to that document when you run `cleanup`:

```powershell
python backend/scripts/stage6_test_data.py seed
# Start/restart the API in another terminal, then ask the printed test question at /ask.
python backend/scripts/stage6_test_data.py cleanup
```

If the embedding model is already cached but Hugging Face is unreachable, set `$env:HF_HUB_OFFLINE = '1'` and `$env:TRANSFORMERS_OFFLINE = '1'` in that terminal before running the seed command. The configured LLM provider still needs to be reachable to receive a generated answer.

### Admin API (Stage 7)

Apply migrations, then create the first admin account. The script prompts for the password without putting it in shell history:

```powershell
alembic -c backend/alembic.ini upgrade head
python backend/scripts/create_admin.py --name "University Admin" --email "admin@example.edu"
```

The admin signs in at `POST /admin/auth/login` to receive a bearer token. Use that token in the `Authorization: Bearer <token>` header for admin routes. An admin can create assistant accounts at `POST /admin/users`. For example, log in and enter typed content:

```powershell
$loginBody = @{ email = "admin@example.edu"; password = "your-password" } | ConvertTo-Json
$login = Invoke-RestMethod -Method Post -Uri http://localhost:8000/admin/auth/login `
  -ContentType 'application/json' -Body $loginBody
$headers = @{ Authorization = "Bearer $($login.access_token)" }
$content = @{
  title = "Registration extension policy"
  authority_office = "Registrar"
  content = "Students must submit the Registration Extension Form to the Registrar."
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/admin/content `
  -Headers $headers -ContentType 'application/json' -Body $content
```

Admins' own content is approved and indexed on submission. Assistant submissions remain pending; admins review them at `GET /admin/content/pending` and approve or reject them. File uploads use `POST /admin/content/upload` with the file bytes as the request body, `X-Filename` header, and `title` and `authority_office` query parameters; PDF and UTF-8 `.txt` are supported. Escalated questions appear at `GET /admin/questions/unanswered`. Assistants can submit answers there; those remain pending until admin approval. Admin-authored answers publish immediately. Student contact addresses are not included in the queue response.

Published staff answers are indexed together with the original question so similar future questions can find the approved response. To update staff answers published before this behavior was added, preview the backfill with `python backend/scripts/backfill_staff_answer_context.py`; run it with `--apply` to rebuild those answers' chunks and embeddings.

When a question is resolved, Vera sends a branded HTML and plain-text email over SMTP if the question has a student email and the SMTP credentials plus `EMAIL_FROM` are configured. The sender display name defaults to `Vera`. For Gmail, enable 2-Step Verification, create an App Password, and use `smtp.gmail.com` on port `587` with STARTTLS. Enter the App Password without spaces. Set `EMAIL_SMTP_USE_SSL=true` only if using port `465`. Use a dedicated, unmonitored sender address for no-reply notifications; email clients cannot disable replying, but `EMAIL_REPLY_TO` controls where replies are directed. The question record stores notification status (`sent`, `failed`, or `not_applicable`); SMTP failures are recorded in the API logs.

Example request:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask `
  -ContentType 'application/json' `
  -Body '{"question":"How do I request a registration extension?"}'
```

To compare all three methods on your own PDF or UTF-8 `.txt` files, use the temporary smoke-test script below. It creates active test documents in an isolated database schema, uses the configured real embedding model, prints ranked source passages for each query, and removes the temporary schema when finished. It does not add the files to your normal application data.

```powershell
python backend/scripts/retrieval_smoke_test.py `
  --files "C:\path\to\academic-policy.pdf" "C:\path\to\registration-guidance.txt" `
  --query "Can I register after the deadline?" `
  --query "Which office reviews registration extensions?"
```

Review whether the expected source appears near the top and whether its passage actually supports the question. First use several questions whose answers you can verify in the source documents. A successful search result alone does not establish that an answer is correct; answer validation is a later stage.

The student and admin workflows are available through the API; no frontend has been built yet.

Generated answers pass a second grounding check that compares each answer claim with its cited excerpts and checks whether the question was fully answered. Unsupported or incomplete answers are withheld and escalated. The API `confidence_score` is the verifier's support estimate; retrieval ranking remains an internal retrieval signal. The initial score is an estimate, not a statistically calibrated probability. `ANSWER_CONFIDENCE_MEDIUM_THRESHOLD` and `ANSWER_CONFIDENCE_HIGH_THRESHOLD` control its labels.

## Getting started (Windows PowerShell)

### Requirements

- Python 3.12
- Docker Desktop with Docker Compose

### Configure the project

From the repository root, create your local environment file and Python virtual environment:

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
```

Edit `.env` to configure database credentials and any provider keys. The file is ignored by Git; keep real secrets there and do not commit it. `.env.example` documents the required variables.

### Start the database and apply migrations

```powershell
docker compose up -d db
alembic -c backend/alembic.ini upgrade head
```

PostgreSQL is exposed on host port **5433**. The API container reaches it on the Compose network at port **5432**. The `.env` file contains separate database URLs for those two network contexts.

### Run the API

To start the complete Compose stack, including the API:

```powershell
docker compose up -d --build
docker compose exec api alembic upgrade head
```

The API is available at `http://localhost:8000`. The current health endpoint is `http://localhost:8000/health`; interactive API documentation is at `http://localhost:8000/docs`.

To stop the services while retaining the database volume:

```powershell
docker compose down
```

## Development checks

With the virtual environment active and the database running:

```powershell
python -m pytest backend/tests/test_ingestion.py -q
python -m pytest backend/tests/test_retrieval.py -q
python -m pytest backend/tests/test_validation.py -q
python -m pytest backend/tests/test_pipeline.py -q
python -m pytest -q
ruff check backend/app backend/tests
```

The ingestion tests exercise PDF and plain-text extraction, overlapping chunks,
pending document intake, approval gating, embedding persistence, and cleanup of
pending text. They use a deterministic test tokenizer and embedding function,
so they do not download model weights. The PostgreSQL-backed test creates and
removes an isolated schema in the configured test database.

Run the retrieval tests with `python -m pytest backend/tests/test_retrieval.py -q`.
They use a temporary schema and supplied query vectors, so they do not download
the embedding model. The real-model smoke test is separate, as shown above.

Check the current database migration revision with:

```powershell
alembic -c backend/alembic.ini current
```

## Configuration

Configuration is managed from the root `.env` file. The current variables are:

| Variable | Purpose |
| --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Local PostgreSQL container credentials |
| `DATABASE_URL` | Database URL for commands running on the host |
| `DATABASE_URL_DOCKER` | Database URL for the API container |
| `LLM_API_KEY` | API key for the selected answer-generation provider |
| `LLM_PROVIDER`, `LLM_MODEL` | Answer-generation provider (`openai` or `anthropic`) and model name |
| `EMAIL_SMTP_HOST` | SMTP server (Gmail: `smtp.gmail.com`) |
| `EMAIL_SMTP_PORT` | SMTP port (Gmail: `587` for STARTTLS or `465` for SSL) |
| `EMAIL_SMTP_USERNAME` | Full Gmail address used to authenticate |
| `EMAIL_SMTP_PASSWORD` | Google App Password; keep it secret and out of source control |
| `EMAIL_SMTP_USE_SSL` | Set to `true` for implicit SSL on port `465`; otherwise Vera uses STARTTLS |
| `EMAIL_FROM_NAME` | Sender display name (defaults to `Vera`) |
| `EMAIL_FROM` | Sender address, normally the same Gmail address as `EMAIL_SMTP_USERNAME` |
| `EMAIL_REPLY_TO` | Address that receives replies; set it to the dedicated no-reply sender for one-way notifications |
| `JWT_SECRET` | Secret reserved for authentication/session features |
| `EMBEDDING_MODEL_NAME` | Sentence-transformer model used for document embeddings |
| `CHUNK_SIZE_TOKENS`, `CHUNK_OVERLAP_TOKENS` | Chunk sizing for ingestion |
| `EVIDENCE_CONFIDENCE_THRESHOLD` | Minimum retrieval-ranking score for a passage set to enter answer generation (default `0.55`) |
| `ANSWER_CONFIDENCE_MEDIUM_THRESHOLD` | Minimum verified answer-support score for an answer to be returned without escalation (default `0.65`) |
| `ANSWER_CONFIDENCE_HIGH_THRESHOLD` | Verified answer-support score labeled high (default `0.85`) |
| `DOCUMENT_REVIEW_INTERVAL_DAYS` | Default review cycle for institutional documents (default `365`) |
| `STAFF_ANSWER_REVIEW_INTERVAL_DAYS` | Default review cycle for approved staff answers (default `90`) |
| `DOCUMENT_REVIEW_REMINDER_DAYS` | How many days before review due to start reminders (default `30`) |
| `DOCUMENT_REVIEW_REMINDER_REPEAT_DAYS` | Reminder repeat interval until review (default `7`) |

Provider keys can remain empty while working on the current foundation. Replace development secrets before using the project in a deployed environment.

## Repository layout

```text
backend/
  app/
    db/              SQLAlchemy models, async session, and Alembic migrations
    ingestion/       File parsing, direct intake, chunking, and embedding pipeline
    main.py          FastAPI application and health endpoint
    config.py        Application settings loaded from .env/environment
  tests/             Backend tests
  requirements.txt   Python dependencies
docker-compose.yml   Local PostgreSQL and API services
.env.example        Configuration template
pytest.ini           pytest configuration
```

## Design principles

- Use approved institutional material as the source of truth.
- Keep answers grounded in retrievable evidence and make source attribution clear.
- Escalate missing or conflicting evidence for human handling.
- Preserve document status and replacement history so outdated guidance is not treated as current.
- Keep provider credentials and environment-specific configuration outside source control.
