// cudaq_bv.cpp — Bernstein-Vazirani algorithm using CUDA-Q SDK
// Hidden secret: s = 0b101 (5) on 3 query qubits
// A single query recovers s exactly; correct outcome is |101> with prob 1.
// Compile: nvq++ cudaq_bv.cpp -o cudaq_bv
// Emits OpenQASM 3 to stdout via cudaq::translate

#include <cudaq.h>
#include <iostream>

// Oracle: Uf|x>|y> = |x>|y XOR (s·x)>  where s = 101
// Implemented as CNOT from q[0] and q[2] to ancilla q[3].
struct BVKernel {
    void operator()() __qpu__ {
        // q[0..2] = query register, q[3] = ancilla
        cudaq::qvector<4> q;

        // Prepare ancilla in |->
        x(q[3]);

        // Hadamard on all qubits
        h(q[0]);
        h(q[1]);
        h(q[2]);
        h(q[3]);

        // Oracle for s = 101: CNOT q[0]->q[3], CNOT q[2]->q[3]
        cx(q[0], q[3]);
        cx(q[2], q[3]);

        // Hadamard on query register
        h(q[0]);
        h(q[1]);
        h(q[2]);

        // Measure query register — expect |101>
        mz(q[0]);
        mz(q[1]);
        mz(q[2]);
    }
};

int main() {
    auto qasm3 = cudaq::translate(BVKernel{},
                                  cudaq::TranslationUnit::OpenQASM3);
    std::cout << qasm3;
    return 0;
}
