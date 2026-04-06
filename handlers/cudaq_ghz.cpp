// cudaq_ghz.cpp — 4-qubit GHZ state using CUDA-Q SDK
// Kernel: (|0000> + |1111>) / sqrt(2)
// Compile: nvq++ cudaq_ghz.cpp -o cudaq_ghz
// Emits OpenQASM 3 to stdout via cudaq::translate

#include <cudaq.h>
#include <iostream>

struct GHZKernel {
    void operator()() __qpu__ {
        cudaq::qvector<4> q;
        h(q[0]);
        cx(q[0], q[1]);
        cx(q[1], q[2]);
        cx(q[2], q[3]);
        mz(q);
    }
};

int main() {
    auto qasm3 = cudaq::translate(GHZKernel{},
                                  cudaq::TranslationUnit::OpenQASM3);
    std::cout << qasm3;
    return 0;
}
