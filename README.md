# Twiggy Genie – MCP-Powered AI Food Ordering Agent

FastAPI backend (REST + MCP at `/mcp`) + React/Vite frontend + Gemini function calling.

## Local run

Backend:

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
cp .env.example .env   # fill GEMINI_API_KEY
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (new terminal):

```bash
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173. Tests: `cd backend && .venv/Scripts/python -m pytest tests -q`.

## Deploy the backend (Render, free tier)

1. Push this repo to GitHub (branch `main`).
2. Create a Render account: https://render.com
3. In Render: **New → Blueprint**, select the repo. Render reads `render.yaml` and creates the web service + Postgres DB.
4. In the Render dashboard, set `GEMINI_API_KEY` (sync:false) for the web service. Set `MCP_BASE_URL` to your service URL (e.g. `https://twiggy-backend-a2kb.onrender.com`) and `CORS_ORIGINS` to your frontend URL (e.g. `https://twiggy-genie-frontend-x3q232.freebuff.site`).
5. Deploy. The lifespan creates tables and seeds the catalog on first boot.
6. Check: `GET https://<backend>/api/health` → `{"status":"ok"}`. MCP Inspector: connect to `https://<backend>/mcp` with bearer token from `POST /api/eval/token`.

## Deploy the frontend (Cloudflare Sites)

Already published to Cloudflare Sites (preview + production). To point it at your backend:

```bash
cd frontend
VITE_API_BASE=https://<backend> npm run build
```

Then redeploy the `frontend/dist` output via the Sites tool, or any static host. Leave `VITE_API_BASE` empty in dev (Vite proxy handles `/api`).

## Live URLs

- Frontend (production): https://twiggy-genie-frontend-x3q232.freebuff.site
- Frontend (preview): https://twiggy-genie-frontend-x3q232-preview.freebuff.site

The frontend is built with `VITE_API_BASE` set to the deployed backend URL and is live.