# Docker Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Package PrefectSlurmTest into a single Docker container so co-workers can run the full stack with `docker compose up`, with a browser-based handler upload so they never need to touch the filesystem.

**Architecture:** Single `python:3.11-slim` container runs all four services via the existing `run_demo.py` entrypoint. A new `POST /upload-handler` endpoint in the dashboard saves uploaded `.py` files to `/tmp/quapp_handlers/` and returns the server path, which the submission form auto-fills via a small inline `fetch` call.

**Tech Stack:** Docker, docker-compose v2, FastAPI `UploadFile`, vanilla JS `fetch`

---

## File Map

| Action | File | Responsibility |
|--------|------|----------------|
| Create | `Dockerfile` | Build the single-container image |
| Create | `docker-compose.yml` | Port mappings + env vars, `docker compose up` entrypoint |
| Create | `.dockerignore` | Exclude runtime artifacts and dev files from build context |
| Modify | `src/dashboard/server.py` | Add `POST /upload-handler` endpoint |
| Modify | `src/dashboard/templates/index.html` | Add file input + JS upload to the Submit Job form |
| Modify | `tests/test_dashboard.py` | Add upload endpoint tests |
| Modify | `README.md` | Add Docker quick-start section |

---

## Task 1: Add `.dockerignore`

**Files:**
- Create: `.dockerignore`

- [ ] **Step 1: Create `.dockerignore`**

```
jobs/
__pycache__/
**/*.pyc
**/__pycache__/
.git/
.gitignore
.prefect/
.venv/
docs/
tests/
*.egg-info/
dist/
.env
.gitnexus/
.claude/
```

- [ ] **Step 2: Commit**

```bash
git add .dockerignore
git commit -m "chore: add .dockerignore"
```

---

## Task 2: Add `Dockerfile`

**Files:**
- Create: `Dockerfile`

- [ ] **Step 1: Create `Dockerfile`**

```dockerfile
FROM --platform=linux/amd64 python:3.11-slim

# libgomp1 is required by qiskit-aer (OpenMP runtime)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# jobs/ is the runtime artifact store; create it so run_demo.py preflight passes
RUN mkdir -p jobs

EXPOSE 8001 4200 8002

CMD ["python", "run_demo.py"]
```

- [ ] **Step 2: Build the image to verify it compiles**

Run: `docker build -t quapp-demo .`

Expected: build completes without error. Qiskit-Aer install is slow (~2-4 min) — this is normal.

- [ ] **Step 3: Commit**

```bash
git add Dockerfile
git commit -m "feat: add Dockerfile for single-container deployment"
```

---

## Task 3: Add `docker-compose.yml`

**Files:**
- Create: `docker-compose.yml`

- [ ] **Step 1: Create `docker-compose.yml`**

```yaml
services:
  quapp:
    build: .
    ports:
      - "8001:8001"
      - "4200:4200"
      - "8002:8002"
    environment:
      SLURM_URL: "http://localhost:8001"
      JOB_TTL_DAYS: "7"
      POLL_INTERVAL_SECONDS: "2.0"
      MAX_POLL_SECONDS: "300.0"
      PREFECT_API_URL: "http://localhost:4200/api"
```

- [ ] **Step 2: Verify `docker compose up` starts cleanly**

Run: `docker compose up`

Expected: all four service prefixes appear in output (`[SLURM]`, `[PREFECT]`, `[WORKER]`, `[DASH]`), and within ~40s the ready banner prints:

```
✓  Quapp HPC Demo is running!
  Dashboard  →  http://localhost:8002
  Prefect UI →  http://localhost:4200
  Mock Slurm →  http://localhost:8001
```

Stop with `Ctrl+C` then `docker compose down`.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml
git commit -m "feat: add docker-compose.yml"
```

---

## Task 4: Upload endpoint — test first, then implement

**Files:**
- Modify: `tests/test_dashboard.py`
- Modify: `src/dashboard/server.py`

- [ ] **Step 1: Add failing tests to `tests/test_dashboard.py`**

Append to the end of the file:

```python
class TestUploadHandler(unittest.TestCase):

    def setUp(self):
        from fastapi.testclient import TestClient
        from src.dashboard.server import app
        self.client = TestClient(app)

    def test_upload_returns_path(self):
        import io
        content = b"def processing(x): return x\ndef post_processing(r): return {}"
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("my_handler.py", io.BytesIO(content), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("path", data)
        self.assertTrue(data["path"].endswith("my_handler.py"))

    def test_upload_file_is_readable_on_disk(self):
        import io
        content = b"# test handler content"
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("test_circuit.py", io.BytesIO(content), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        saved_path = Path(resp.json()["path"])
        self.assertTrue(saved_path.is_file())
        self.assertEqual(saved_path.read_bytes(), content)

    def test_upload_overwrites_same_filename(self):
        import io
        self.client.post(
            "/upload-handler",
            files={"file": ("overwrite.py", io.BytesIO(b"v1"), "text/plain")},
        )
        resp = self.client.post(
            "/upload-handler",
            files={"file": ("overwrite.py", io.BytesIO(b"v2"), "text/plain")},
        )
        self.assertEqual(resp.status_code, 200)
        saved = Path(resp.json()["path"]).read_bytes()
        self.assertEqual(saved, b"v2")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_dashboard.TestUploadHandler -v`

Expected: `FAIL` — `404 Not Found` or `AttributeError` because the endpoint does not exist yet.

- [ ] **Step 3: Implement the upload endpoint in `src/dashboard/server.py`**

Add `UploadFile` and `File` to the fastapi import line (line 9):

```python
from fastapi import FastAPI, Form, Request, UploadFile, File
```

Add `shutil` to the stdlib imports (after line 5):

```python
import shutil
```

Add a new constant after `TEMPLATES_DIR` (after line 19):

```python
UPLOAD_DIR = Path("/tmp/quapp_handlers")
```

Add the new endpoint after the `health` endpoint (after line 29):

```python
@app.post("/upload-handler")
async def upload_handler(file: UploadFile = File(...)):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / file.filename
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"path": str(dest)}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_dashboard.TestUploadHandler -v`

Expected:
```
test_upload_file_is_readable_on_disk ... ok
test_upload_overwrites_same_filename ... ok
test_upload_returns_path ... ok

Ran 3 tests in X.XXXs
OK
```

- [ ] **Step 5: Run full test suite to check no regressions**

Run: `python -m unittest discover -s tests -p "test_*.py"`

Expected: all tests pass (or same failures as before this task).

- [ ] **Step 6: Commit**

```bash
git add src/dashboard/server.py tests/test_dashboard.py
git commit -m "feat: add POST /upload-handler endpoint to dashboard"
```

---

## Task 5: Upload UI in the Submit Job form

**Files:**
- Modify: `src/dashboard/templates/index.html`

- [ ] **Step 1: Replace the Handler row in `index.html`**

Find this block (lines 26-27):

```html
      <label style="opacity:0.6;padding-top:7px">Handler</label>
      <input name="handler_path" value="src/test/handler.py">
```

Replace with:

```html
      <label style="opacity:0.6;padding-top:7px">Handler</label>
      <div>
        <input id="handler_path" name="handler_path" value="src/test/handler.py">
        <div style="margin-top:6px;display:flex;align-items:center;gap:8px">
          <label style="opacity:0.45;font-size:11px;white-space:nowrap">or upload .py:</label>
          <input type="file" id="handler_upload" accept=".py"
                 style="font-size:11px;color:rgba(255,255,255,0.6)">
          <span id="upload_status" style="font-size:11px;opacity:0.5"></span>
        </div>
      </div>
```

- [ ] **Step 2: Add the upload script before `{% endblock %}`**

Find `{% endblock %}` at the end of `index.html` and insert before it:

```html
<script>
document.getElementById('handler_upload').addEventListener('change', async function () {
  const file = this.files[0];
  if (!file) return;
  const status = document.getElementById('upload_status');
  status.textContent = 'Uploading…';
  const form = new FormData();
  form.append('file', file);
  try {
    const resp = await fetch('/upload-handler', { method: 'POST', body: form });
    if (!resp.ok) throw new Error(resp.statusText);
    const data = await resp.json();
    document.getElementById('handler_path').value = data.path;
    status.textContent = '✓ ready';
    status.style.color = '#34d399';
  } catch (e) {
    status.textContent = '✗ upload failed';
    status.style.color = '#f87171';
  }
});
</script>
```

- [ ] **Step 3: Manual smoke test**

Run: `python run_demo.py`

Open http://localhost:8002. In the Submit Job panel:
1. Click "or upload .py:" file input → select any `.py` file from your machine
2. Status should change to "✓ ready" and the Handler field should update to a `/tmp/quapp_handlers/…` path
3. Submit the job — it should run normally

Stop with `Ctrl+C`.

- [ ] **Step 4: Commit**

```bash
git add src/dashboard/templates/index.html
git commit -m "feat: add handler file upload to dashboard submit form"
```

---

## Task 6: Update README with Docker quick-start

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add Docker section to `README.md`**

Find the `## Quick Start` section and add a new `## Docker` section directly after it (after the closing `---`):

```markdown
## Docker

The fastest way to run the demo — no Python or package installation needed.

**Prerequisites:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (includes docker compose)

```bash
docker compose up
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:8002 |
| Prefect UI | http://localhost:4200 |
| Mock Slurm API | http://localhost:8001 |

Press `Ctrl+C` to stop, then `docker compose down` to clean up.

**First run** downloads and builds the image (~2-4 min due to Qiskit). Subsequent runs start in seconds.

**Using your own handler:** In the dashboard, use the "or upload .py:" button in the Submit Job panel to upload a handler file from your computer. The path field is filled automatically.

> Note: uploaded handlers are ephemeral — they are lost when the container stops.

---
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add Docker quick-start section to README"
```
