// cudaq_bell.cpp — Bell state using CUDA-Q SDK
// Kernel: (|00> + |11>) / sqrt(2)
// Compile: nvq++ cudaq_bell.cpp -o cudaq_bell
// Emits OpenQASM 3 to stdout via cudaq::translate

#include <cudaq.h>
#include <iostream>

struct BellKernel {
    void operator()() __qpu__ {
        cudaq::qubit q, r;
        h(q);
        cx(q, r);
        mz(q, r);
    }
};

int main() {
    auto qasm3 = cudaq::translate(BellKernel{},
                                  cudaq::TranslationUnit::OpenQASM3);
    std::cout << qasm3;
    return 0;
}
