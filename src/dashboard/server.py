from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Optional

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from prefect.deployments import run_deployment

from .sse import tail_steps_log

SLURM_URL = os.getenv("SLURM_URL", "http://localhost:8001")
PREFECT_URL = os.getenv("PREFECT_API_URL", "http://localhost:4200/api")
JOBS_DIR = Path("jobs")
TEMPLATES_DIR = Path(__file__).parent / "templates"
UPLOAD_DIR = Path("/tmp/quapp_handlers")

app = FastAPI(title="Quapp HPC Dashboard")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ── Health ───────────────────────────────────────────────────────

@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# ── Handler upload ───────────────────────────────────────────────

@app.post("/upload-handler")
async def upload_handler(file: UploadFile = File(...)):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / file.filename
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"path": str(dest)}


# ── Index ────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "error": error,
    })


# ── Job submission ────────────────────────────────────────────────

@app.post("/jobs/submit")
async def submit_job(
    request: Request,
    handler_path: str = Form(...),
    payload: str = Form(...),
    device: str = Form("aer_simulator"),
    shots: str = Form("1024"),
):
    # Validate handler path
    if not Path(handler_path).is_file():
        return templates.TemplateResponse("index.html", {
            "request": request,
            "error": f"Handler not found: {handler_path}",
        }, status_code=200)

    # Validate payload JSON
    try:
        payload_dict = json.loads(payload)
        if not isinstance(payload_dict, dict):
            raise ValueError("Payload must be a JSON object")
    except (json.JSONDecodeError, ValueError) as exc:
        return templates.TemplateResponse("index.html", {
            "request": request,
            "error": f"Invalid JSON payload: {exc}",
        }, status_code=200)

    # Trigger Prefect flow run
    await run_deployment(
        name="quantum-hpc-job/default",
        parameters={
            "handler_path": handler_path,
            "payload": payload_dict,
            "device": device,
            "shots": int(shots),
        },
    )

    return RedirectResponse(url="/", status_code=303)


# ── Batch submission ─────────────────────────────────────────────

_BENCHMARK_PRESET = [
    {
        "handler_path": "src/test/handler_qaoa.py",
        "device": "aer_simulator",
        "shots": 1024,
        "payload": {
            "edges": [[0, 1], [1, 2], [2, 3], [3, 0]],
            "n_nodes": 4, "p": 2, "optimizer": "COBYLA", "max_iter": 200,
        },
    },
    {
        "handler_path": "src/test/handler_vqe.py",
        "device": "aer_simulator_statevector",
        "shots": 1024,
        "payload": {
            "bond_length": 0.735, "optimizer": "COBYLA",
            "max_iter": 100, "ansatz": "RealAmplitudes", "reps": 2,
        },
    },
    {
        "handler_path": "src/test/handler_rb.py",
        "device": "aer_simulator_stabilizer",
        "shots": 1024,
        "payload": {
            "qubit": 0, "lengths": [1, 10, 20, 50, 100, 200],
            "n_seeds": 20, "interleaved_gate": None,
        },
    },
    {
        "handler_path": "src/test/handler_qv.py",
        "device": "aer_simulator",
        "shots": 1024,
        "payload": {"n_qubits": 4, "n_trials": 100},
    },
    {
        "handler_path": "src/test/handler_mirror.py",
        "device": "aer_simulator_stabilizer",
        "shots": 1024,
        "payload": {
            "n_qubits": 2, "depths": [2, 4, 8, 16, 32], "n_samples": 30,
        },
    },
    {
        "handler_path": "src/test/handler_tomo_state.py",
        "device": "aer_simulator_density_matrix",
        "shots": 2048,
        "payload": {"n_qubits": 2, "state": "bell", "shots_per_basis": 2048},
    },
    {
        "handler_path": "src/test/handler_tomo_process.py",
        "device": "aer_simulator_density_matrix",
        "shots": 4096,
        "payload": {"n_qubits": 1, "gate": "H", "shots_per_basis": 4096},
    },
]


@app.get("/jobs/batch-preset")
def batch_preset() -> list:
    """Return the benchmark suite preset as JSON."""
    return _BENCHMARK_PRESET


@app.post("/jobs/batch-submit")
async def batch_submit_jobs(request: Request, jobs_json: str = Form(...)):
    try:
        jobs = json.loads(jobs_json)
        if not isinstance(jobs, list):
            raise ValueError("Expected a JSON array")
    except (json.JSONDecodeError, ValueError) as exc:
        return templates.TemplateResponse("index.html", {
            "request": request,
            "error": f"Batch JSON invalid: {exc}",
        }, status_code=200)

    submitted = 0
    errors: list[str] = []

    for i, job in enumerate(jobs):
        handler_path = job.get("handler_path", "")
        payload = job.get("payload", {})
        device = job.get("device", "aer_simulator")
        shots = int(job.get("shots", 1024))

        if not Path(handler_path).is_file():
            errors.append(f"job[{i}]: handler not found: {handler_path}")
            continue
        if not isinstance(payload, dict):
            errors.append(f"job[{i}]: payload must be a JSON object")
            continue

        await run_deployment(
            name="quantum-hpc-job/default",
            parameters={
                "handler_path": handler_path,
                "payload": payload,
                "device": device,
                "shots": shots,
            },
        )
        submitted += 1

    if errors:
        return templates.TemplateResponse("index.html", {
            "request": request,
            "error": f"Submitted {submitted}/{len(jobs)} jobs. Errors: {'; '.join(errors)}",
        }, status_code=200)

    return RedirectResponse(url="/", status_code=303)


# ── Cancel ───────────────────────────────────────────────────────

@app.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: int):
    async with httpx.AsyncClient() as client:
        await client.request(
            "DELETE", f"{SLURM_URL}/jobs/{job_id}", timeout=5.0
        )
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


# ── Job detail ───────────────────────────────────────────────────

@app.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_detail(request: Request, job_id: int):
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{SLURM_URL}/jobs/{job_id}", timeout=5.0)
        if resp.status_code == 404:
            return HTMLResponse("Job not found", status_code=404)
        job = resp.json()

    output = None
    output_json = ""
    if job["state"] == "COMPLETED":
        try:
            async with httpx.AsyncClient() as client:
                out_resp = await client.get(
                    f"{SLURM_URL}/jobs/{job_id}/output", timeout=5.0
                )
                if out_resp.status_code == 200:
                    output = out_resp.json()
                    output_json = json.dumps(output, indent=2)
        except Exception:
            pass

    pipeline_svg = _build_pipeline_svg(job)

    # Detect output shape so the template can render the right visualisation.
    # "histogram" → standard handler (has counts/probabilities)
    # "ler"       → QEC handler (has ler/noiseless/code)
    # "generic"   → unknown structure — show JSON only
    if output is None:
        output_type = "none"
    elif "counts" in output:
        output_type = "histogram"
    elif "ler" in output:
        output_type = "ler"
    else:
        output_type = "generic"

    return templates.TemplateResponse("job_detail.html", {
        "request": request,
        "job": job,
        "output": output,
        "output_json": output_json,
        "output_type": output_type,
        "pipeline_svg": pipeline_svg,
    })


# ── SSE log stream ───────────────────────────────────────────────

@app.get("/stream/logs/{job_id}")
async def stream_logs(job_id: int) -> StreamingResponse:
    return StreamingResponse(
        tail_steps_log(job_id, SLURM_URL),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ── htmx partials ────────────────────────────────────────────────

@app.get("/partials/job-table", response_class=HTMLResponse)
async def partial_job_table(request: Request):
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{SLURM_URL}/jobs", timeout=3.0)
            jobs = resp.json() if resp.status_code == 200 else []
    except Exception:
        jobs = []

    jobs.sort(key=lambda j: j["job_id"], reverse=True)

    rows = ""
    for job in jobs:
        state = job["state"].lower()
        elapsed = _elapsed(job)
        cancel_btn = (
            f'<form method="post" action="/jobs/{job["job_id"]}/cancel" style="display:inline">'
            f'<button type="submit" class="btn btn-danger btn-sm">✕</button></form>'
            if job["state"] in ("PENDING", "RUNNING") else ""
        )
        rows += (
            f'<tr>'
            f'<td class="mono" style="color:#a78bfa">{job["job_id"]}</td>'
            f'<td class="mono" style="font-size:11px">{Path(job["handler_path"]).name}</td>'
            f'<td><span class="badge badge-{state}">{job["state"]}</span></td>'
            f'<td style="opacity:0.5">{_submitted_ago(job)}</td>'
            f'<td style="opacity:0.6">{elapsed}</td>'
            f'<td style="display:flex;gap:5px">'
            f'<a href="/jobs/{job["job_id"]}" class="btn btn-sm">View</a>'
            f'{cancel_btn}'
            f'</td>'
            f'</tr>'
        )
    if not rows:
        rows = '<tr><td colspan="6" style="text-align:center;opacity:0.35;padding:20px">No jobs yet</td></tr>'

    return HTMLResponse(f"""
    <table>
      <thead><tr>
        <th>ID</th><th>Handler</th><th>Status</th>
        <th>Submitted</th><th>Elapsed</th><th>Actions</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
    """)


@app.get("/partials/system-status", response_class=HTMLResponse)
async def partial_system_status():
    statuses = {}
    checks = {
        "Mock Slurm :8001": f"{SLURM_URL}/health",
        "Prefect :4200": "http://localhost:4200/api/health",
        "Dashboard :8002": "http://localhost:8002/health",
    }
    for name, url in checks.items():
        try:
            async with httpx.AsyncClient() as client:
                r = await client.get(url, timeout=2.0)
            statuses[name] = "ok" if r.status_code == 200 else "error"
        except Exception:
            statuses[name] = "error"

    nodes = ""
    for name, status in statuses.items():
        color = "#34d399" if status == "ok" else "#f87171"
        label = "✓ HEALTHY" if status == "ok" else "✗ UNREACHABLE"
        nodes += (
            f'<div style="background:rgba(255,255,255,0.04);border:1px solid {color}33;'
            f'border-radius:6px;padding:10px 14px;text-align:center">'
            f'<div style="font-size:11px;font-weight:700;color:{color}">{name}</div>'
            f'<div style="font-size:10px;color:{color};margin-top:4px">{label}</div>'
            f'</div>'
        )
    return HTMLResponse(
        f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px">{nodes}</div>'
    )


@app.get("/partials/job-steps/{job_id}", response_class=HTMLResponse)
async def partial_job_steps(job_id: int):
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{SLURM_URL}/jobs/{job_id}", timeout=3.0)
            if resp.status_code != 200:
                return HTMLResponse('<p style="opacity:0.4">Job not found</p>')
            steps = resp.json()["steps"]
    except Exception:
        return HTMLResponse('<p style="opacity:0.4">Loading…</p>')

    icons = {"PENDING": "⏳", "RUNNING": "⚙", "COMPLETED": "✓", "FAILED": "✗"}
    colors = {
        "PENDING": "#9ca3af", "RUNNING": "#60a5fa",
        "COMPLETED": "#34d399", "FAILED": "#f87171"
    }
    html = ""
    for step in steps:
        s = step["state"]
        icon = icons.get(s, "?")
        color = colors.get(s, "#9ca3af")
        dur = f'{step["duration_s"]:.2f}s' if step["duration_s"] else "—"
        err = f'<div style="font-size:10px;color:#f87171;margin-top:3px">{step["error"]}</div>' if step.get("error") else ""
        html += (
            f'<div style="display:flex;align-items:start;gap:10px;padding:9px 0;'
            f'border-bottom:1px solid rgba(255,255,255,0.05)">'
            f'<span style="color:{color};font-size:15px;width:18px">{icon}</span>'
            f'<span class="mono" style="color:{color};font-weight:700;width:72px">{step["name"]}</span>'
            f'<span style="opacity:0.45;width:48px;font-size:11px">{dur}</span>'
            f'<div style="flex:1">{err}</div>'
            f'</div>'
        )
    return HTMLResponse(html or '<p style="opacity:0.4">No steps yet</p>')


@app.get("/partials/pipeline-svg/{job_id}", response_class=HTMLResponse)
async def partial_pipeline_svg(job_id: int):
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{SLURM_URL}/jobs/{job_id}", timeout=3.0)
            if resp.status_code != 200:
                return HTMLResponse("")
            job = resp.json()
    except Exception:
        return HTMLResponse("")
    return HTMLResponse(_build_pipeline_svg(job))


# ── Pipeline SVG builder ─────────────────────────────────────────

def _build_pipeline_svg(job: dict) -> str:
    """Return an inline SVG string showing the pipeline state."""
    steps = {s["name"]: s for s in job.get("steps", [])}
    job_state = job.get("state", "PENDING")

    def _node_colors(state: str) -> tuple[str, str]:
        return {
            "COMPLETED": ("rgba(52,211,153,0.15)", "#34d399"),
            "RUNNING":   ("rgba(96,165,250,0.18)", "#60a5fa"),
            "FAILED":    ("rgba(248,113,113,0.15)", "#f87171"),
            "CANCELLED": ("rgba(156,163,175,0.12)", "#9ca3af"),
        }.get(state, ("rgba(255,255,255,0.03)", "rgba(255,255,255,0.2)"))

    def _task_state(task_name: str) -> str:
        """Infer Prefect task state from job/step state."""
        if task_name in ("setup_job", "submit_job"):
            if job_state in ("RUNNING", "COMPLETED", "FAILED",
                             "CANCELLED", "TIMEOUT"):
                return "COMPLETED"
            return "PENDING"
        if task_name == "poll_status":
            if job_state == "COMPLETED":
                return "COMPLETED"
            if job_state in ("FAILED", "CANCELLED", "TIMEOUT"):
                return "FAILED"
            return "PENDING"
        if task_name == "collect_result":
            return "COMPLETED" if job_state == "COMPLETED" else "PENDING"
        return "PENDING"

    def _arrow(x1, y1, x2, y2, state: str, dashed=False) -> str:
        color = "#34d399" if state == "COMPLETED" else (
            "#60a5fa" if state == "RUNNING" else "rgba(255,255,255,0.15)"
        )
        width = "2.5" if state == "COMPLETED" else "1.5"
        dash = 'stroke-dasharray="4 2"' if dashed else ""
        marker = (
            "url(#ah-green)" if state == "COMPLETED" else (
                "url(#ah-blue)" if state == "RUNNING" else "url(#ah-dim)"
            )
        )
        return (
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="{color}" stroke-width="{width}" {dash} marker-end="{marker}"/>'
        )

    def _node(x, y, w, h, label, sublabel, state, badge="") -> str:
        fill, stroke = _node_colors(state)
        sw = "2" if state == "RUNNING" else "1.5"
        glow = 'filter="url(#s-glow)"' if state == "RUNNING" else ""
        text_color = stroke
        label_parts = label.split("_")
        ly = y + h // 2 - (5 if len(label_parts) > 1 else 0)
        label_svg = f'<text x="{x+w//2}" y="{ly}" text-anchor="middle" fill="{text_color}" font-size="9" font-family="monospace" font-weight="bold">{label}</text>'
        sub_svg = f'<text x="{x+w//2}" y="{ly+14}" text-anchor="middle" fill="{text_color}" font-size="8" opacity="0.8">{sublabel}</text>' if sublabel else ""
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {glow}/>'
            + label_svg + sub_svg
        )

    p_s = steps.get("prepare", {})
    e_s = steps.get("execute", {})
    a_s = steps.get("analyse", {})
    f_s = steps.get("finalize", {})
    p_state = p_s.get("state", "PENDING")
    e_state = e_s.get("state", "PENDING")
    a_state = a_s.get("state", "PENDING")
    f_state = f_s.get("state", "PENDING")

    setup_state = _task_state("setup_job")
    submit_state = _task_state("submit_job")
    poll_state = _task_state("poll_status")
    collect_state = _task_state("collect_result")

    p_dur  = f'✓ {p_s["duration_s"]:.2f}s' if p_s.get("duration_s") else ("⚙" if p_state=="RUNNING" else "⏳")
    e_dur  = f'✓ {e_s["duration_s"]:.2f}s' if e_s.get("duration_s") else ("⚙" if e_state=="RUNNING" else "⏳")
    a_dur  = f'✓ {a_s["duration_s"]:.2f}s' if a_s.get("duration_s") else ("⚙" if a_state=="RUNNING" else "⏳")
    f_dur  = f'✓ {f_s["duration_s"]:.2f}s' if f_s.get("duration_s") else ("⚙" if f_state=="RUNNING" else "⏳")

    svg = f'''<svg viewBox="0 0 960 190" style="width:100%" xmlns="http://www.w3.org/2000/svg">
<defs>
  <marker id="ah-green" markerWidth="7" markerHeight="5" refX="6" refY="2.5" orient="auto"><polygon points="0 0,7 2.5,0 5" fill="#34d399"/></marker>
  <marker id="ah-blue"  markerWidth="7" markerHeight="5" refX="6" refY="2.5" orient="auto"><polygon points="0 0,7 2.5,0 5" fill="#60a5fa"/></marker>
  <marker id="ah-dim"   markerWidth="7" markerHeight="5" refX="6" refY="2.5" orient="auto"><polygon points="0 0,7 2.5,0 5" fill="rgba(255,255,255,0.18)"/></marker>
  <marker id="ah-red"   markerWidth="7" markerHeight="5" refX="6" refY="2.5" orient="auto"><polygon points="0 0,7 2.5,0 5" fill="#f87171"/></marker>
  <marker id="ah-gray"  markerWidth="7" markerHeight="5" refX="6" refY="2.5" orient="auto"><polygon points="0 0,7 2.5,0 5" fill="#9ca3af"/></marker>
  <filter id="s-glow"><feGaussianBlur stdDeviation="2.5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
</defs>
<!-- Slurm box -->
<rect x="208" y="34" width="390" height="82" rx="7" fill="rgba(0,0,0,0.18)"
      stroke="rgba(96,165,250,0.25)" stroke-width="1" stroke-dasharray="4 3"/>
<text x="403" y="28" text-anchor="middle" fill="rgba(96,165,250,0.4)"
      font-size="8.5" font-family="monospace">── Mock Slurm Job #{job["job_id"]} ──</text>
{_node(8,   50, 78, 42, "setup_job",      setup_state[:8] if setup_state=="COMPLETED" else "⏳", setup_state)}
{_node(116, 50, 78, 42, "submit_job",     f'#{job["job_id"]}' if submit_state=="COMPLETED" else "⏳", submit_state)}
{_node(216, 50, 66, 42, "prepare",        p_dur, p_state)}
{_node(291, 44, 74, 54, "execute",        e_dur, e_state)}
{_node(374, 50, 66, 42, "analyse",        a_dur, a_state)}
{_node(449, 50, 66, 42, "finalize",       f_dur, f_state)}
{_node(616, 50, 80, 42, "poll_status",    "⏳" if poll_state!="COMPLETED" else "✓", poll_state)}
{_node(710, 50, 90, 42, "collect_result", "⏳" if collect_state!="COMPLETED" else "✓", collect_state)}
<!-- Arrows -->
{_arrow(86,  71, 113, 71, setup_state)}
{_arrow(194, 71, 213, 71, submit_state)}
{_arrow(282, 71, 288, 71, p_state)}
{_arrow(365, 71, 371, 71, e_state, dashed=(e_state!="COMPLETED"))}
{_arrow(440, 71, 446, 71, a_state)}
{_arrow(515, 71, 613, 71, f_state)}
{_arrow(696, 71, 707, 71, poll_state)}
<!-- Retry arcs -->
<path d="M 194,58 Q 198,36 155,33 Q 112,36 116,58" fill="none" stroke="#9ca3af"
      stroke-width="1" stroke-dasharray="3 2" marker-end="url(#ah-gray)"/>
<text x="155" y="27" text-anchor="middle" fill="rgba(156,163,175,0.5)"
      font-size="7.5" font-family="monospace">retry ×3</text>
<path d="M 696,58 Q 700,36 656,33 Q 612,36 616,58" fill="none" stroke="#9ca3af"
      stroke-width="1" stroke-dasharray="3 2" marker-end="url(#ah-gray)"/>
<text x="656" y="27" text-anchor="middle" fill="rgba(156,163,175,0.5)"
      font-size="7.5" font-family="monospace">retry ×5</text>
<!-- Alt state nodes -->
<rect x="248" y="148" width="80" height="28" rx="4" fill="rgba(156,163,175,0.07)"
      stroke="rgba(156,163,175,0.3)" stroke-width="1" stroke-dasharray="3 2"/>
<text x="288" y="166" text-anchor="middle" fill="#9ca3af" font-size="9" font-family="monospace">CANCELLED</text>
<rect x="396" y="148" width="80" height="28" rx="4" fill="rgba(248,113,113,0.07)"
      stroke="rgba(248,113,113,0.3)" stroke-width="1" stroke-dasharray="3 2"/>
<text x="436" y="166" text-anchor="middle" fill="#f87171" font-size="9" font-family="monospace">FAILED</text>
<rect x="626" y="148" width="80" height="28" rx="4" fill="rgba(251,146,60,0.07)"
      stroke="rgba(251,146,60,0.3)" stroke-width="1" stroke-dasharray="3 2"/>
<text x="666" y="166" text-anchor="middle" fill="#fb923c" font-size="9" font-family="monospace">TIMEOUT</text>
<!-- Alt path arrows -->
<line x1="328" y1="97" x2="290" y2="146" stroke="#9ca3af" stroke-width="1"
      stroke-dasharray="3 2" marker-end="url(#ah-gray)"/>
<line x1="365" y1="97" x2="419" y2="146" stroke="#f87171" stroke-width="1"
      stroke-dasharray="3 2" marker-end="url(#ah-red)"/>
<line x1="656" y1="92" x2="656" y2="146" stroke="#fb923c" stroke-width="1"
      stroke-dasharray="3 2" marker-end="url(#ah-gray)"/>
</svg>'''
    return svg


# ── Helpers ──────────────────────────────────────────────────────

def _elapsed(job: dict) -> str:
    if job.get("finished_at") and job.get("started_at"):
        from datetime import datetime, timezone
        try:
            start = datetime.fromisoformat(job["started_at"])
            end = datetime.fromisoformat(job["finished_at"])
            return f"{(end - start).total_seconds():.1f}s"
        except Exception:
            pass
    if job["state"] == "RUNNING" and job.get("started_at"):
        from datetime import datetime, timezone
        try:
            start = datetime.fromisoformat(job["started_at"])
            elapsed = (datetime.now(timezone.utc) - start).total_seconds()
            return f"{elapsed:.0f}s…"
        except Exception:
            pass
    return "—"


def _submitted_ago(job: dict) -> str:
    from datetime import datetime, timezone
    try:
        sub = datetime.fromisoformat(job["submitted_at"])
        secs = (datetime.now(timezone.utc) - sub).total_seconds()
        if secs < 60:
            return f"{int(secs)}s ago"
        if secs < 3600:
            return f"{int(secs/60)}m ago"
        return f"{int(secs/3600)}h ago"
    except Exception:
        return "—"
