FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS wheels
WORKDIR /build
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS dependencies
ENV PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONPATH="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /opt/task
COPY requirements.txt .
COPY --from=wheels /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links /wheels -r requirements.txt && rm -rf /wheels
FROM dependencies AS work
COPY engine.py policy.py contract.json reference-policy.json quality-baseline-policy.json ./
USER 10001:10001
CMD ["python", "--version"]
FROM work AS judge
COPY judge.py ./
CMD ["python", "/opt/task/judge.py", "--help"]
