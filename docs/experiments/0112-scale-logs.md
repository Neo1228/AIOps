# EXP-0112: Loghub-2.0 실제 로그 코퍼스의 지문 정확도와 PostgreSQL 검색 한계

- 날짜: 2026-12-12 (호스트 시각 2026-12-11)
- Phase / 작업: Phase 17 / P17-06 검색 재평가 보강 (규모 한계 실측)
- 코드 버전: 커밋 전 작업 트리 (`experiments/tools/scale_logs_*.py` 추가)
- 관련 ADR: ADR-0085(proposed), ADR-0083, ADR-0019, ADR-0016, EXP-0109

## 질문

- 운영 지문 A1·A2(`correlation/domain/fingerprint.py`)가 공개 실로그 정답 템플릿과 얼마나 일치하는가, 서로 다른 템플릿을 합치는 오병합은 얼마인가
- 같은 코퍼스를 100만 건 규모로 적재했을 때 PostgreSQL FTS(GIN)·pg_trgm·pgvector(IVFFlat·HNSW)가 어느 규모에서 지연·메모리 목표를 잃는가
- 한계 규모에서 Qdrant·OpenSearch가 같은 질의에 얼마나 다른가, 비용·안정성·복잡도를 합친 선택은 무엇인가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | macOS arm64, Colima VM(10 CPU, 12.64 GiB). **측정 중 호스트 load average 40~139**(운영 스택·타 에이전트 작업 동시 실행). 모든 지연은 혼잡 호스트 값이라 절대값 비교 금지, 같은 실행 안 상대 비교만 유효 |
| 일회용 컨테이너 | `nrv-scalelogs-pg`(`pgvector/pgvector:pg17` = PostgreSQL 17.12·pgvector 1.0.0, 메모리·swap 1 GiB, 4 CPU, `shared_buffers` 192 MB, `maintenance_work_mem` 512 MB), `nrv-scalelogs-qdrant`(`qdrant/qdrant:v1.14.1`, 1 GiB, 4 CPU), 측정 뒤 제거. 운영 Compose·`aiops-intelligence-db` 미접촉 |
| 코퍼스 | Loghub-2.0(Zenodo 10.5281/zenodo.8275861, CC-BY-4.0) HDFS 11,167,740줄·BGL 4,631,261줄·Spark 16,075,117줄·Thunderbird 16,601,745줄·OpenStack 207,632줄, 합계 48,683,495줄, 정답 템플릿 1,891종(전문가 보정) |
| 검색 표본 | 위 코퍼스에서 중첩 표본 1M⊂5M⊂10M(`experiments/tools/scale_logs_corpus.py`, 시드 112). 질의 1,000개(템플릿 균등 추출, 질의 줄은 코퍼스 제외). 정답 = 같은 데이터셋·같은 정답 템플릿 |
| 임베딩 | 로컬 해시 TF-IDF 128차원(`scale_logs_common.py`, A2 정규화 → 단·이중어 → crc32 부호 해시 → IDF 가중 → L2). **외부 API·LLM 호출 0건**. 의미 임베딩이 아니라 어휘 임베딩이라 recall 값은 실제 임베딩 모델 값과 다름 |
| 질의 지표 | hit@10(top 10에 정답 템플릿 줄 1건 이상, EXP-0109의 `any()` 정의), precision@10(top 10 중 정답 템플릿 비율) |
| 실행 상한 | 요청 시간 상자(60분)로 질의 셀당 최대 30초, 질의 수 300·동시 300, 정확 검색 표본 100. 이후 `한계` 참조 |

### 데이터 manifest (저장소 밖 `~/.local/state/aiops/datasets/loghub2/`)

| 파일 | 출처 URL | 라이선스 | 크기(바이트) | sha256 | 내려받은 날 |
| --- | --- | --- | ---: | --- | --- |
| `BGL_full.log_structured.csv.gz` | `https://zenodo.org/api/records/8275861/files/BGL.zip/content`(zip md5 `521ee643…` 일치) | CC-BY-4.0 | 24,702,507 | `b8ba71bb6f31c805faa85bfec421353921bcb0e528f68a1cdef3894bb75aa3b3` | 2026-12-11 |
| `HDFS_full.log_structured.csv.gz` | 같은 레코드 `HDFS.zip`(md5 `f23880dd…` 일치) | CC-BY-4.0 | 166,731,815 | `3ffd569e79eea2b1a59342727be9ca1c3ed7fa92b5d3023f25e406f4d416afbb` | 2026-12-11 |
| `OpenStack_full.log_structured.csv.gz` | 같은 레코드 `OpenStack.zip`(md5 `707faeed…` 일치) | CC-BY-4.0 | 1,989,292 | `4edd148ed267e3ca0be95efc6bb1367913ba3ce058c159324844ac7e8cf72d0e` | 2026-12-11 |
| `Spark_full.log_structured.csv.gz` | 같은 레코드 `Spark.zip`(md5 `ca0ef9c6…` 일치) | CC-BY-4.0 | 136,149,772 | `d03d054ff5be8cf72ac5050cdaf785b65991349d20197417083a936e180204d7` | 2026-12-11 |
| `Thunderbird_full.log_structured.csv.gz` | 같은 레코드 `Thunderbird.zip`(md5 `a8d36597…` 일치) | CC-BY-4.0 | 125,639,603 | `35fb9eb3ced5398b13fb64ccf4a62237944d6f537195b4e5b6dc4b097bd5ecce` | 2026-12-11 |
| 정답 `*_templates.csv` 5개 | 같은 zip | CC-BY-4.0 | 합계 약 0.1 MB | `SHA256SUMS`(보관 위치) | 2026-12-11 |
| `derived/corpus.tsv`(생성물) | `scale_logs_corpus.py` | 파생 | 903,868,553 | `6cbbc50bd70c2b3329761afee22e95297e52087e1e4509a9126417a9b1ff18a1` | 2026-12-11 |
| `derived/queries.jsonl`(생성물) | 같은 도구 | 파생 | 158,458 | `feee24a33a255ca1f40cfb46de36460f822abb54f8c04073f293a977eba8769c` | 2026-12-11 |

- 원본 구조화 CSV는 원문 `*_full.log`와 함께 압축 해제 후 `.gz`만 보관(내용 `cmp` 동일 확인). 보관 총량 약 0.46 GB(원본) + 약 0.9 GB(파생), 한도 12 GB 이내
- 처음 계획한 Thunderbird 원본 전체(Loghub-1 `Thunderbird.tar.gz` 2.0 GB, 211M줄)는 용량 대비 이득이 작아 Loghub-2.0 표본본(16.6M줄)으로 대체
- 상위 후보 확인: RCAEval·OpenRCA·Alibaba trace는 이 EXP의 로그 템플릿 정답이 없어 미사용(RCA 쪽은 별도 에이전트 범위)

## 결과

### 1. 지문 A1·A2의 정답 템플릿 대비 정확도 (5개 코퍼스 전량, 48,683,495줄)

운영 `fingerprint()`·`normalize_message()`를 그대로 사용. 빠른 경로(해시)와 운영 `fingerprint()` 문자열의 해시가 표본 2,436줄에서 **불일치 0건**(`consistency_mismatches`). 오류 코드는 Loghub에 없어 빈 값. 원시: `docs/evidence/2026-12-12/scale-logs/fingerprint/<데이터셋>.json`.

정의: **그룹핑 정확도 GA** = 지문 그룹이 정답 템플릿 하나와 줄 집합까지 일치하는 줄의 비율(Loghub 표준). **오병합률** = 정답 템플릿 2종 이상을 섞은 지문 그룹 수 / 지문 그룹 수. **과분할** = 정답 템플릿 하나가 쪼개진 지문 수의 평균.

| 데이터셋 | 줄 수 | 정답 템플릿 | 방식 | 지문 그룹 수 | GA | 오병합률(그룹) | 오병합 줄 비율 | 템플릿당 지문 수(평균) | 지문 1개인 템플릿 |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HDFS | 11,167,740 | 46 | A1 | 10,327,129 | 0.000 | 0 | 0 | 224,502.8 | 0.022 |
| HDFS | | | A2 | 916 | 0.000 | 0 | 0 | 19.9 | 0.022 |
| BGL | 4,631,261 | 320 | A1 | 338,733 | 0.127 | 0 | 0 | 1,058.5 | 0.509 |
| BGL | | | A2 | 26,101 | 0.730 | 0 | 0 | 81.6 | 0.741 |
| Spark | 16,075,117 | 236 | A1 | 7,489,238 | 0.028 | 0 | 0 | 31,734.1 | 0.305 |
| Spark | | | A2 | 3,870 | 0.495 | 0 | 0 | 16.4 | 0.640 |
| Thunderbird | 16,601,745 | 1,241 | A1 | 1,220,434 | 0.326 | 0 | 0 | 983.4 | 0.629 |
| Thunderbird | | | A2 | 76,876 | 0.473 | 0 | 0 | 61.9 | 0.770 |
| OpenStack | 207,632 | 48 | A1 | 139,734 | 0.249 | 0 | 0 | 2,911.1 | 0.354 |
| OpenStack | | | A2 | 4,239 | 0.515 | 0 | 0 | 88.3 | 0.917 |

- **A1·A2의 오병합은 5개 코퍼스 모두 0**: 두 방식은 정규화 뒤 같은 문자열일 때만 묶으므로 서로 다른 템플릿의 합침 0건. PROJECT.md §14 False Merge Rate 5% 이하는 이 코퍼스에서 충족(단, 이 지표는 템플릿 동일성 기준이며 장애 원인 동일성 기준이 아님. 서로 다른 원인이 같은 템플릿 로그를 내는 오병합은 이 데이터로 측정 불가)
- **결함은 과분할**: A2도 줄을 정답 템플릿보다 16.4~88.3배 쪼갬. 정답 템플릿 하나가 평균 수십 개 지문으로 갈라져 같은 사건의 반복 판정이 흩어짐. HDFS는 GA 0.000: 정답 템플릿 `BLOCK* NameSystem.allocateBlock: <*> <*>`(575,061줄) 하나가 지문 410개로 갈라짐. 원인은 경로의 단어(`/user/root/rand/`·`randtxt/`·`sortrand/`), 영문자·밑줄 뒤에 붙은 작업 번호(`_task_2008…`은 A2 숫자 규칙이 앞 글자 뒤 숫자를 보존해 첫 숫자만 남음) 같이 **숫자가 아닌 가변 토큰과 접두 숫자**로, A2 규칙 4종(UUID·시각·16진·숫자)이 다루지 않는 영역
- 실험용 변형 **a2x**(운영 코드 아님, `scale_logs_fingerprint.py`: A2 뒤 숫자·치환 표지를 포함한 공백 토큰 전체를 `<*>`로 대체): GA HDFS 0.9994, BGL 0.911, Spark 0.858, Thunderbird 0.566, OpenStack 0.564. 오병합이 생김: BGL 오병합 그룹 1.53%·줄 0.51%, Thunderbird 0.23%·0.53%, 나머지 0. 즉 과분할 제거와 오병합은 교환 관계이고 Thunderbird에서는 오병합 줄 0.53%·GA 0.566에 그쳐 규칙 정규화만으로 Loghub 파서 수준 미달(변형 한계, 로그 템플릿 파서 비교는 미측정)
- 영향 범위: 이 지표는 운영 오류 Event(수십~수백 종 메시지)가 아니라 공개 로그의 **일반 로그 줄** 기준 값. 운영 target 로그의 A1·A2 정확도는 EXP-0001~ 계열(`P1-08`) 결과를 따름. 이 EXP는 "공개 실로그에서 규칙 정규화의 과분할이 크다"는 외부 타당성 사실 1건만 추가

### 2. PostgreSQL 규모 측정 (100만 건, 코퍼스 5종 혼합, 1 GiB 컨테이너)

원시: `docs/evidence/2026-12-12/scale-logs/pg/`(`1m-build.json`, `1m.log`, `1m-build-hnsw.json`, `1m-hnsw-build.log`, `1m-ann.log`). FTS·trigram 셀은 `1m.log`, 정확 스캔 첫 100건도 같은 로그, 벡터 색인 셀은 `1m-ann.log`(`--skip-build`, 색인은 `1m-build*.json`). 모든 지연은 로드 평균 40~65 구간(`load_avg` 필드).

| 항목 | 값 |
| --- | --- |
| 적재 | 1,000만 건 `master` 표 COPY 448.7 s(22,285 행/s), 표 전체 6,615,810,048 B(임베딩 `vector(128)` 포함). 1M 부분표 CTAS 57.7 s, PK 17.7 s |
| 1M 표 크기 | heap 825,753,600 B(787.5 MiB), PK 22,487,040 B |

| 색인 | 생성 시간 | 크기 | 생성 중 메모리 최대(cgroup current / anon) | 비고 |
| --- | ---: | ---: | --- | --- |
| GIN tsvector(`simple`) | 43.7 s | 60,006,400 B | 1,023 MiB / 130 MiB | current는 페이지 캐시 포함 |
| GIN trigram | 66.8 s | 118,808,576 B | 1,024 MiB / 424 MiB | |
| IVFFlat(lists 1,000) | 102.6 s | 550,633,472 B | 1,024 MiB / 587 MiB | |
| HNSW(m 16, ef_construction 64) | 1,514.9 s(병렬 작업자 0, 다른 측정과 동시 실행) | 537,903,104 B | 1,024 MiB / 524 MiB | 첫 시도는 병렬 빌드 공유 메모리 533,778,656 B가 컨테이너 `--shm-size 256m` 초과로 `No space left on device`. 재시도 알림: `hnsw graph no longer fits into maintenance_work_mem after 437610 tuples`(512 MB 초과 후 느린 경로) |

| 방식 | 동시 | n | 오류 | p50 ms | p95 ms | p99 ms | hit@10 | precision@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 벡터 정확(순차 스캔) | 1 | 100 | 0 | 1,606 | 3,495 | 4,792 | 1.000 | 0.706 |
| FTS OR + `ts_rank_cd`(운영 matcher 질의 형태) | 1 | 6 | 0 | 5,894 | 8,317 | 8,317 | 1.000 | 0.883 |
| FTS OR + `ts_rank_cd` | 8 | 16 | 16 (타임아웃 20 s) | 20,013 | 20,384 | | | |
| FTS OR + `ts_rank_cd` | 32 | 66 | 60 | 20,110 | 20,378 | 20,435 | | |
| FTS 희귀 어휘 8개로 가지치기 | 1 | 4 | 0 | 8,664 | 12,687 | 12,687 | 1.000 | 1.000 |
| FTS 가지치기 | 8 | 20 | 5 | 14,307 | 20,186 | 20,330 | | |
| FTS 가지치기 | 32 | 69 | 56 | 20,116 | 20,352 | 20,571 | | |
| pg_trgm `similarity`(임계 0.4) | 1 | 12 | 0 | 1,997 | 8,030 | 8,030 | 1.000 | 0.767 |
| pg_trgm | 8 | 69 | 1 | 1,757 | 14,391 | 20,017 | | |
| pg_trgm | 32 | 158 | 20 | 3,553 | 20,161 | 20,256 | | |
| 벡터 정확(순차 스캔, 재측정 표본 40) | 1 | 40 | 0 | 3,146 | 7,775 | 10,703 | 1.000 | 0.703 |
| HNSW ef_search 40 | 1 | 200 | 0 | 13.2 | 154.7 | 304.4 | 0.215 | 0.137 |
| HNSW ef_search 40 | 8 | 200 | 0 | 12.5 | 121.4 | 143.2 | | |
| HNSW ef_search 40 | 32 | 200 | 0 | 65.6 | 328.2 | 331.6 | | |
| HNSW ef_search 100 | 1 | 200 | 0 | 11.4 | 87.1 | 193.8 | 0.230 | 0.140 |
| HNSW ef_search 100 | 8 | 200 | 0 | 12.5 | 37.8 | 50.4 | | |
| HNSW ef_search 100 | 32 | 200 | 0 | 42.1 | 123.8 | 173.0 | | |
| IVFFlat probes 10 | 1 | 200 | 0 | 16.6 | 132.5 | 256.2 | 0.215 | 0.137 |
| IVFFlat probes 10 | 8 | 200 | 0 | 19.1 | 197.6 | 627.2 | | |
| IVFFlat probes 10 | 32 | 200 | 0 | 47.2 | 275.0 | 291.8 | | |
| IVFFlat probes 30 | 1 | 200 | 0 | 3.7 | 12.2 | 22.0 | 0.215 | 0.137 |
| IVFFlat probes 30 | 8 | 200 | 0 | 6.6 | 27.6 | 35.4 | | |
| IVFFlat probes 30 | 32 | 200 | 0 | 10.4 | 26.5 | 31.9 | | |

- **벡터 근사 검색 품질이 목표 미달**: HNSW(ef 40·100)와 IVFFlat(probes 10·30) 모두 hit@10 0.215~0.230, 정확 대비 recall(top-10 거리 임계 기준, 표본 40) **0.2375**로 PROJECT.md §14 Recall@10 95%에 크게 못 미침(정확 스캔은 hit@10 1.000). 색인 종류·탐색 폭을 바꿔도 거의 같아 색인 파라미터 문제가 아닌 **코퍼스 성질**이 원인 후보: 100만 행 중 서로 다른 벡터 7,082종(0.7%)이라 동일 벡터가 평균 약 141행 중복되어 그래프·리스트 탐색이 같은 거리의 동점 행에 갇힘(가설, 중복 제거 후 재측정 미실행). 중복 제거(일반 코드, R5)를 색인 전에 적용하는 설계가 후속 검증 항목
- ANN 지연: HNSW ef 100은 1·8동시 p95 87.1·37.8 ms, 32동시 123.8 ms로 120 ms 경계. **단 recall 0.24라 지연 목표 충족이 의미 없음**. IVFFlat probes 30이 probes 10보다 빠른 것은 같은 프로세스에서 순서대로 실행된 셀의 캐시 상태 차이로 보이며 파라미터 효과 아님(미분리)
- n이 작은 이유: 셀당 30초 상한 안에 완료한 질의 수. 순차 스캔·FTS는 질의당 초 단위라 표본 소규모, n≤20 셀의 p95·p99는 최대값 근접(백분위수 신뢰도 낮음)
- **FTS 운영 질의 형태(질의 문서의 모든 어휘 OR 결합 → 일치 행 전부 `ts_rank_cd`로 점수 계산)는 100만 줄에서 p50 5.9 s**. 흔한 어휘가 하나만 있어도 일치 행이 수십만이 되어 순위 계산이 일치 행 수에 비례. 희귀 어휘 가지치기도 호스트 혼잡 하에 p50 8.7 s(표본 4건)라 이 질의 형태에서는 가지치기가 해법이 아님(미해결, 원인 분리 미측정: 호스트 load 40~65와 1 GiB 한도에서 heap 787 MiB가 `shared_buffers` 192 MB를 넘음)
- 같은 질의 형태의 소규모 기준: EXP-0109 코퍼스 680건에서 문서 질의 FTS p50/p95 69.9/235.9 ms(`docs/experiments/0109-negative-conclusion-review.md`). 즉 **120 ms 목표는 680건에서도 p95 기준 이미 초과**였고 100만 건에서 약 80배(p50 기준, 혼잡 조건 차이 포함)
- 메모리: 모든 색인 생성·질의 구간에서 cgroup `current`가 한도 1,024 MiB에 도달. 페이지 캐시가 대부분이며 OOM kill 0건(`docker inspect` 재시작 0). anon 최대는 생성 시 587 MiB, 질의 32 동시 시 271 MiB(trgm)

### 3. 같은 코퍼스·같은 질의 Qdrant 측정

조건: `qdrant/qdrant:v1.14.1` 1 GiB·4 CPU, 같은 `master` 표 100만 행·같은 128차원 벡터·같은 질의, HNSW m 16·ef_construct 64. **PG HNSW 빌드와 동시 실행**(호스트 load 35~50)이라 PG와 지연 직접 비교 금지. 원시: `engines/qdrant-1m.json`, `qdrant-1m.log`.

| 항목 | 값 |
| --- | --- |
| 적재(PG에서 읽기 포함, 1,000건 배치, `wait=true`) | 1,293.9 s |
| 색인 완료 대기 | 600 s 상한 도달(`index_wait_timeout: true`), 마지막 관측 색인 벡터 966,000/1,000,000(약 97%, 상태 yellow). 질의는 이 상태에서 실행 |
| 메모리(색인 후, cgroup) | current 669 MiB(anon 82 MiB, file 579 MiB), 적재 중 peak 1,024 MiB(한도) |

| 방식 | 동시 | n | 오류 | p50 ms | p95 ms | p99 ms | hit@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qdrant 정확(`exact: true`) | 1 | 100 | 0 | 1,683 | 3,445 | 6,882 | 1.000 |
| Qdrant HNSW(`hnsw_ef` 100) | 1 | 300 | 0 | 15.3 | 222.4 | 352.7 | 0.053 |
| Qdrant HNSW | 8 | 300 | 0 | 244.6 | 653.6 | 810.0 | 0.053 |
| Qdrant HNSW | 32 | 300 | 0 | 202.1 | 862.8 | 1,026.9 | 0.053 |

- Qdrant HNSW도 hit@10 0.053, 정확 결과와 gid 겹침 0.012로 PG 벡터 색인과 같은 방향으로 **근사 품질이 낮음**: 같은 중복 벡터 가설과 일치하나 미검증. 색인 미완료(97%) 상태 질의라 이 셀은 품질 비교 근거에서 제외
- 100만 행에서 Qdrant가 PG를 이긴다는 근거 0건: 지연은 PG HNSW와 같은 자릿수 대역에서 측정 조건(동시 실행·미완료 색인)이 달라 순위 판정 불가
- OpenSearch: 같은 코퍼스 측정 미실행(`scale_logs_engines.py opensearch` 구현만 완료, 시간 상자)

### 4. 비용 모델과 가격 가정

가격은 **측정이 아니라 가정**이다. 출처: [Usage.ai RDS 가격표](https://instances.usage.ai/rds)·[OpenSearch 가격표](https://instances.usage.ai/opensearch)(AWS 공개 단가 집계, us-east-1, Single-AZ 온디맨드, 2026-12-11 조회). 월 환산은 730 시간. Qdrant Cloud는 계산기(`https://cloud.qdrant.io/calculator`) 응답에서 단가를 추출하지 못해 **미조회**(표에 가격 미기재).

| 구성 | vCPU | 메모리 GiB | 시간당 | 월(730 h) |
| --- | ---: | ---: | ---: | ---: |
| RDS `db.r6g.large` | 2 | 16 | $0.225 | $164.25 |
| RDS `db.r6g.xlarge` | 4 | 32 | $0.450 | $328.50 |
| RDS `db.r6g.2xlarge` | 8 | 64 | $0.899 | $656.27 |
| OpenSearch `r6g.large.search` | 2 | 16 | $0.167 | $121.91 |
| OpenSearch `r6g.xlarge.search` | 4 | 32 | $0.335 | $244.55 |

- RDS 가격은 인스턴스만, 스토리지(gp3)·I/O·백업·다중 AZ 제외. OpenSearch도 인스턴스만, EBS·전용 마스터 제외
- 100만 건 측정 크기(1M, 실측): heap 788 MiB + GIN tsv 57 MiB + trgm 113 MiB + IVFFlat 525 MiB + HNSW 513 MiB ≈ 색인 포함 약 2.0 GiB(PK 21 MiB 별도). **선형 외삽(가정)**: 1,000만 건 약 15~20 GiB, 1억 건 약 150~200 GiB. 벡터 색인이 메모리에 올라야 지연이 유지되므로 1,000만 건은 `r6g.xlarge`(32 GiB)급, 1억 건은 단일 노드 한계 초과가 구조적 근거 후보(외삽, 미측정)
- 컨테이너 수: PG만 사용 +0(기존 `intelligence-db` 활용), Qdrant +1, OpenSearch +1(힙 512 MiB 이상, 최소 JVM)

### 5. 안정성·트래픽 형태 (미실행 항목 명시)

- 지속 부하 10분 이상 p99 드리프트, 색인 생성 중 동시 질의 영향, 재시작 복구 시간, 한도 OOM, vacuum·bloat: **미측정**(요청 시간 상자 60분과 호스트 load average 40~139로 15분 상한 안에 완료 불가). 관측된 단편만 기록: HNSW 생성(1,514.9 s) 동안 별도 Qdrant 적재가 동시 실행되었고 두 측정 모두 완주, OOM 0. 색인 생성 중 cgroup 메모리가 한도에 붙었으나 OOM 0, 동시 8·32 질의에서 20 s 타임아웃이 반복되어 **과부하 시 PG는 지연 증가가 아니라 타임아웃으로 무너짐**(FTS 8동시 오류 16/16)
- 혼합·버스트 질의: 미측정(단일 정상 상태 질의 집합만)

## 해석

1. 정확도 쪽 결론은 단단: 규칙 지문은 오병합이 아니라 **과분할**이 문제이고, 과분할을 줄이는 규칙(a2x)은 오병합과 맞교환(BGL·Thunderbird). A2의 숫자 규칙 보강은 별도 변경으로 다룰 후보이며 이 EXP에서 운영 코드 변경 0건
2. PG 한계의 첫 번째 원인은 규모가 아니라 **질의 형태**: OR 결합 전문 검색 + 일치 행 전수 순위 계산. 1 GiB·혼잡 호스트에서 100만 줄이면 p50이 초 단위. 목표(p95 ≤ 120 ms)를 잃는 규모는 이 질의 형태에서 680건~100만 건 사이이며 더 작은 규모의 실측은 EXP-0109의 680건뿐이라 **정확한 전환점은 미특정**
3. PG 안에서 가능한 완화(AND/구절 질의, 일치 행 상한 후 순위, `ts_rank` 대신 BM25 확장, 부분 인덱스)는 미시도. 따라서 "PG가 한계"가 아니라 "현 matcher 질의 형태가 한계"까지만 결론
4. 합성(복합) 선택은 아래 의사결정 표. 가격은 가정이라 절대 비용 결정에 미사용

### 의사결정 표 (채운 칸은 측정값, 나머지 미측정)

| 기준 | PG FTS(현 질의) | PG pgvector | Qdrant | OpenSearch |
| --- | --- | --- | --- | --- |
| 정확도(hit@10, 100만) | 1.000(n=6) | 정확 1.000, HNSW·IVFFlat 0.215~0.230 | 정확 1.000, HNSW 0.053 | 미측정 |
| 지연 p50(1 동시, 100만) | 5,894 ms | 정확 1,606 ms, HNSW ef 100 11.4 ms | 정확 1,683 ms, HNSW 15.3 ms | 미측정 |
| 지연 p95(8 동시, 100만) | 타임아웃 20 s | HNSW ef 100 37.8 ms | 653.6 ms(동시 실행 간섭) | 미측정 |
| 비용(상주 메모리, 100만) | +0 컨테이너, 색인 57 MiB | HNSW 513 MiB, IVFFlat 525 MiB | cgroup current 669 MiB | 미측정 |
| 색인 시간(100만) | 43.7 s | HNSW 1,514.9 s, IVFFlat 102.6 s | 적재 1,293.9 s + 색인 600 s 초과 | 미측정 |
| 안정성 | 8동시에서 타임아웃 | 한도 도달, OOM 0, 지속 부하 미측정 | 미측정 | 미측정 |
| 운영 복잡도 | 기존 | 기존 | 컨테이너 +1, 계약·이중 쓰기 | 컨테이너 +1(JVM), 계약·이중 쓰기 |

### 손익분기 규모 (PG가 복합 최선이 아니게 되는 지점)

| 질문 | 현재 근거 | 판정 |
| --- | --- | --- |
| P95 ≤ 120 ms를 잃는 규모, 현 FTS 질의 형태 | 680건 p95 235.9 ms(EXP-0109), 100만 줄 p50 5,894 ms | **680건에서 이미 초과**. 이 질의 형태의 한계는 규모가 아니라 형태 |
| 같은 목표, 벡터 근사 검색 | 100만 줄 HNSW ef 100 p95 87.1 ms(1동시)·37.8(8)·123.8(32) | 100만 줄에서 지연 목표 충족, 단 **recall 0.24로 품질 미달**(중복 벡터 가설) |
| Recall@10 95% 이상을 잃는 규모 | 정확 스캔 1.000, 근사 0.215~0.230 | 100만 줄에서 이미 미달. 더 작은 규모 측정 0건이라 전환점 미특정 |
| PG 한계가 엔진 교체 근거인가 | Qdrant도 같은 코퍼스에서 근사 hit@10 0.053 | **아님**: 엔진을 바꿔도 같은 코퍼스 성질(중복) 때문에 품질 미달, 한계 원인이 PG 고유라는 증거 0건 |
| 5M·10M 이상 | 측정 0건 | **미측정**. 외삽(선형 가정)으로만 메모리 15~20 GiB(1,000만), 150~200 GiB(1억) |

- 결론: 이 코퍼스에서 PG가 복합 최선이 아니게 되는 **손익분기 규모는 특정하지 못함**. 측정으로 확인된 한계 2건은 (1) 현 FTS 질의 형태, (2) 동일 벡터 대량 중복 코퍼스에서 근사 색인의 recall. 두 한계 모두 엔진 교체 이전에 질의 형태 변경·중복 제거로 먼저 검증하는 낮은 단계 후보
- 메모리 기준 규모 외삽(가정): 1 GiB 한도에서 heap 788 MiB + 색인 합계가 한도를 넘어 페이지 캐시 경합으로 지연이 초 단위가 됨. 100만 줄이 1 GiB 컨테이너의 실질 상한 근처이며 `r6g.large`(16 GiB, 월 $164.25 가정)급이면 약 800만 줄까지 메모리 상주 가능(선형 외삽, 미측정)

## 도입 검토서 (기술별)

### Elasticsearch·OpenSearch (BM25 + 하이브리드)

| 항목 | 내용 |
| --- | --- |
| 구조적으로 필요한 가장 강한 시나리오 | 억 단위 로그 줄의 전문 검색, 샤드·복제 확장, facet·집계(서비스·템플릿별 건수), 하이브리드 순위 융합, 무중단 재색인(alias 전환), 다국어 분석기, 보존 계층(hot/warm/cold) |
| 이번에 측정한 것 | 0건(OpenSearch 100만 건 측정 미실행). EXP-0109에서 680건 BM25 R@10 0.722(문서 질의) |
| 현재 근거 | 이 저장소의 Incident 문서 규모는 수백 건이며 장애 원인 분석 질의는 단건. 로그 줄 전문 검색은 Loki가 이미 담당(ADR-0047) |
| 도입 트리거(제안, 측정 필요) | (a) 같은 질의 형태를 개선한 PG 질의가 100만 줄 이상에서 p95 120 ms 초과, (b) 서비스·템플릿 facet 집계를 1초 이내 요구, (c) 코퍼스 5,000만 줄 이상이고 보존 계층 필요. 셋 중 하나와 이 EXP 후속 측정(OpenSearch 같은 코퍼스)이 필요 |
| 결론 | **보류**. 최선 시나리오 구축은 미실행이라 "이긴다/진다" 판단 근거 0건. 트리거만 정의 |

### Qdrant·Milvus (pgvector 대체)

| 항목 | 내용 |
| --- | --- |
| 구조적으로 필요한 가장 강한 시나리오 | 벡터 1,000만 건 이상, 필터+벡터 질의(테넌트·서비스), 샤드·복제 확장, 양자화, 색인 중 질의 안정성 |
| 이번에 측정한 것 | 100만 행 Qdrant 1 GiB: HNSW p50 15.3 ms(1동시)·p95 862.8 ms(32동시, 동시 실행 간섭), hit@10 0.053(색인 97% 시점), PG 벡터 색인과 같은 낮은 근사 품질(EXP-0112 §3). 필터 벡터·1,000만 건은 미측정 |
| 도입 트리거(제안) | 벡터 색인이 DB 공유 메모리의 절반을 넘음, HNSW 재색인이 동시 질의를 막아 p99가 목표 초과, 필터 선택도 낮은 질의에서 recall 저하 |
| 결론 | **보류**. 트리거 미충족(현재 Incident 문서 수백 건) |

### Redis 캐시

| 항목 | 내용 |
| --- | --- |
| 구조적으로 필요한 가장 강한 시나리오 | 같은 질의의 반복(재질의율 높음), 핫 키 |
| 이번에 측정한 것 | 0건(캐시 적중률 측정 미실행, 질의 반복 분포 미보유) |
| 상태 | Redis는 이미 채택(ADR-0046 멱등 기록). 검색 캐시 용도 도입 근거 미측정 → **보류** |

### 공통 이행 계획 (트리거 T1~T6 중 하나 충족 시)

| 단계 | 내용 | 롤백 |
| --- | --- | --- |
| 1 계약 선행 | `contracts/`에 검색 질의·결과 포트 형식 고정(후보 ID·점수·근거), `ports.py`의 `IncidentMatcher`와 정합 | 계약 변경 철회 |
| 2 이중 쓰기 | 색인 시점에 PG와 새 엔진에 동시 기록, 새 엔진 실패는 경고만(PG가 원본) | 이중 쓰기 끔 |
| 3 백필 | PG `incident_document`에서 배치 적재, 건수·해시 일치 검사 | 새 엔진 인덱스 삭제 |
| 4 그림자 읽기 | 같은 질의를 두 엔진에 보내 결과 일치율·지연 기록(사용자 응답은 PG) | 그림자 끔 |
| 5 전환 | 일치율·p95·recall 트리거 충족 시 읽기를 새 엔진으로, PG fallback 유지(`PROJECT.md` §15 검색 엔진 장애 대응) | 읽기를 PG로 되돌림 |

## 한계와 위협 요인

- 호스트 load average 40~139: 모든 지연·타임아웃 비율이 비혼잡 환경보다 나쁨. 상대 비교만 유효
- 계획 대비 미실행(시간 상자 60분과 호스트 혼잡): 5M·10M 규모 색인·질의, OpenSearch, 필터 벡터 검색(테넌트 속성 `tenant`는 코퍼스에 생성했으나 질의 미실행), 지속 부하 10분, 동시 색인·질의, 재시작 복구, OOM, vacuum·bloat, 혼합·버스트 질의, 재색인 무중단, 다국어·재순위. **5M+ 측정이 없으므로 "5M에서 PG가 N ms" 같은 값은 이 EXP에 미기재**
- 임베딩이 어휘 해시라 벡터 hit@10 1.0은 질의가 같은 템플릿 줄과 어휘가 겹치는 로그 특성의 결과. 의미 검색 recall이 아님
- 질의가 템플릿 균등 추출 1,000개 중 앞 100~300개, 질의 간 반복 0
- 지문 정확도는 줄 단위(로그 줄)이며 운영 오류 Event 단위가 아님
- PROJECT.md §14에는 검색 지연 목표 부재(§14는 Recall@10 95% 이상, False Merge Rate 5% 이하, P95 분석 시간 120**초**). 지시문의 "P95 ≤ 120 ms"는 작업 요청의 작업 목표이고 PROJECT.md 인용 아님
- 가격은 제3자 집계 사이트의 공개 단가 복사(가정), 공식 AWS 가격 페이지 직접 조회 아님

## 원시 데이터

- 지문: `docs/evidence/2026-12-12/scale-logs/fingerprint/{HDFS,BGL,Spark,Thunderbird,OpenStack}.{json,log}`
- PG: `docs/evidence/2026-12-12/scale-logs/pg/{1m-build.json,1m.log,1m-hnsw-build.log}`
- 엔진: `docs/evidence/2026-12-12/scale-logs/engines/`
- 대용량 원본·파생: `~/.local/state/aiops/datasets/loghub2/`(저장소 밖, sha256은 위 manifest·`SHA256SUMS`)

## 재현 명령

```bash
uv run --project intelligence --with numpy python experiments/tools/scale_logs_fingerprint.py \
  --data ~/.local/state/aiops/datasets/loghub2 --dataset HDFS --out docs/evidence/2026-12-12/scale-logs/fingerprint
uv run --project intelligence --with numpy python experiments/tools/scale_logs_corpus.py \
  --data ~/.local/state/aiops/datasets/loghub2 --out ~/.local/state/aiops/datasets/loghub2/derived
cd experiments/tools
uv run --project ../../intelligence --with numpy python scale_logs_pg.py up
uv run --project ../../intelligence --with numpy python scale_logs_pg.py load
uv run --project ../../intelligence --with numpy python scale_logs_pg.py scale 1m --out ../../docs/evidence/2026-12-12/scale-logs/pg --queries 300 --queries-conc 300 --wall-cap 30 --exact-sample 100
uv run --project ../../intelligence --with numpy python scale_logs_pg.py scale 1m --out ../../docs/evidence/2026-12-12/scale-logs/pg --skip-create --indexes hnsw --build-only --maint-workers 0 --result-suffix=-hnsw
uv run --project ../../intelligence --with numpy python scale_logs_engines.py qdrant 1m --out ../../docs/evidence/2026-12-12/scale-logs/engines --queries 300 --wall-cap 30
uv run --project ../../intelligence --with numpy python scale_logs_pg.py down
```
