# 표준 Caddy에는 IP별 요청 한도가 없어 rate_limit 모듈(github.com/mholt/caddy-ratelimit)을 넣어 빌드한다
# 이미지는 다중 아키텍처 인덱스 digest, 모듈은 버전으로 고정한다(2026-11-24 확인: caddy-ratelimit 최신 v0.1.0)
FROM caddy:2.11.4-builder@sha256:369218c81ca6d6af249981221b3a5c764d886dd5b058f51d144066de13f2418d AS builder
RUN xcaddy build v2.11.4 --with github.com/mholt/caddy-ratelimit@v0.1.0

FROM caddy:2.11.4@sha256:0c994536bddb66445885237f1a5dcc1916bccea922661c76b4e9fc24061f9b52
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
