# Health Hub

FastAPI backend + React/Vite frontend.

## Backend

```powershell
cd backend
python -m venv .venv                # first time only
.\.venv\Scripts\Activate.ps1        # every new terminal
pip install -r requirements.txt     # first time / when deps change
fastapi dev main.py                 # http://127.0.0.1:8000
```

## Frontend

```powershell
cd frontend
npm install                         # first time / when deps change
npm run dev                         # proxies /api to the backend on :8000
```
