FROM postgres@sha256:6b82e2d3451fb17269ec8993e3aaad8e02f8d729c8c207a0a3cb83a3e938b6b8
# Upstream only uses gosu to drop privileges in its entrypoint. Alpine's
# official, minimal C replacement supports the same user/exec invocation.
RUN set -eux; apk upgrade --no-cache; apk add --no-cache 'su-exec>=0.3-r0'; \
    grep -Fq 'exec gosu postgres "$BASH_SOURCE" "$@"' /usr/local/bin/docker-entrypoint.sh; \
    sed -i 's/exec gosu postgres/exec su-exec postgres/' /usr/local/bin/docker-entrypoint.sh; rm /usr/local/bin/gosu; \
    test "$(su-exec postgres id -u)" = "$(id -u postgres)"
