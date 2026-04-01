from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import random_clifford, Clifford
from qiskit_aer import AerSimulator
import numpy as np
from scipy.optimize import curve_fit

_cache = {}


def _rb_decay(m, A, alpha, B):
    return A * alpha**m + B


def processing(invocation_input):
    global _cache
    _cache = {}

    payload = invocation_input.get("payload", invocation_input)
    qubit = payload.get("qubit", 0)
    lengths = payload.get("lengths", [1, 10, 20, 50, 100, 200])
    n_seeds = payload.get("n_seeds", 20)
    interleaved_gate = payload.get("interleaved_gate", None)
    shots = payload.get("shots", 1024)

    backend = AerSimulator(method="stabilizer")

    survival_probs = []

    for length in lengths:
        seed_probs = []
        for seed in range(n_seeds):
            qc = QuantumCircuit(1, 1)

            product = Clifford(QuantumCircuit(1))
            cliffords = []
            for i in range(length):
                cliff = random_clifford(1, seed=seed * max(lengths) + length * seed + i)
                cliffords.append(cliff)
                qc.compose(cliff.to_circuit(), inplace=True)
                if interleaved_gate is not None:
                    interleaved_cliff = Clifford(interleaved_gate)
                    qc.compose(interleaved_gate, inplace=True)
                    product = product.compose(interleaved_cliff).compose(cliff)
                else:
                    product = product.compose(cliff)

            inverse = product.adjoint()
            qc.compose(inverse.to_circuit(), inplace=True)
            qc.measure(0, 0)

            compiled = transpile(qc, backend)
            job = backend.run(compiled, shots=shots)
            result = job.result()
            counts = result.get_counts()
            survival = counts.get("0", 0) / shots
            seed_probs.append(survival)

        survival_probs.append(float(np.mean(seed_probs)))

    lengths_arr = np.array(lengths, dtype=float)
    probs_arr = np.array(survival_probs)

    p0 = [0.5, 0.99, 0.25]
    bounds = ([0, 0, 0], [1, 1, 1])
    try:
        popt, _ = curve_fit(_rb_decay, lengths_arr, probs_arr, p0=p0, bounds=bounds, maxfev=10000)
        A, alpha, B = float(popt[0]), float(popt[1]), float(popt[2])
    except RuntimeError:
        A, alpha, B = float("nan"), float("nan"), float("nan")

    d = 2
    epc = (1 - alpha) * (d - 1) / d if not np.isnan(alpha) else float("nan")

    if not np.isnan(alpha):
        fit_vals = _rb_decay(lengths_arr, A, alpha, B)
        fit_residuals = [float(abs(f - m)) for f, m in zip(fit_vals, survival_probs)]
    else:
        fit_residuals = [float("nan")] * len(lengths)

    _cache = {
        "lengths": list(lengths),
        "survival_probs": survival_probs,
        "alpha": alpha,
        "A": A,
        "B": B,
        "epc": float(epc),
        "fit_residuals": fit_residuals,
        "n_seeds": n_seeds,
        "shots_per_seed": shots,
    }

    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    return dict(_cache)
