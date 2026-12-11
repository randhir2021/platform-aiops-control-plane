FROM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS build
WORKDIR /source
ADD --checksum=sha256:2709a3bd43f9d15e0cecfc33ab473d011e2a69ab29265b91398cc1b8561403c0 https://github.com/prometheus/prometheus/archive/refs/tags/v3.16.0.tar.gz /source.tar.gz
# Fix CVE-2026-78661 in both executables; retain the pinned release's UI/config.
RUN tar -xzf /source.tar.gz --strip-components=1 \
    && go mod edit -require=golang.org/x/net@v0.62.0 \
    && go mod tidy \
    && CGO_ENABLED=0 go build -p 2 -trimpath -ldflags='-s -w' -o /prometheus ./cmd/prometheus \
    && CGO_ENABLED=0 go build -p 2 -trimpath -ldflags='-s -w' -o /promtool ./cmd/promtool

FROM prom/prometheus:v3.16.0@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06
COPY --from=build /prometheus /bin/prometheus
COPY --from=build /promtool /bin/promtool
USER 65534:65534
