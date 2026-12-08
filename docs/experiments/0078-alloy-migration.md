# EXP-0078: Promtail → Grafana Alloy 이관

- 날짜: 2026-12-08
- Phase / 작업: 로그 수집기 교체
- 대상: `infra/alloy`, Loki, tool-runtime
- 관련: ADR-0047(Loki), ADR-0049(Alloy)

## 원시 데이터

- `infra/alloy/config.alloy`
- `experiments/tools/alloy_smoke.py`
- `experiments/tests/test_alloy_smoke.py`
- `docker stats --no-stream aiops-alloy-1 aiops-promtail-1`
- Loki `/loki/api/v1/query_range`

## 질문

- Alloy가 Docker Compose 로그를 Loki로 전달하는가
- 기존 `service`·`container`·`stream` 라벨이 유지되는가
- 수집 지연과 자원 사용량은 Promtail과 얼마나 다른가
- 재기동 후 수집이 재개되는가
- Promtail 제거 후 이중 수집이 없는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d loki alloy
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
make alloy-smoke
docker stats --no-stream aiops-alloy-1
curl -sG http://127.0.0.1:3100/loki/api/v1/query_range \
  --data-urlencode 'query={job="integrations/docker",service="tool-runtime"}' \
  --data-urlencode 'limit=2'
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Alloy health | 200 |
| 설정 검증 | `alloy fmt` 종료 0 |
| Docker target | Compose 컨테이너 수집 |
| 라벨 | `service`·`container`·`stream` |
| Alloy 경유 로그 | 1건 이상 |
| 수집 지연 5회 | 0.45, 0.535, 0.659, 1.061, 1.064초 |
| 수집 지연 p50 | 0.659초 |
| 재기동 첫 수집 | 6.011초 |
| 재기동 이후 | 0.855, 1.051초 |
| Alloy 메모리 | 125.6MiB |
| Promtail 메모리 | 39.78MiB |
| Alloy CPU | 0.33~1.70% |
| Promtail CPU | 0.46~1.57% |
| Promtail 제거 후 이중 수집 | 0건 |
| `make check` | 통과 |

## 해석

- Alloy는 Promtail과 동등한 라벨·Loki 전달을 제공
- 수집 지연은 1초 내외, 재기동 직후 1회 6초
- 메모리는 약 3.2배, CPU는 유사 범위
- Promtail 유지보수 종료 리스크를 제거하고 설정을 1개 파일로 통합
- Docker socket·Compose 라벨 방식은 유지

## 한계

- 5개 서비스 동시 부하 p95 미측정
- 재기동 위치 보존 정확도·중복률 미측정
- Alloy 메모리 상한·자원 제한 0건
- OTLP 로그 파이프라인 0건
- Alloy cluster·고가용성 0건
- 라벨 카디널리티·디스크 사용량 미측정

## 결론

Promtail을 Alloy로 이관했다. 기능·라벨은 동등하고 메모리 비용은 증가했다. 유지보수 종료 리스크 제거가 이관 근거다.

### 수집 지연 상세

| 회차 | 지연 |
| --- | --- |
| 1 | 0.45초 |
| 2 | 0.535초 |
| 3 | 0.659초 |
| 4 | 1.061초 |
| 5 | 1.064초 |

중앙값 0.659초, 최대 1.064초. 재기동 직후 첫 수집은 6.011초로 콜드 스타트 비용이 발생했다.

### 자원 상세

| 수집기 | 메모리 | CPU |
| --- | --- | --- |
| Promtail 3.4.2 | 39.78MiB | 0.46~1.57% |
| Alloy 1.8.3 | 125.6MiB | 0.33~1.70% |

메모리 약 3.2배, CPU 유사. Alloy는 단일 설정·통합 파이프라인을 제공한다.

### 제거 확인

| 항목 | 결과 |
| --- | --- |
| Compose promtail | 0건 |
| promtail.yaml | 삭제 |
| promtail-positions | 삭제 |
| inventory promtail | 삭제 |
| Alloy 단독 | 확인 |
| 이중 수집 | 0건 |
| alloy scrape | 1 |

### 검증 명령

```bash
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
make alloy-smoke
```

### 남은 개선

- 자원 상한
- 위치 보존 정확도
- 동시 부하 p95
- OTLP 로그
- cluster·HA

### 참고

- ADR-0049
- `infra/alloy/README.md`
- `infra/loki/README.md`

### 비교표

| 항목 | Promtail | Alloy |
| --- | --- | --- |
| 유지보수 | 종료 | 활성 |
| 설정 | scrape_config | River |
| Docker discovery | 지원 | 지원 |
| Loki write | 지원 | 지원 |
| 메모리 | 39.78MiB | 125.6MiB |

### 재현성

| 항목 | 값 |
| --- | --- |
| Compose project | `aiops` |
| Alloy 이미지 | `grafana/alloy:v1.8.3` |
| Loki | `grafana/loki:3.4.2` |
| 호스트 | macOS arm64, Docker Desktop |
| 측정 명령 | `docker stats --no-stream` |
| 로그 지연 | `alloy_smoke.py` |

### 결과

- 수집·라벨 동등
- 지연 1초 내외
- 메모리 3.2배
- Promtail 제거

### 참고 링크

- ADR-0049
- `infra/alloy/config.alloy`
- `infra/prometheus/prometheus.yml`

### 검증 표

| 항목 | 결과 |
| --- | --- |
| alloy fmt | 0 |
| ready | 200 |
| target | 1건 이상 |
| 로그 | 1건 |
| 지연 | 0.45~1.064초 |
| scrape | 1 |

### 결론 요약

- Alloy가 Promtail 기능을 대체
- 라벨·Loki 조회 동등
- 메모리 비용 증가
- 유지보수 종료 리스크 제거

### 승인

ADR-0049 accepted.

### 상태

accepted.

## 참고 문서

- ADR-0049

- EXP-0078
