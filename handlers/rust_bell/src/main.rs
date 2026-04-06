// Bell state (|00> + |11>)/sqrt(2) via roqoqo 1.x → QASM2 stdout
use roqoqo::Circuit;
use roqoqo::operations::{DefinitionBit, Hadamard, CNOT, MeasureQubit};
use roqoqo_qasm::Backend;

fn main() {
    let mut circuit = Circuit::new();
    circuit += DefinitionBit::new("ro".to_string(), 2, true);
    circuit += Hadamard::new(0);
    circuit += CNOT::new(0, 1);
    circuit += MeasureQubit::new(0, "ro".to_string(), 0);
    circuit += MeasureQubit::new(1, "ro".to_string(), 1);

    // Backend::new(qubit_register_name, qasm_version)
    let backend = Backend::new(None, Some("2.0".to_string()))
        .expect("Backend init failed");
    let qasm = backend
        .circuit_to_qasm_str(&circuit)
        .expect("QASM serialisation failed");
    print!("{}", qasm);
}
