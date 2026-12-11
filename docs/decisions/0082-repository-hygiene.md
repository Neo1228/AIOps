---
id: ADR-0082
title: 저장소 증거 위생 — 원시 대용량 산출물의 로컬 보관 전환
status: accepted
tech: []
date: 2026-12-11
phase: Phase 16
supersedes:
---

## 문제

- `docs/evidence/`에 시계열 원시 JSON, Docker 이벤트 로그, 표본 PNG 폴더가 추적되어 GitHub 저장소의 변경 목록과 diff를 오염시킴
- 추적 파일 2,106개 65,892,167 B 중 단일 파일 `docker-events-coldstart.jsonl` 45,190,943 B와 그 gzip 3,506,472 B가 전체의 약 74%
- 같은 내용의 중복 파일 존재: 표본 폴더의 동일 `trace.png`·`metrics.png`, 전·후 동일 `stdout.txt`
- 문서가 원시 경로를 인용하므로 삭제만 하면 링크가 끊김

## 기존 방식

- 실험마다 `docs/evidence/<날짜>/<실험>/`에 수집 스크립트, 요약, 원시 JSON을 모두 추적
- 증거 캡처 기본 출력이 `docs/evidence/<UTC 시각>-<trace 앞 8자>-...` 표본 폴더라 실행마다 PNG 3종 추가

### 감사 결과 (`git ls-files` 기준, 삭제 전)

| 범주 | 파일 수 | 크기(B) | 판정 |
| --- | ---: | ---: | --- |
| Docker events·stats 시계열 (`resource-reallocation`) | 3 | 49,328,103 | 보관 후 삭제 |
| Prometheus range JSON (`raw-*.json` 10KB 초과, `post-recovery/`) | 22 | 3,149,733 | 보관 후 삭제 |
| 재생 결과 JSON (`replay-*.json`, 개당 약 96~119KB) | 15 | 1,603,471 | 보관 후 삭제 (비교표·표준 출력은 유지) |
| 캡처 표본 폴더 (루트·`evidence-capture-samples/`) | 32 | 1,340,898 | 대표 폴더 1개만 유지 |
| 채팅 UI 스크린샷 (`2026-12-08/chat-*.png`) | 8 | 914,075 | `chat-mono.png`만 유지 |
| 잠금 파일(`uv.lock` 2, `package-lock.json` 1, 합계) | 3 | 504,293 | 유지: 재현 빌드 입력 |
| `docs/architecture/aiops-overview.png` | 1 | 355,480 | 유지: 중복 없음, drawio 원본과 함께 인용 |
| `experiments/runs` | 0 | 0 | 이미 `.gitignore` |

- 합계 80개. 항목별 정확한 목록과 크기·sha256: `docs/evidence/ARCHIVE-MANIFEST.md`
- 재현 가능성: 시계열 JSON은 같은 디렉터리의 `prom-window.py`·`collect.py`·`tempo_series.py`로 재수집(Prometheus 보존 기간 한정), 재생 JSON은 `reproduce.sh`·`lead_replay.py`로 재생성(입력 `experiments/runs`는 로컬), Docker 이벤트는 재수집 불가(관측 시점 한정)

## 측정 근거

- 삭제 전·후: EXP-0108. 원시 결과 `docs/evidence/2026-12-11/repo-hygiene/check-refs.txt`
- 재현 명령: EXP-0108 `## 재현 명령`

## 요구사항

- GitHub에 요약·표·스크립트·대표 이미지 1장만 추적
- 원시 파일은 로컬 아카이브에 먼저 복사하고 sha256 대조 후 삭제 (R10)
- 삭제된 경로를 인용한 모든 문서에 보관 위치 표기, 결과 표와 수치는 유지
- 같은 유형의 파일이 다시 추적되지 않도록 `.gitignore` 규칙 추가

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 증거 보관 L0: 모든 원시 데이터를 git 추적 |
| 하위 대안: 현행 유지(L0) | 기각: 단일 파일 45.19 MB가 추적 크기의 약 69%, 문서 diff와 클론 시간 오염. 비용은 클론당 저장 용량 |
| 하위 대안: 파일 압축(.gz) | 기각: 이미 `docker-events-coldstart.jsonl.gz`가 3.5 MB로 존재하나 시계열 JSON 증가를 막지 못함, 열람·diff 불가 |
| 대체: Git LFS | 보류: 도구 추가와 원격 저장소 쿼터 의존. 로컬 아카이브 + manifest로 요건 충족, 외부 공유가 필요해지면 재검토 |
| 선택 | 로컬 아카이브(`~/.local/state/aiops/evidence-archive`) + 추적 manifest(sha256) |
| 상향·재검토 조건 | 다른 사람·머신이 원시 데이터를 재검증해야 하는 요구 발생 시 Git LFS 또는 객체 저장소 검토. 아카이브 손실 사례 발생 시 백업 대상 편입 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 현행 유지 | 추가 작업 0건 | 추적 크기·diff 오염 | 65,892,167 B |
| 로컬 아카이브 + manifest | 도구 추가 0, sha256 검증 가능 | 로컬 한정, 다른 클론은 재현 명령으로 재생성 | 추적 9.56 MB (EXP-0108) |
| Git LFS | 원격 공유 | 도구·쿼터 의존 | 미측정 |
| 히스토리 재작성(filter-repo) | 클론 크기 실감소 | 파괴적(R10), 커밋 해시 변경 | 미실행 |

## 선정 이유

- 도구 추가 없이 추적 크기를 줄이고 각 파일의 무결성을 sha256으로 남김
- 재현 명령이 있는 증거는 삭제 후에도 재생성 경로가 유지

### 보관 정책

| 구분 | 기준 |
| --- | --- |
| git 추적 | 요약(`summary.*`), 비교표, 약 50 KB 이하 tsv, 수집·재현 스크립트, 실험당 대표 이미지 1장 |
| 로컬 보관 | 약 100 KB 초과 파일, 표본 단위 시계열, Docker 이벤트, Prometheus range JSON, 캡처 표본 폴더 |
| 절차 | 로컬 복사 → `SHA256SUMS` 대조 → 저장소 파일 삭제 → manifest 갱신 → 인용 문서에 "로컬 보관" 표기 |
| 재추가 방지 | `.gitignore`의 `docs/evidence/**` 규칙(`raw-*`, `replay-*.json`, `docker-events-*`, `docker-stats-*`, `post-recovery/`, 캡처 표본 폴더). 이미 추적 중인 작은 파일은 영향 없음, 새 작은 원시 파일은 `git add -f` |

## 도입 결과

- 추적 파일 2,106 → 2,026개 (80개 삭제, manifest·점검 스크립트 등 신규 제외), 추적 총량 65,892,167 → 9,558,636 B (측정: EXP-0108)
- `docs/evidence/` 추적 총량은 EXP-0108 표 참조
- 삭제 파일 80개 전부 로컬 아카이브에 복사, sha256 80건 일치

## 트레이드오프

- 원시 데이터는 이 머신에만 존재. 다른 클론에서는 재현 명령으로 재생성하거나 원시 검증을 포기
- `.gitignore` 패턴이 추적 중인 작은 파일과 겹쳐 신규 파일의 무시 위험. 가이드에 `git add -f` 명시
- 문서 인용이 "로컬 보관" 문구로 바뀌어 클릭 가능한 원시 링크가 사라짐

## 남은 한계

- 과거 커밋의 원시 파일 잔존: `.git`(현재 pack 16.41 MiB) 미감소. 감소에는 히스토리 재작성 필요, 파괴적이라 미실행
- 아카이브 디렉터리는 백업 대상이 아님. 손실 시 재수집 불가 항목은 Docker 이벤트 로그
- 2026-12-08 `chat-ui-shadcn.png`·`trace.png`는 이번 이전 정리에서 이미 부재. 본 정리에서 문서 표기만 수정

### 재검토 조건

- 원시 데이터 재검증 요구 발생 시 Git LFS·객체 저장소 단계 평가
- 추적 `docs/evidence/` 합계가 5 MB를 넘을 때 재감사

## 재현 조건

- 검사: `bash docs/evidence/2026-12-11/repo-hygiene/check-refs.sh`
- 보관본 검증: `cd ~/.local/state/aiops/evidence-archive && shasum -a 256 -c SHA256SUMS`
- 대상 목록·sha256: `docs/evidence/ARCHIVE-MANIFEST.md`
