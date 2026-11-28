# Scale-to-Zero Cloudflare Container Fallback running the identical packed BAML binary.
# Sleeps at $0 whenever personal compute mesh nodes (Mac / dogian / redmi) are heartbeating.

FROM --platform=linux/amd64 debian:bookworm-slim AS builder
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates tar gzip && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://pkg.boundaryml.com/install.sh | sh
ENV PATH="/root/.baml/bin:${PATH}"
WORKDIR /work/backend
COPY baml.toml ./baml.toml
COPY baml_src ./baml_src
RUN baml check && \
    baml pack -f serve -f worker -f run_match -f init_db -f recompute_ratings -f ci_verify -o /usr/local/bin/padrino

FROM --platform=linux/amd64 debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=builder /usr/local/bin/padrino /usr/local/bin/padrino
EXPOSE 8080
CMD ["/usr/local/bin/padrino", "serve", "--bind", "0.0.0.0:8080"]
