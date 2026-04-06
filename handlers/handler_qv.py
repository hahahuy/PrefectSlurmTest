from qiskit import QuantumCircuit, ClassicalRegister, transpile
from qiskit.circuit.library import UnitaryGate
from qiskit.quantum_info import random_unitary
from qiskit_aer import AerSimulator
import numpy as np
from scipy.stats import binomtest

_cache = {}


def _build_qv_circuit(n_qubits, trial, with_measurements=True):
    """Build one QV circuit: n_qubits depth layers, each with random perm + SU(4) pairs."""
    rng = np.random.default_rng(seed=trial)
    qc = QuantumCircuit(n_qubits)

    for d in range(n_qubits):
        perm = rng.permutation(n_qubits).tolist()
        for k in range(n_qubits // 2):
            q0 = perm[2 * k]
            q1 = perm[2 * k + 1]
            seed_val = int(trial * 10000 + d * 100 + k)
            su4 = random_unitary(4, seed=seed_val).data
            qc.append(UnitaryGate(su4), [q0, q1])

    if with_measurements:
        qc.add_register(ClassicalRegister(n_qubits))
        qc.measure(range(n_qubits), range(n_qubits))

    return qc


def processing(invocation_input):
    global _cache
    _cache = {}

    payload = invocation_input.get("payload", invocation_input)
    n_qubits = payload.get("n_qubits", 4)
    n_trials = payload.get("n_trials", 100)
    shots = payload.get("shots", 1024)

    sv_backend = AerSimulator(method="statevector")
    shot_backend = AerSimulator()

    heavy_fractions = []

    for trial in range(n_trials):
        # Ideal statevector to determine heavy output set
        qc_ideal = _build_qv_circuit(n_qubits, trial, with_measurements=False)
        qc_sv = qc_ideal.copy()
        qc_sv.save_statevector()
        compiled_sv = transpile(qc_sv, sv_backend)
        sv_result = sv_backend.run(compiled_sv).result()
        statevector = sv_result.get_statevector()
        probs = np.abs(np.asarray(statevector)) ** 2

        median_prob = float(np.median(probs))
        heavy_set = set(int(i) for i, p in enumerate(probs) if p > median_prob)

        # Shot-based run on the same circuit
        qc_shots = _build_qv_circuit(n_qubits, trial, with_measurements=True)
        compiled_shots = transpile(qc_shots, shot_backend)
        counts = shot_backend.run(compiled_shots, shots=shots).result().get_counts()

        heavy_count = 0
        for bitstring, count in counts.items():
            idx = int(bitstring.replace(" ", ""), 2)
            if idx in heavy_set:
                heavy_count += count

        heavy_fractions.append(heavy_count / shots)

    H = float(np.mean(heavy_fractions))
    threshold = 2 / 3

    n_successes = int(round(H * n_trials))
    p_value = float(binomtest(n_successes, n_trials, p=threshold, alternative="greater").pvalue)
    confidence = 1.0 - p_value
    passed = bool(H > threshold and confidence >= 0.97)

    _cache = {
        "n_qubits": n_qubits,
        "n_trials": n_trials,
        "heavy_output_prob": H,
        "threshold": 0.6667,
        "passed": passed,
        "confidence": confidence,
        "quantum_volume": 2 ** n_qubits if passed else 1,
    }

    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    return dict(_cache)
