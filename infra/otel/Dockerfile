# The upstream OpenTelemetry Collector Contrib image is distroless: it contains
# the collector binary and nothing else, so a Docker healthcheck has no shell or
# HTTP client to run. Vendor a static busybox alongside the collector purely so
# the container can probe its own health_check extension on :13133.
FROM busybox:1.36-musl AS busybox

FROM otel/opentelemetry-collector-contrib:0.160.0
COPY --from=busybox /bin/busybox /busybox

HEALTHCHECK --interval=10s --timeout=5s --retries=10 --start-period=10s \
    CMD ["/busybox", "wget", "--quiet", "--spider", "http://127.0.0.1:13133/"]
