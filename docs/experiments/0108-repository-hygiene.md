# EXP-0108: 증거 원시 데이터 로컬 보관 전환의 추적 크기 변화

- 날짜: 2026-12-11
- Phase / 작업: P16 / 저장소 위생
- 코드 버전: `69d9757` (`git rev-parse --short HEAD`, 작업 트리에 미커밋 변경 포함)
- 관련 ADR: ADR-0082

## 질문

1. 추적 파일 중 어떤 범주가 용량을 차지하고, 로컬 보관으로 옮기면 추적 총량이 얼마나 줄어드는지.
2. 삭제 후 문서의 `docs/evidence/` 인용이 끊기지 않는지, 보관본이 원본과 같은지.

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | 미해당 (저장소 정리, 장애 주입 0건) |
| 주입 메커니즘과 파라미터 | 미해당 |
| 부하 | 미해당 |
| 반복 횟수 | 1회 (결정적 파일 집계) |
| 환경 | macOS arm64, 보관 위치 `~/.local/state/aiops/evidence-archive` |
| 삭제 대상 선정 | 약 100 KB 초과 또는 표본 단위 시계열·표본 폴더. 선정 목록: ADR-0082 감사 표 |

## 결과

### 추적 크기 (`git ls-files` 파일 합계, 작업 트리 존재 파일 기준)

| 구분 | 삭제 전 | 삭제 후 |
| --- | ---: | ---: |
| 추적 파일 수 | 2,106 | 2,026 (삭제 80개, 이후 추가 파일은 아직 미추적이라 제외) |
| 추적 총 바이트 | 65,892,167 | 9,558,636 |
| `docs/evidence/` 파일 수 | 544 | 464 |
| `docs/evidence/` 바이트 | 58,150,307 | 1,814,038 |

- 삭제 전 수치: `git ls-tree -r -l HEAD`(커밋 `69d9757` 트리) 직접 합산. 삭제 후 수치: 작업 트리에 존재하는 `git ls-files` 파일 합산(참조 표기 수정 문서 포함, 신규 미추적 파일 제외)
- 삭제 파일 80개 합계 56,336,280 B (`docs/evidence/ARCHIVE-MANIFEST.md` 크기 열 합)

### 보관·참조 검증

| 항목 | 결과 |
| --- | --- |
| 보관본 sha256 대조 | 80건 중 불일치 0 (`shasum -a 256 -c SHA256SUMS`) |
| 인용 경로 점검 | 고유 경로 211건: manifest 등재 86건, 나머지는 존재 파일 또는 글롭·생략 접두. 끊김 0 |
| 점검 스크립트 음성 대조 | 존재하지 않는 경로를 넣은 임시 문서에서 `DANGLING` 1건 검출 후 임시 문서 제거 |

## 해석

- 추적 총량의 약 85.5%(56,336,280 / 65,892,167, 계산값)가 `docs/evidence/`의 80개 파일에 집중
- 단일 파일 `docker-events-coldstart.jsonl` 45,190,943 B가 가장 큼
- 결과 표·수치 삭제 0건. 원시 인용 문장만 "로컬 보관"으로 변경

## 한계와 위협 요인

- Git 히스토리의 파일 잔존: `.git` pack 크기(16.41 MiB, `git count-objects -vH`) 미감소. 클론 크기 감소는 미측정·미실행
- 보관본의 단일 머신 한정. 다른 환경은 재현 명령으로 재생성
- Docker 이벤트 로그는 재수집 불가
- `.gitignore` 신규 규칙은 `git status`로 신규 파일 무시 동작만 확인, 훅·CI 미연동

## 원시 데이터

- `docs/evidence/ARCHIVE-MANIFEST.md` (경로·크기·sha256 80건)
- `docs/evidence/2026-12-11/repo-hygiene/check-refs.txt`, `check-refs.sh`
- 보관본: `~/.local/state/aiops/evidence-archive/` (`SHA256SUMS`), 로컬 보관

## 재현 명령

```bash
# 삭제 전(HEAD 트리)과 삭제 후(작업 트리) 추적 크기
git ls-tree -r -l HEAD | awk '{n++;s+=$4}END{print n,s}'
git ls-files | while read f; do [ -e "$f" ] && stat -f %z "$f"; done | awk '{n++;s+=$1}END{print n,s}'
# 참조 점검과 보관본 검증
bash docs/evidence/2026-12-11/repo-hygiene/check-refs.sh
cd ~/.local/state/aiops/evidence-archive && shasum -a 256 -c SHA256SUMS
# 보관본 복원 (경로 그대로 복사)
rsync -a ~/.local/state/aiops/evidence-archive/docs/ docs/
```
