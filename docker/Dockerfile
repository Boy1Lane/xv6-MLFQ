# ==============================================================================
# xv6-edr-mlfq Docker Environment
# ==============================================================================
FROM ubuntu:26.04

LABEL org.opencontainers.image.title="xv6-edr-mlfq" \
      org.opencontainers.image.description="RISC-V toolchain, QEMU, and lint/test environment for xv6-edr-mlfq" \
      org.opencontainers.image.source="https://github.com/Boy1Lane/xv6-edr-mlfq" \
      org.opencontainers.image.licenses="MIT"

ENV DEBIAN_FRONTEND=noninteractive

# Install RISC-V Toolchain, QEMU >= 8.2, Build Essentials, Python3 & Linters.
# Rolling Ubuntu 24.04 security updates are intentionally unpinned.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc-riscv64-unknown-elf \
    binutils-riscv64-unknown-elf \
    qemu-system-misc \
    gdb-multiarch \
    clang-format \
    cppcheck \
    shellcheck \
    perl \
    python3 \
    python3-matplotlib \
    git \
    make \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /workspace \
    && chown -R ubuntu:ubuntu /workspace \
    && git config --system --add safe.directory /workspace

WORKDIR /workspace

USER ubuntu

CMD ["make", "qemu"]
