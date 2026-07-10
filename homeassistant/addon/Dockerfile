ARG BUILD_FROM
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# fleetq install source. If a vendored copy exists (populated by build-prep.sh,
# for local/dev builds), install that; otherwise install from git. This lets the
# add-on build today (vendored) and in production (git/PyPI) without edits.
ARG FLEETQ_REPO=https://github.com/opensensor/fleetq
ARG FLEETQ_REF=main

# Build deps for uvicorn[standard]'s optional C extensions on Alpine. Kept in a
# virtual package so we can drop them after the wheel build.
RUN apk add --no-cache --virtual .build-deps gcc musl-dev libffi-dev git

# `.` includes fleetq_src/ (a .gitkeep-only stub unless build-prep.sh ran).
COPY . /opt/addon/
RUN if [ -f /opt/addon/fleetq_src/pyproject.toml ]; then \
        echo "Installing vendored fleetq from /opt/addon/fleetq_src" && \
        pip3 install /opt/addon/fleetq_src; \
    else \
        echo "Installing fleetq from ${FLEETQ_REPO}@${FLEETQ_REF} (subdir: fleetq)" && \
        pip3 install "git+${FLEETQ_REPO}@${FLEETQ_REF}#subdirectory=fleetq"; \
    fi \
    && apk del .build-deps

COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
