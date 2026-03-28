# Docker Deployment Design

**Date:** 2026-03-28
**Status:** Approved

## Goal

Make it trivial for co-workers unfamiliar with Python/quantum packages to run PrefectSlurmTest locally. They should only need Docker Desktop installed and one command.

## Decisions

| Question | Decision | Reason |
|---|---|---|
| Service distribution | Single container | Simplest UX; mirrors run_demo.py |
| Handler supply | Upload via dashboard | No command-line flags needed |
| Handler persistence | Ephemeral (lost on restart) | Demo use case only |
| Platform target | `linux/amd64` only | Safe default; ARM runs under emulation |
| Orchestration | docker-compose | `docker compose up` is the friendliest UX; bundled with Docker Desktop |

## User Experience

```bash
# First time
docker compose up

# Open browser
http://localhost:8002   # Dashboard
http://localhost:4200   # Prefect UI
http://localhost:8001   # Mock Slurm API

# Stop
docker compose down
```

No Python, no pip, no understanding of Qiskit required.

## Files to Add

### `Dockerfile`

- Base: `python:3.11-slim` (`linux/amd64`)
- System dep: `libgomp1` (required by Qiskit-Aer)
- `pip install -r requirements.txt`
- Copy full source tree
- Create `jobs/` directory
- Expose ports 8001, 4200, 8002
- `CMD ["python", "run_demo.py"]`

### `docker-compose.yml`

- Single service: `quapp`
- Build from local `Dockerfile`
- Port mappings: `8001:8001`, `4200:4200`, `8002:8002`
- Environment variables with existing defaults:
  - `SLURM_URL=http://localhost:8001`
  - `JOB_TTL_DAYS=7`
  - `POLL_INTERVAL_SECONDS=2.0`
  - `MAX_POLL_SECONDS=300.0`
  - `PREFECT_API_URL=http://localhost:4200/api`

### `.dockerignore`

Excludes: `jobs/`, `__pycache__/`, `**/*.pyc`, `.git/`, `docs/`, `tests/`

## Feature Addition: Handler Upload

### Problem

The dashboard job submission form takes a handler file path (e.g. `src/test/handler.py`). Inside a container, co-workers cannot place files at arbitrary server paths.

### Solution

Add a file upload mechanism to the dashboard so users can upload a `.py` file from their browser. The uploaded file is saved server-side and its path is passed to the existing submission flow unchanged.

### Backend — `src/dashboard/server.py`

New endpoint:

```
POST /upload-handler
Content-Type: multipart/form-data

Field: file  (.py file)

Response: {"path": "/tmp/quapp_handlers/<filename>"}
```

- Saves uploaded file to `/tmp/quapp_handlers/` (created on first upload)
- Returns the server-side path
- Ephemeral: files are lost when the container stops
- No changes to existing `POST /submit` — it already accepts a path string

### Frontend — dashboard HTML template

- Add a file input (`<input type="file" accept=".py">`) above the handler path field
- On file selection: POST via `fetch` to `/upload-handler`, receive path, auto-fill the handler path field (read-only after upload)
- User sees the filename; path management is hidden
- Existing test handlers (`src/test/handler.py`, etc.) remain bundled in the image — co-workers can still type those paths directly without uploading

## What Does Not Change

- `run_demo.py` — unchanged; used as the container entrypoint
- `POST /submit` and all job execution logic — unchanged
- All existing handler files in `src/test/` — bundled into the image

## Out of Scope

- Multi-arch builds (ARM native)
- Persistent handler storage across restarts
- docker-compose multi-service split
- CI/CD image publishing (e.g. Docker Hub, GitLab registry)
