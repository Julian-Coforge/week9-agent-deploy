# The multi-arch index digest: the same line builds arm64 locally and amd64 in CI.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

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
