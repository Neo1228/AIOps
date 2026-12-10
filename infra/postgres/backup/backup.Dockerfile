# 기반 이미지의 Alpine 릴리스를 고정한다: 부동 태그(17-alpine)가 상위로 옮겨가면 age 버전 고정이 깨진다 (2026-12-10: Alpine 3.25, age 1.4.0)
FROM postgres:17-alpine3.25
RUN apk add --no-cache age=1.4.0-r0 && command -v flock >/dev/null
ENTRYPOINT ["/bin/sh", "-c"]
