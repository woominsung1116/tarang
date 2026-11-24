# 코스 서버 이미지. 빌드 문맥은 course-engine/ (compose.yaml의 build.context: ..)
# 의존성은 uv.lock 그대로(--frozen), 개발 의존성(pytest) 없이 설치한다. 데이터 레이어는 이미지에 넣지 않고 볼륨으로 붙인다.
# 베이스 이미지는 다중 아키텍처 인덱스 digest로 고정한다(amd64·arm64 포함, 2026-11-24 docker buildx imagetools inspect)
FROM ghcr.io/astral-sh/uv:0.10.11@sha256:3472e43b4e738cf911c99d41bb34331280efad54c73b1def654a6227bb59b2b4 AS uv

FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY tarang_course ./tarang_course
COPY scripts ./scripts
COPY generate_course.py ./
RUN uv sync --frozen --no-dev \
    && useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin tarang \
    && mkdir -p /app/data && chown tarang /app/data
USER tarang
# 컨테이너 안에서는 0.0.0.0에 묶는다. 이 포트는 compose 내부 네트워크에만 있고 호스트에 공개하지 않는다(Caddy만 닿는다)
ENV TARAANG_HOST=0.0.0.0 TARAANG_PORT=8000 PATH=/app/.venv/bin:$PATH
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]
CMD ["python", "-m", "tarang_course.server"]
