ARG INVESTIGATOR_IMAGE=incident-investigator:local
FROM ${INVESTIGATOR_IMAGE}
USER root
RUN apk add --no-cache openssl \
    && mkdir -p /opt/smoke \
    && openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj /CN=provider \
        -addext subjectAltName=DNS:provider -keyout /opt/smoke/provider.key -out /opt/smoke/provider.crt \
    && chmod 644 /opt/smoke/provider.key
COPY tests/docker/provider.py /opt/smoke/provider.py
COPY tests/docker/verify.py /opt/smoke/verify.py
COPY tests/docker/verify_tools.py /opt/smoke/verify_tools.py
COPY tests/docker/configure_provider.py /opt/smoke/configure_provider.py
RUN python3 /opt/smoke/configure_provider.py
ENV KUBECONFIG=/opt/smoke/kubeconfig
USER investigator
