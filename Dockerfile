FROM --platform=linux/amd64 python:3.11-slim

# libgomp1 is required by qiskit-aer (OpenMP runtime)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# jobs/ is the runtime artifact store; create it so run_demo.py preflight passes
RUN mkdir -p jobs

EXPOSE 8001 4200 8002

CMD ["python", "run_demo.py"]
