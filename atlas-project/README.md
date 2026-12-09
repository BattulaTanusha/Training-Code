# Atlas Copilot

Atlas Copilot is an evolving enterprise support-and-knowledge copilot project.
The repository keeps the Python API, React client, class exercises, shared data,
and course documents separate.

## Repository layout

```text
backend/
├── playground/       # Python class demos, scripts, and standalone services
├── src/atlas/         # Evolving Atlas API and application
├── tests/
├── .env              # Local backend configuration (not committed)
└── pyproject.toml
frontend/
├── playground/       # React demo served by Vite, including the Day 9 app
├── src/              # Reserved for the evolving React Atlas application
└── .env              # Local frontend configuration (not committed)
data/                 # Shared fixtures and generated data
docs/                 # Course PDFs and integration documentation
```

The Day 9 React demo is served from `frontend/playground`. The API is in
`backend/src/atlas`; the standalone class exercises and SSE service are in
`backend/playground`. Both applications use the shared root `data/` directory.
The Python project configuration and lockfile are in `backend/`.

## Local setup

Copy the backend environment template once and update the demo password and
JWT secret:

```powershell
Copy-Item backend\.env.example backend\.env
```

The backend `.env` can also contain `OPENAI_API_KEY` for model-backed demos.
Keep real credentials out of source control. The frontend environment defaults
to the local API:

```powershell
Copy-Item frontend\.env.example frontend\.env
```

Install the Python dependencies from the backend directory:

```powershell
Set-Location backend
uv sync --locked --group dev
```

## Run the Day 9 full-stack demo

Start the Atlas API in one terminal:

```powershell
Set-Location backend
uv run uvicorn atlas.api.app:app --reload --host 127.0.0.1 --port 8000
```

Start the Day 8 standalone SSE exercise in a second terminal:

```powershell
Set-Location backend
uv run uvicorn playground.stream_demo:app --reload --host 127.0.0.1 --port 8001
```

Start the React playground in a third terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). Vite proxies `/api` to
the API configured by `VITE_API_BASE_URL` and `/stream` to the standalone
stream demo. The React app includes document browsing and creation, routing,
demo JWT login, protected chat, virtualized document rows, and streaming
exercises. The demo login illustrates client/server token handling; configure
unique credentials and a secret in `backend/.env`, and do not treat it as a
production identity system.

The standalone streaming demo accepts:

```powershell
curl.exe -N -X POST http://127.0.0.1:8001/stream
curl.exe -N -X POST "http://127.0.0.1:8001/stream?fail=true"
```

## Python exercises and shared data

Python lesson scripts are in `backend/playground`. For example:

```powershell
Set-Location backend
uv run python playground/try_it_2.py
uv run python playground/try_it_3_streaming.py
uv run python playground/generate_sample_data.py
```

The data generator writes to the shared repository `data/` directory by
default; use `--output-dir` to select another destination. The Atlas API reads
`data/tickets.csv` when present and writes telemetry to `data/telemetry.jsonl`.
Set `ATLAS_DATA_DIR` to override the shared data location.

Run backend quality checks from `backend/`:

```powershell
uv run pytest
uv run ruff check .
uv run mypy
```

Run frontend checks from `frontend/`:

```powershell
npm run build
npm test
npm run size
```

## Containers

From the repository root, copy `backend/.env.example` to `backend/.env`, then
build and run the complete stack:

```powershell
docker compose up --build
```

Open `http://localhost:8080`. Compose starts the API, standalone stream demo,
and Nginx-hosted React playground. The shared `data/` directory is mounted for
the API.

## Course documents

Course PDFs and the JWT integration notes are in [`docs/`](docs/). The
[JWT integration guide](docs/README-AUTH-INTEGRATION.md) describes the
in-memory access/refresh token demo and its limitations.
