# signal-cli (native build) as HTTP daemon for Hermes' Signal adapter. Release signature verified against AsamK's GitHub key.
FROM debian:trixie-slim
ARG VER=0.14.11
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg && \
    cd /tmp && curl -fsSLO https://github.com/AsamK/signal-cli/releases/download/v${VER}/signal-cli-${VER}-Linux-native.tar.gz && \
    curl -fsSLO https://github.com/AsamK/signal-cli/releases/download/v${VER}/signal-cli-${VER}-Linux-native.tar.gz.asc && \
    curl -fsSL https://github.com/AsamK.gpg | gpg --batch --import && \
    gpg --batch --verify signal-cli-${VER}-Linux-native.tar.gz.asc signal-cli-${VER}-Linux-native.tar.gz && \
    tar xzf signal-cli-${VER}-Linux-native.tar.gz -C /usr/local/bin && rm -rf /tmp/* /root/.gnupg && \
    apt-get purge -y gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* && \
    useradd -u 1000 -m signal
USER signal
ENTRYPOINT ["signal-cli", "--config", "/data"]
