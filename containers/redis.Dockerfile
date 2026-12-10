FROM docker.io/library/redis:8.10.1-alpine@sha256:ef216d85ec44f4fdf7c0e6df2d1757a4734ed32fbb278cabd3181b5a27353b79
RUN apk add --no-cache --upgrade \
    busybox=1.37.0-r31 busybox-binsh=1.37.0-r31 ssl_client=1.37.0-r31 \
    libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 \
    musl=1.2.5-r24 musl-utils=1.2.5-r24 zlib=1.4-r0
USER 999:1000
