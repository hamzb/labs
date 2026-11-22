FROM ghcr.io/anomalyco/opencode:2.3.0@sha256:998e3e184c650e603d8bacb5cbeaeb090837078262c25521a7136b0375d2b652

RUN apk add --no-cache bash ca-certificates curl gcompat git jq python3 py3-pip py3-scikit-learn \
    && addgroup -g 10001 investigator \
    && adduser -D -u 10001 -G investigator -s /bin/bash investigator \
    && mkdir -p /workspace \
    && chown investigator:investigator /workspace
COPY requirements.txt /opt/investigator/requirements.txt
RUN python3 -m venv --system-site-packages /opt/investigator/venv \
    && /opt/investigator/venv/bin/pip install --no-cache-dir --prefer-binary -r /opt/investigator/requirements.txt
ARG TARGETARCH
RUN case "$TARGETARCH" in \
        amd64) prometheus_sha=50030346594a4b8d89294f3a2cb9e253caa0bd75e69fefbd9add289cafd6c27c; kubernetes_sha=4f599f1acaee84bc11dbee90eb6538a03410651de27ec19a49b5a97e4a30cab6 ;; \
        arm64) prometheus_sha=e4027f7a47178a3d69ac0974b5cbef5312a855d43b60a4a2686a3db83ed8461e; kubernetes_sha=1fa5bf41b9f59b0fa6c8012e063c98a3900bf5eda142810a74871885ecfced8f ;; \
        *) echo 'Supported architectures: amd64, arm64' >&2; exit 1 ;; \
    esac \
    && curl -fsSL --retry 3 "https://github.com/prometheus/prometheus-mcp/releases/download/v0.18.0/prometheus-mcp-server_0.18.0_linux_${TARGETARCH}.tar.gz" -o /tmp/prometheus.tar.gz \
    && echo "$prometheus_sha  /tmp/prometheus.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/prometheus.tar.gz -C /usr/local/bin prometheus-mcp-server \
    && rm /tmp/prometheus.tar.gz \
    && curl -fsSL --retry 3 "https://github.com/containers/kubernetes-mcp-server/releases/download/v0.1.2/kubernetes-mcp-server-linux-${TARGETARCH}" -o /usr/local/bin/kubernetes-mcp-server \
    && echo "$kubernetes_sha  /usr/local/bin/kubernetes-mcp-server" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/kubernetes-mcp-server
ENV PATH="/opt/investigator/venv/bin:${PATH}"
COPY config/ /opt/investigator/config/
COPY instructions/ /opt/investigator/instructions/
COPY scripts/ /opt/investigator/scripts/
RUN python3 /opt/investigator/scripts/compile_profiles.py /opt/investigator/config \
    && python3 /opt/investigator/scripts/compile_instructions.py /opt/investigator/instructions
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PROMETHEUS_URL=http://localhost:9090 \
    OPENSEARCH_URL=https://localhost:9200 \
    OPENSEARCH_LOG_READER_USERNAME=lab_log_reader \
    OPENSEARCH_SSL_VERIFY=false \
    KUBECONFIG=/tmp/investigator.kubeconfig \
    CATALOG_URL=""
USER investigator
WORKDIR /workspace
EXPOSE 4096
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python3", "/opt/investigator/scripts/agent.py", "health"]
ENTRYPOINT ["python3", "/opt/investigator/scripts/agent.py"]
