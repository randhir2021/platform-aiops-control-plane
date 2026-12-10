# Rebuild only the admission binaries with the two scanner-reported dependency fixes.
FROM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS build
WORKDIR /source
ADD --checksum=sha256:03285a7ed3f24ee99d62b5e00829441627219f9f81702e4c8adef741c1d83707 https://github.com/kyverno/kyverno/archive/refs/tags/v1.20.0.tar.gz /source.tar.gz
RUN tar -xzf /source.tar.gz --strip-components=1 \
    && go mod edit -require=github.com/go-jose/go-jose/v4@v4.1.6 \
    && go mod edit -require=golang.org/x/net@v0.62.0 \
    && go mod tidy \
    && CGO_ENABLED=0 go build -p 2 -trimpath -ldflags='-s -w' -o /kyverno ./cmd/kyverno \
    && CGO_ENABLED=0 go build -p 2 -trimpath -ldflags='-s -w' -o /kyverno-init ./cmd/kyverno-init

FROM reg.kyverno.io/kyverno/kyverno:v1.20.0@sha256:9de49c5416ea536f00a205527197ac048abdf32c5a75d633cd9afff8928f359d AS admission
COPY --from=build /kyverno /ko-app/kyverno
USER 65534:65534

FROM reg.kyverno.io/kyverno/kyvernopre:v1.20.0@sha256:339067e083430e0c97007541bef9cfdbac89bee13f7228772c77ae8aead14b8b AS init
COPY --from=build /kyverno-init /ko-app/kyverno-init
USER 65534:65534
