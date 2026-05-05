#!/usr/bin/env python3
"""
run_demo.py — Quapp HPC Demo Launcher
Preflight → spawn 4 processes → health-check loop → ready banner → Ctrl+C shutdown.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

PORTS = {"SLURM": 8001, "PREFECT": 4200, "DASH": 8002}
COLORS = {
    "SLURM  ": "\033[94m",  # blue
    "PREFECT": "\033[92m",  # green
    "WORKER ": "\033[92m",  # green
    "DASH   ": "\033[95m",  # magenta
}
RESET = "\033[0m"


# ── Preflight ────────────────────────────────────────────────────


def preflight() -> None:
    print("\n⚛  Quapp HPC Demo — Preflight checks\n")

    # Required packages
    missing = []
    for pkg in [
        "prefect",
        "fastapi",
        "uvicorn",
        "httpx",
        "jinja2",
        "qiskit",
        "qiskit_aer",
    ]:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)
    if missing:
        print(f"  [ERROR] Missing packages: {', '.join(missing)}")
        print("          Run: pip install -r requirements.txt")
        sys.exit(1)
    print("  ✓ All packages importable")

    # Port availability
    for name, port in PORTS.items():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                print(f"  [ERROR] Port {port} ({name}) is already in use.")
                print(f"          Find the process: netstat -ano | findstr :{port}")
                sys.exit(1)
    print(f"  ✓ Ports {list(PORTS.values())} are free")

    # Handler file
    if not Path("handlers/handler.py").is_file():
        print("  [ERROR] handlers/handler.py not found.")
        print("          Ensure you are running from the project root.")
        sys.exit(1)
    print("  ✓ handlers/handler.py found")

    # Create jobs dir
    Path("jobs").mkdir(exist_ok=True)
    print("  ✓ jobs/ directory ready\n")


# ── Process management ───────────────────────────────────────────


def _stream(proc: subprocess.Popen, prefix: str) -> None:
    color = COLORS.get(prefix, "")
    for line in iter(proc.stdout.readline, b""):
        sys.stdout.write(f"{color}[{prefix}]{RESET} {line.decode(errors='replace')}")
        sys.stdout.flush()


def spawn_processes() -> list[subprocess.Popen]:
    commands = [
        (
            "SLURM  ",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "src.mock_slurm.server:app",
                "--port",
                "8001",
                "--log-level",
                "warning",
            ],
        ),
        ("PREFECT", ["prefect", "server", "start", "--port", "4200"]),
        ("WORKER ", [sys.executable, "-m", "src.prefect_flow.flow"]),
        (
            "DASH   ",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "src.dashboard.server:app",
                "--port",
                "8002",
                "--log-level",
                "warning",
            ],
        ),
    ]
    procs = []
    for prefix, cmd in commands:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        t = threading.Thread(target=_stream, args=(proc, prefix), daemon=True)
        t.start()
        procs.append(proc)
        time.sleep(0.3)
    return procs


# ── Health check ─────────────────────────────────────────────────


def wait_for_health(timeout: int = 40) -> None:
    import urllib.error
    import urllib.request

    checks = {
        "Mock Slurm": "http://localhost:8001/health",
        "Prefect": "http://localhost:4200/api/health",
        "Dashboard": "http://localhost:8002/health",
    }
    deadline = time.time() + timeout
    pending = dict(checks)
    sys.stdout.write("\n  Waiting for services")
    sys.stdout.flush()

    while pending and time.time() < deadline:
        for name, url in list(pending.items()):
            try:
                urllib.request.urlopen(url, timeout=1)
                del pending[name]
                sys.stdout.write(f"\n  ✓ {name} ready")
                sys.stdout.flush()
            except Exception:
                pass
        if pending:
            sys.stdout.write(".")
            sys.stdout.flush()
            time.sleep(1)

    if pending:
        print(f"\n\n  [WARN] Services not ready after {timeout}s: {list(pending)}")
        print("         The demo may still work — check the logs above.\n")
    else:
        print()


# ── Ready banner ─────────────────────────────────────────────────


def print_banner() -> None:
    print("\n" + "=" * 56)
    print("  ✓  Quapp HPC Demo is running!")
    print("=" * 56)
    print(f"  Dashboard  →  http://localhost:8002")
    print(f"  Prefect UI →  http://localhost:4200")
    print(f"  Mock Slurm →  http://localhost:8001")
    print("=" * 56)
    print("  Press Ctrl+C to stop all services\n")


# ── Shutdown ─────────────────────────────────────────────────────


def shutdown(procs: list[subprocess.Popen]) -> None:
    print("\n\n  Shutting down…")
    for proc in procs:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.time() + 5
    for proc in procs:
        remaining = max(0, deadline - time.time())
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("  All processes stopped.\n")


# ── Main ─────────────────────────────────────────────────────────


def main() -> None:
    preflight()
    procs = spawn_processes()

    try:
        wait_for_health()
        print_banner()
        # Block until Ctrl+C
        while True:
            time.sleep(1)
            # Check if any process died unexpectedly
            for proc in procs:
                if proc.poll() is not None:
                    print(f"\n  [WARN] A process exited with code {proc.returncode}")
    except KeyboardInterrupt:
        pass
    finally:
        shutdown(procs)


if __name__ == "__main__":
    main()
