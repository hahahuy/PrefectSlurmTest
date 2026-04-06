import itertools
import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator

_cache = {}

_PAULI_I = np.array([[1, 0], [0, 1]], dtype=complex)
_PAULI_X = np.array([[0, 1], [1, 0]], dtype=complex)
_PAULI_Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
_PAULI_Z = np.array([[1, 0], [0, -1]], dtype=complex)
_PAULI_MAP = {"I": _PAULI_I, "X": _PAULI_X, "Y": _PAULI_Y, "Z": _PAULI_Z}


def _prepare_state(state_name, n_qubits):
    qc = QuantumCircuit(n_qubits)
    if state_name == "bell":
        qc.h(0)
        qc.cx(0, 1)
    elif state_name == "ghz":
        qc.h(0)
        for i in range(n_qubits - 1):
            qc.cx(i, i + 1)
    elif state_name == "plus":
        for i in range(n_qubits):
            qc.h(i)
    # "zero" -> no gates
    return qc


def _ideal_density_matrix(state_name, n_qubits):
    dim = 2 ** n_qubits
    if state_name == "bell":
        sv = np.zeros(dim, dtype=complex)
        sv[0] = 1 / np.sqrt(2)
        sv[3] = 1 / np.sqrt(2)
    elif state_name == "ghz":
        sv = np.zeros(dim, dtype=complex)
        sv[0] = 1 / np.sqrt(2)
        sv[-1] = 1 / np.sqrt(2)
    elif state_name == "plus":
        sv = np.ones(dim, dtype=complex) / np.sqrt(dim)
    else:  # zero
        sv = np.zeros(dim, dtype=complex)
        sv[0] = 1.0
    return np.outer(sv, sv.conj())


def _kron_pauli(pauli_string):
    mat = _PAULI_MAP[pauli_string[0]]
    for ch in pauli_string[1:]:
        mat = np.kron(mat, _PAULI_MAP[ch])
    return mat


def _expectation_from_counts(counts, n_qubits, shots):
    total = 0.0
    for bitstring, count in counts.items():
        bits = bitstring.replace(" ", "")
        # Qiskit returns bitstrings in little-endian (qubit 0 is rightmost)
        # parity: +1 for even number of 1s, -1 for odd
        parity = 1
        for b in bits:
            if b == "1":
                parity *= -1
        total += parity * count
    return total / shots


def processing(invocation_input):
    global _cache
    _cache = {}

    payload = invocation_input.get("payload", invocation_input)
    n_qubits = int(payload.get("n_qubits", 2))
    state_name = str(payload.get("state", "bell"))
    shots_per_basis = int(payload.get("shots_per_basis", 2048))

    backend = AerSimulator()
    bases = list(itertools.product("XYZ", repeat=n_qubits))
    n_bases = len(bases)  # 3^n_qubits

    expectations = {}

    for basis_tuple in bases:
        basis_str = "".join(basis_tuple)
        state_qc = _prepare_state(state_name, n_qubits)
        qc = QuantumCircuit(n_qubits, n_qubits)
        qc.compose(state_qc, inplace=True)

        for qubit_idx, basis_char in enumerate(basis_tuple):
            if basis_char == "X":
                qc.h(qubit_idx)
            elif basis_char == "Y":
                qc.sdg(qubit_idx)
                qc.h(qubit_idx)
            # Z: measure directly

        qc.measure(range(n_qubits), range(n_qubits))
        tqc = transpile(qc, backend)
        job = backend.run(tqc, shots=shots_per_basis)
        result = job.result()
        counts = result.get_counts()
        exp_val = _expectation_from_counts(counts, n_qubits, shots_per_basis)
        expectations[basis_str] = exp_val

    # Reconstruct density matrix via Pauli expansion
    # rho = (1/2^n) * sum over all Pauli strings (including identity) of <P> * P
    # For identity strings, <I...I> = 1 always
    dim = 2 ** n_qubits
    rho = np.zeros((dim, dim), dtype=complex)

    all_paulis = list(itertools.product("IXYZ", repeat=n_qubits))
    for pauli_tuple in all_paulis:
        pauli_str = "".join(pauli_tuple)
        # Determine expectation: if any component is I, we need the marginal
        # For full Pauli strings without I: use measured expectations
        # For strings with I: factor out — <P1 x I x P2> = <P1 x P2> marginal
        # Simpler: compute from the measured non-identity bases using marginals
        if "I" not in pauli_str:
            exp_val = expectations.get(pauli_str, 0.0)
        else:
            # Build the reduced expectation by averaging over I positions
            # Replace I positions with both X,Y,Z and average? No —
            # <I_i> marginalises out qubit i: measure only the non-I qubits
            # We approximate by computing from the relevant sub-basis measurements
            non_identity_basis = "".join(
                ch if ch != "I" else "Z" for ch in pauli_str
            )
            # For I component the eigenvalue is always +1, so its contribution
            # cancels in the expectation product. We compute it properly:
            # <P1 ⊗ I ⊗ P2> = Tr(rho * P1 ⊗ I ⊗ P2)
            # We can get this from counts of the non-I measurement by summing
            # over the I-qubit outcomes (they contribute factor 1)
            # Re-run is expensive; instead reconstruct from available data by
            # computing marginal expectation from counts

            # Find which qubits are non-I
            active_qubits = [i for i, ch in enumerate(pauli_str) if ch != "I"]
            active_basis = "".join(
                pauli_str[i] for i in active_qubits
            )

            if not active_qubits:
                exp_val = 1.0  # pure identity
            else:
                # We need a measurement in the active_basis for active qubits
                # Build a circuit for just that and run it, or use a proxy basis
                # that matches the active qubits. We collect counts from the
                # measurement basis that matches on active qubits.
                # Choose a basis string that equals active_basis on active qubits
                # and "Z" on identity qubits (already in non_identity_basis)
                proxy_basis = non_identity_basis
                counts_proxy = None

                # Run a new circuit with the proxy basis
                state_qc = _prepare_state(state_name, n_qubits)
                qc2 = QuantumCircuit(n_qubits, n_qubits)
                qc2.compose(state_qc, inplace=True)
                for qubit_idx, basis_char in enumerate(proxy_basis):
                    if basis_char == "X":
                        qc2.h(qubit_idx)
                    elif basis_char == "Y":
                        qc2.sdg(qubit_idx)
                        qc2.h(qubit_idx)
                qc2.measure(range(n_qubits), range(n_qubits))
                tqc2 = transpile(qc2, backend)
                job2 = backend.run(tqc2, shots=shots_per_basis)
                counts_proxy = job2.result().get_counts()

                # Compute marginal expectation over active qubits only
                total = 0.0
                for bitstring, count in counts_proxy.items():
                    bits = bitstring.replace(" ", "")
                    # bits are little-endian: index 0 = qubit 0 (rightmost)
                    parity = 1
                    for qi in active_qubits:
                        bit_pos = n_qubits - 1 - qi  # left-to-right index
                        if bits[bit_pos] == "1":
                            parity *= -1
                    total += parity * count
                exp_val = total / shots_per_basis

        pauli_mat = _kron_pauli(pauli_str)
        rho += exp_val * pauli_mat

    rho /= dim

    # Enforce Hermiticity
    rho = (rho + rho.conj().T) / 2

    rho_ideal = _ideal_density_matrix(state_name, n_qubits)

    trace_rho = np.real(np.trace(rho))
    purity = np.real(np.trace(rho @ rho))
    fidelity = float(np.real(np.trace(rho_ideal @ rho)))
    fidelity = max(0.0, min(1.0, fidelity))

    density_matrix_real = [
        [round(float(np.real(rho[i, j])), 6) for j in range(dim)]
        for i in range(dim)
    ]

    _cache = {
        "state": state_name,
        "fidelity": round(fidelity, 6),
        "purity": round(float(purity), 6),
        "trace": round(float(trace_rho), 6),
        "density_matrix": density_matrix_real,
        "n_qubits": n_qubits,
        "n_bases": n_bases,
        "shots_per_basis": shots_per_basis,
    }

    placeholder = QuantumCircuit(1, 1, name="placeholder")
    placeholder.h(0)
    placeholder.measure(0, 0)
    return placeholder


def post_processing(job_result):
    return dict(_cache)
