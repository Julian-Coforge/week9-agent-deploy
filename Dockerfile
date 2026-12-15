# The multi-arch index digest: the same line builds arm64 locally and amd64 in CI.
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

# The root filesystem is read-only at run time, so Python must not try to write .pyc files.
ENV PYTHONDONTWRITEBYTECODE=1

RUN useradd --system --no-create-home uw

WORKDIR /app

# Named paths only, never the whole context, so a stray .env cannot reach the image.
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-cache-dir --root-user-action=ignore .

COPY data/applications/ data/applications/
COPY docs/test_input.json docs/test_input.json

USER uw

ENTRYPOINT ["uw"]
