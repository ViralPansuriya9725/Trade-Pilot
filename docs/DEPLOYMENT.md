# TradePilot – Deployment Guide

TradePilot can be deployed via Docker Compose or directly on a Linux/macOS host.

---

## 1. Environment Configuration

Copy the example template:
```bash
cp .env.example .env
```

Key variables to configure:
- `UPSTOX_CLIENT_ID`: Your Upstox developer app API key.
- `UPSTOX_CLIENT_SECRET`: Your Upstox developer app API secret.
- `UPSTOX_REDIRECT_URI`: Registered callback URI (e.g., `http://localhost:8000/api/v1/system/upstox/callback`).
- `UPSTOX_ACCESS_TOKEN`: Active access token (refreshed daily before 8:45 AM IST).
- `DEMO_MODE`: Set to `true` if Upstox credentials are not present. The system will start safely in labelled Demo Mode without pretending to be live.
- `DATABASE_URL`: `postgresql+asyncpg://tradepilot:tradepilot@postgres:5432/tradepilot` or `sqlite+aiosqlite:///./tradepilot.db`.

---

## 2. Docker Compose Deployment

Start the full stack (PostgreSQL + TimescaleDB, Redis, Backend, Frontend):
```bash
docker-compose up -d --build
```

View service logs:
```bash
docker-compose logs -f backend
```

Services:
- Frontend Terminal: `http://localhost:3000`
- FastAPI Documentation (Swagger): `http://localhost:8000/docs`
- Health check: `http://localhost:8000/api/v1/system/health`

---

## 3. Local Bare-Metal Development

### Backend:
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend:
```bash
cd frontend
npm install
npm run dev
```
Terminal loads at `http://localhost:3000`.
