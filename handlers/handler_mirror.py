from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import random_clifford
from qiskit.synthesis import synth_clifford_full
from qiskit_aer import AerSimulator
import numpy as np
from scipy.optimize import curve_fit

_cache = {}


def _mirror_decay(d, A, f):
    return A * f**d


def processing(invocation_input):
    global _cache
    _cache = {}

    payload = invocation_input.get("payload", invocation_input)
    n_qubits = payload.get("n_qubits", 2)
    depths = payload.get("depths", [2, 4, 8, 16, 32])
    n_samples = payload.get("n_samples", 30)
    shots = payload.get("shots", 1024)

    backend = AerSimulator(method="stabilizer")
    zero_string = "0" * n_qubits

    survival_probs = []

    for depth in depths:
        half = depth // 2
        sample_probs = []

        for sample in range(n_samples):
            qc = QuantumCircuit(n_qubits, n_qubits)

            forward_cliffords = []
            for layer in range(half):
                cliff = random_clifford(n_qubits, seed=sample * 1000 + layer)
                qc.compose(synth_clifford_full(cliff), inplace=True)
                forward_cliffords.append(cliff)

            for cliff in reversed(forward_cliffords):
                qc.compose(synth_clifford_full(cliff.adjoint()), inplace=True)

            qc.measure(range(n_qubits), range(n_qubits))

            compiled = transpile(qc, backend, optimization_level=0)
            job = backend.run(compiled, shots=shots)
            result = job.result()
            counts = result.get_counts()
            p_survive = counts.get(zero_string, 0) / shots
            sample_probs.append(p_survive)

        survival_probs.append(float(np.mean(sample_probs)))

    depths_arr = np.array(depths, dtype=float)
    probs_arr = np.array(survival_probs)

    p0 = [1.0, 0.99]
    bounds = ([0, 0], [1, 1])
    try:
        popt, _ = curve_fit(_mirror_decay, depths_arr, probs_arr, p0=p0, bounds=bounds, maxfev=10000)
        A, f = float(popt[0]), float(popt[1])
    except RuntimeError:
        A, f = float("nan"), float("nan")

    if not np.isnan(f):
        polarization_fit = [float(_mirror_decay(d, A, f)) for d in depths]
    else:
        polarization_fit = [float("nan")] * len(depths)

    _cache = {
        "depths": list(depths),
        "survival_probs": survival_probs,
        "layer_fidelity": f,
        "A": A,
        "polarization_fit": polarization_fit,
        "n_samples": n_samples,
        "n_qubits": n_qubits,
    }

    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    return dict(_cache)
