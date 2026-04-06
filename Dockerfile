FROM --platform=linux/amd64 python:3.11-slim

# libgomp1: qiskit-aer OpenMP runtime
# g++: plain C++ handlers (cpp_bell.cpp, cpp_deutsch.cpp, etc.)
# cargo: Rust handlers
# curl + ca-certificates: download CUDA-Q SDK installer
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    g++ \
    cargo \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install full CUDA-Q SDK 0.14.0 (ships nvq++ for cudaq_*.cpp handlers).
# Using cu12 variant — works for CPU simulation (no physical GPU required).
RUN curl -fsSL https://github.com/NVIDIA/cuda-quantum/releases/download/0.14.0/install_cuda_quantum_cu12.x86_64 \
      -o /tmp/install_cuda_quantum \
    && chmod +x /tmp/install_cuda_quantum \
    && /tmp/install_cuda_quantum --accept \
    && rm /tmp/install_cuda_quantum

# Make nvq++ available on PATH for all subsequent RUN/CMD steps
ENV PATH="/opt/nvidia/cudaq/bin:${PATH}"
ENV LD_LIBRARY_PATH="/opt/nvidia/cudaq/lib:${LD_LIBRARY_PATH}"

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# jobs/ is the runtime artifact store; create it so run_demo.py preflight passes
RUN mkdir -p jobs

EXPOSE 8001 4200 8002

CMD ["python", "run_demo.py"]
