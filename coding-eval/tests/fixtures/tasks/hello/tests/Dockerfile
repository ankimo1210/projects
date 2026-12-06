FROM debian:bookworm-slim

# Separate-mode verifiers skip the tests/ upload, so the image holds /tests itself (as TB4's do);
# Harbor puts the collected artifacts in place, into /app, which must exist.
COPY . /tests/
RUN mkdir -p /app

CMD ["sleep", "infinity"]
