"""Run all handlers (qiskit, qasm2, qasm3, cpp/cuda_q, rust/roqoqo) through the ingestion pipeline."""
import multiprocessing
multiprocessing.set_start_method("fork", force=True)

import time
from pathlib import Path
from src.ingestion.pipeline import ingest
from src.mock_slurm.models import JobSubmit, JobState
from src.mock_slurm.scheduler import Scheduler
import tempfile

ROOT = Path("handlers")

# Collect (source_path, cargo_toml_or_None, display_name)
entries = []

for h in sorted(ROOT.glob("*")):
    if not h.is_file():
        # Rust crate directory: look for Cargo.toml + single .rs source
        cargo = h / "Cargo.toml"
        rs_files = list(h.glob("src/*.rs"))
        if cargo.exists() and rs_files:
            entries.append((rs_files[0], cargo, h.name))
        continue
    entries.append((h, None, h.name))

tmpdir = tempfile.mkdtemp()
jobs_dir = Path(tmpdir) / "jobs"
jobs_dir.mkdir()
scheduler = Scheduler(max_workers=6, jobs_dir=jobs_dir)

job_map = {}   # job_id -> (display_name, spec_or_None)

print(f"{'Handler':<35} {'Lang':<10} {'Qubits':<7} {'Depth':<6} Ingest")
print("-" * 75)

for src, cargo, name in entries:
    try:
        spec = ingest(source_path=src, payload={}, shots=512, cargo_toml=cargo)
        req = JobSubmit(handler_path="", payload={}, shots=512, ir_payload=spec.qasm3_str)
        job_id = scheduler.submit(req)
        job_map[job_id] = (name, spec)
        print(f"{name:<35} {spec.source_language:<10} {spec.metadata.num_qubits:<7} {spec.metadata.depth:<6} OK (job={job_id})")
    except Exception as e:
        print(f"{name:<35} {'?':<10} {'?':<7} {'?':<6} FAIL: {e}")

print(f"\nWaiting for {len(job_map)} jobs (max 120s)...")
deadline = time.time() + 120.0
pending = set(job_map.keys())
while pending and time.time() < deadline:
    for jid in list(pending):
        r = scheduler.get(jid)
        if r and r.state in (JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED, JobState.TIMEOUT):
            pending.discard(jid)
    if pending:
        time.sleep(0.3)

print(f"\n{'Handler':<35} {'State':<12} {'Top gates':<35} Error")
print("-" * 95)
passed = failed = 0
for jid, (name, spec) in sorted(job_map.items()):
    r = scheduler.get(jid)
    state = r.state.value if r else "NO_RECORD"
    gates = ""
    if spec:
        gates = ", ".join(f"{g}×{n}" for g, n in list(spec.metadata.gate_counts.items())[:3])
    err = (r.error or "")[:45] if r and r.error else ""
    mark = "✓" if state == "COMPLETED" else "✗"
    print(f"{mark} {name:<33} {state:<12} {gates:<35} {err}")
    if state == "COMPLETED":
        passed += 1
    else:
        failed += 1

if pending:
    print(f"\nTIMED OUT: {[job_map[j][0] for j in pending]}")
    failed += len(pending)

print(f"\n{passed}/{passed + failed} passed")
