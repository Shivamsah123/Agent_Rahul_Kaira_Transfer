# Call Transfer Voice Agent (Kaira & Rahul)

Project is split into separate `backend/` and `frontend/` folders:

- `backend/` — Python LiveKit voice agent (`src/agent.py` with **Kaira** & **Rahul** in a single file) + FastAPI token server (`src/token_server.py`).
- `frontend/` — Simple React + Vite voice UI (`npm run dev`).

## Setup

### 1. Backend
```powershell
cd backend
uv sync
```
Copy `backend/.env.example` to `backend/.env.local` and add your LiveKit credentials (`LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`).

### 2. Frontend
```powershell
cd frontend
npm install
```

## Run

**Terminal 1 — Backend Token Server (Port 8000):**
```powershell
cd backend
uv run python -m uvicorn src.token_server:app --reload --port 8000
```

**Terminal 2 — Backend Voice Agent (Kaira & Rahul):**
```powershell
cd backend
uv run python src/agent.py dev
```

**Terminal 3 — Frontend React UI (Port 5173):**
```powershell
cd frontend
npm run dev
```

Open [http://localhost:5173](http://localhost:5173) in your browser and click **Start Call**.
