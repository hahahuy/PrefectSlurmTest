#!/usr/bin/env python3
"""
test_handlers.py — Non-interactive smoke test for all new algorithm handlers.

Run from project root:
    python test_handlers.py

Each handler is run through quapp_local.run_pipeline() with a minimal payload
so the full Option-C pipeline (processing → placeholder → post_processing) is
exercised without opening any GUI windows.
"""
from __future__ import annotations

import os
import sys
import time
import traceback

# Suppress all matplotlib windows before any other import
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.show = lambda *a, **k: None  # belt-and-suspenders

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from qiskit_aer import AerSimulator
from quapp_local import run_pipeline


# ---------------------------------------------------------------------------
# Handler test matrix — minimal payloads for speed
# ---------------------------------------------------------------------------

HANDLERS = [
    {
        "name": "handler_qaoa",
        "path": "src/test/handler_qaoa.py",
        "device": "aer_simulator",
        "backend": lambda: AerSimulator(),
        "shots": 512,
        "payload": {
            "edges": [[0, 1], [1, 2], [2, 3], [3, 0]],
            "n_nodes": 4,
            "p": 1,
            "optimizer": "COBYLA",
            "max_iter": 30,
        },
    },
    {
        "name": "handler_vqe",
        "path": "src/test/handler_vqe.py",
        "device": "aer_simulator_statevector",
        "backend": lambda: AerSimulator(method="statevector"),
        "shots": 512,
        "payload": {
            "bond_length": 0.735,
            "optimizer": "COBYLA",
            "max_iter": 30,
            "ansatz": "RealAmplitudes",
            "reps": 1,
        },
    },
    {
        "name": "handler_rb",
        "path": "src/test/handler_rb.py",
        "device": "aer_simulator_stabilizer",
        "backend": lambda: AerSimulator(method="stabilizer"),
        "shots": 256,
        "payload": {
            "qubit": 0,
            "lengths": [1, 5, 10],
            "n_seeds": 3,
            "interleaved_gate": None,
        },
    },
    {
        "name": "handler_qv",
        "path": "src/test/handler_qv.py",
        "device": "aer_simulator",
        "backend": lambda: AerSimulator(),
        "shots": 256,
        "payload": {
            "n_qubits": 2,
            "n_trials": 5,
        },
    },
    {
        "name": "handler_mirror",
        "path": "src/test/handler_mirror.py",
        "device": "aer_simulator_stabilizer",
        "backend": lambda: AerSimulator(method="stabilizer"),
        "shots": 256,
        "payload": {
            "n_qubits": 2,
            "depths": [2, 4, 8],
            "n_samples": 5,
        },
    },
    {
        "name": "handler_tomo_state",
        "path": "src/test/handler_tomo_state.py",
        "device": "aer_simulator",
        "backend": lambda: AerSimulator(),
        "shots": 512,
        "payload": {
            "n_qubits": 2,
            "state": "bell",
            "shots_per_basis": 512,
        },
    },
    {
        "name": "handler_tomo_process",
        "path": "src/test/handler_tomo_process.py",
        "device": "aer_simulator",
        "backend": lambda: AerSimulator(),
        "shots": 512,
        "payload": {
            "n_qubits": 1,
            "gate": "H",
            "shots_per_basis": 512,
        },
    },
]


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def run_test(cfg: dict) -> tuple[bool, float, str | None]:
    t0 = time.perf_counter()
    try:
        run_pipeline(
            handler_path=cfg["path"],
            device_name=cfg["device"],
            backend_factory=cfg["backend"],
            shots=cfg["shots"],
            payload=cfg["payload"],
        )
        return True, time.perf_counter() - t0, None
    except SystemExit as exc:
        return False, time.perf_counter() - t0, f"SystemExit({exc.code})"
    except Exception as exc:
        tb = traceback.format_exc(limit=3)
        return False, time.perf_counter() - t0, f"{exc!r}\n{tb}"


def main() -> None:
    # Optionally filter by name: python test_handlers.py handler_vqe
    filter_name = sys.argv[1] if len(sys.argv) > 1 else None
    suite = [h for h in HANDLERS if filter_name is None or filter_name in h["name"]]

    print("\n" + "=" * 62)
    print("  Quapp Handler Smoke Tests")
    print("=" * 62 + "\n")

    results: list[tuple[str, bool, float, str | None]] = []
    for cfg in suite:
        print(f"  [{cfg['name']}]")
        ok, elapsed, err = run_test(cfg)
        status = "\033[32mPASS\033[0m" if ok else "\033[31mFAIL\033[0m"
        print(f"  → {status}  ({elapsed:.1f}s)\n")
        if err and not ok:
            for line in err.splitlines():
                print(f"     {line}")
            print()
        results.append((cfg["name"], ok, elapsed, err))

    passed = sum(1 for _, ok, _, _ in results if ok)
    print("-" * 62)
    print(f"  {passed}/{len(results)} passed\n")
    for name, ok, elapsed, _ in results:
        mark = "✓" if ok else "✗"
        print(f"  {mark} {name:<34}  {elapsed:6.1f}s")
    print()
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
