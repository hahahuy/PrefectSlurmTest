from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister

from quapp_utils import HandlerContext, counts_safe, get_payload


def circuit_preparation_fn(ctx: HandlerContext | None = None) -> QuantumCircuit:
    # Accepts optional ctx for quapp_local typed contract;
    # falls back to get_payload() when called zero-arg by the executor.
    payload = ctx.input if ctx is not None else get_payload()

    qubit_name = payload["qubit_name"]
    clbit_name = payload["classical_bit_name"]

    if qubit_name.startswith("'") and qubit_name.endswith("'"):
        qubit_name = qubit_name[1:-1]
    if clbit_name.startswith("'") and clbit_name.endswith("'"):
        clbit_name = clbit_name[1:-1]

    qr = QuantumRegister(payload["qubit_number"], qubit_name)
    cr = ClassicalRegister(payload["classical_bit_number"], clbit_name)

    qc = QuantumCircuit(qr, cr)
    qc.h(qr)
    qc.measure(qr, cr)

    return qc


def post_processing_fn(result) -> dict:
    # result may be a QuappResult (quapp_local) or a raw job result (executor).
    job_result  = getattr(result, "raw", result)
    counts      = job_result.get_counts()
    total_shots = sum(counts.values())

    counts_out = counts_safe(counts)
    probs_safe = {
        "s_" + state: round(cnt / total_shots, 6)
        for state, cnt in sorted(counts.items())
    }

    return {
        "counts":               counts_out,
        "probabilities":        probs_safe,
        "total_shots":          total_shots,
        "status":               job_result.status,
        "success":              job_result.success,
        "backend":              job_result.backend_name,
        "job_id":               job_result.job_id,
        "time_taken_s":         round(job_result.time_taken, 4),
        # reproducibility fields (present only when called via quapp_local)
        "transpiler_version":   getattr(result, "transpiler_version", None),
        "circuit_depth_before": getattr(result, "circuit_depth_before", None),
        "circuit_depth_after":  getattr(result, "circuit_depth_after", None),
        "swap_count":           getattr(result, "swap_count", None),
    }
