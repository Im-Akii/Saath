# Saath

A medicine and appointment reminder companion for older adults. Caregivers manage schedules on this
website, and a Bolna voice agent makes the phone calls. See [PROJECT_STATUS.md](PROJECT_STATUS.md).

| Folder | What it is |
| --- | --- |
| `frontend/` | React + Vite + TypeScript caregiver website |
| `backend/` | FastAPI service; the only path to application data |
| `supabase/migrations/` | Tables, privileges and Row Level Security |

## 1. Set up Supabase

1. Create a project at <https://supabase.com>.
2. Open **SQL Editor** and run each file in `supabase/migrations/` once,
   in filename order.
3. Under **Authentication > Sign In / Providers**, keep Email on and turn off new user sign-ups.
   Saath has no public registration.
4. Under **Authentication > Users**, add the caregiver with an email and password, confirmed.

## 2. Run the backend (Python 3.11+)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

Fill in `backend/.env`:

| Setting | Where to find it |
| --- | --- |
| `SUPABASE_URL` | Project URL |
| `DATABASE_URL` | **Connect > Session pooler**, with `[YOUR-PASSWORD]` replaced, brackets included. Not **Direct connection**, which needs IPv6 |
| `SUPABASE_JWT_SECRET` | Leave empty, unless an older project still signs tokens with the legacy secret |
| `CORS_ORIGINS` | The website's address |
| `BOLNA_...` | Leave empty to keep calls off. To switch them on, follow [docs/bolna-setup.md](docs/bolna-setup.md) |

```powershell
.venv\Scripts\uvicorn app.main:app --reload
```

API documentation: <http://localhost:8000/docs>

## 3. Run the frontend (Node 22+)

```powershell
cd frontend
npm install
copy .env.example .env.local
```

Fill in the Supabase URL and the **publishable** key, then run `npm run dev` and open
<http://localhost:5173>. Never put a secret key, the database password or a Bolna credential here.

## Demo data (optional)

Sign in and save a profile first. Then, from `backend/`:

```powershell
.venv\Scripts\python -m scripts.seed_demo --email you@example.com
```

This adds fictional medicines and appointments to your first profile, and two fictional people to look
after. Replace the email with `--remove` to delete exactly that data again.

## Checks

```powershell
cd backend
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest
.venv\Scripts\mypy
.venv\Scripts\ruff check .
```

```powershell
cd frontend
npm run build
```

The tests start their own small temporary Postgres, so they need no Docker and no Supabase project.
`requirements-dev.txt` needs Python 3.11 or 3.12, because the bundled Postgres has no newer builds.
