FROM openrsi-cpu-work:local
ENV PYTHONHASHSEED=0
USER root
COPY corpus /opt/corpus
COPY runtime/engine.py runtime/policy.py runtime/contract.json runtime/reference-policy.json runtime/quality-baseline-policy.json /opt/task/
RUN mkdir -p /workspace && chown 10001:10001 /workspace
WORKDIR /workspace
USER 10001:10001
CMD ["/bin/sleep", "infinity"]
