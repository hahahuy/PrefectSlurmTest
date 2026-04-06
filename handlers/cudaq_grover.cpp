// cudaq_grover.cpp — 2-qubit Grover's search using CUDA-Q SDK
// Target state: |11> (oracle marks the |11> state)
// 1 Grover iteration optimal for N=4 items; |11> dominant with ~100% prob.
// Compile: nvq++ cudaq_grover.cpp -o cudaq_grover
// Emits OpenQASM 3 to stdout via cudaq::translate

#include <cudaq.h>
#include <iostream>

struct GroverKernel {
    void operator()() __qpu__ {
        cudaq::qvector<2> q;

        // Initialise uniform superposition
        h(q[0]);
        h(q[1]);

        // Oracle: phase-flip |11> via CZ  (CZ = H·CNOT·H on target)
        h(q[1]);
        cx(q[0], q[1]);
        h(q[1]);

        // Diffusion operator: 2|s><s| - I
        h(q[0]);
        h(q[1]);
        x(q[0]);
        x(q[1]);
        h(q[1]);
        cx(q[0], q[1]);
        h(q[1]);
        x(q[0]);
        x(q[1]);
        h(q[0]);
        h(q[1]);

        mz(q[0]);
        mz(q[1]);
    }
};

int main() {
    auto qasm3 = cudaq::translate(GroverKernel{},
                                  cudaq::TranslationUnit::OpenQASM3);
    std::cout << qasm3;
    return 0;
}
