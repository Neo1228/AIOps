# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 16 완료 + 역량 보강 + MCP 툴·프롬프트·리소스 + 요약 영속 저장 + React shadcn UI·에이전트 증거 캡처 |
| 진행 중 작업 | — |
| 다음 작업 | 1순위: Tempo 768m 한도 장시간(30분 block cut 수회) 관측 후 ADR-0080 확정 또는 복귀, 502·504 원인 분석. 2순위: 변경 순위·Investigation 검증에 온톨로지 경로 통합 여부 측정. 3순위(기존): 독립 매체(외장 디스크 등) 연결 후 백업 사본·별도 키 보관과 복구 시험. 2순위: 백업 용량 감시·승인 후 수동 보존 정책. 3순위: 실제 trial dump 전체 경로와 자원 피크 측정 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | 운영 | 원시 실험 데이터(`experiments/runs/`) 공유 위치: git 제외 유지 vs 압축 보관 | git 제외 유지, 보고서에 run_id와 재현 명령 기재 |

## 결정 기록 (최근)

| 날짜 | 결정 | 근거 |
| --- | --- | --- |
| 2026-12-11 | 온톨로지 TOML(클래스 22·관계 10·개체 57)과 정합 검사, 재생 27개 지표 전후 동일. AWS 의존(SQS·SSM·Floci) 평가: 큐 3종 144,000건 손실·중복 0, 현재 수요 0.117 msg/s라 대체 이득 없음, 유지. Tempo GOMEMLIMIT 384MiB·한도 768m 임시 적용(proposed, 장시간 미검증) | ADR-0078·0079·0080, EXP-0104~0106 |
| 2026-12-11 | 실제 trial 종료 경로: p40 첫 DB 점유 L3 VERIFIED, schema.dump 87,748 B 자동 생성. 30분 부하+trial 동시 관측 throttling 0·OOM 0, Tempo 최대 0.820. 독립 매체 사본은 Drive 권한 거부로 0건 | EXP-0102·0103, ADR-0075 |
| 2026-12-10 | 기존 백업 자동 삭제 중단(R10), 백업 복호화 실패 시 임시 평문 정리. 독립 매체 사본과 별도 보관 키 회수·복원은 미검증 | ADR-0075, EXP-0101 |
| 2026-12-10 | 조치 trial 정리 단계별 오류가 발생해도 나머지 정리·schema dump를 시도하고 원래 시험 오류 보존. 실제 trial 전체 실행은 미검증, detection trial 적용 보류 | EXP-0103, `intelligence/tests/test_remediation_trial.py` |
| 2026-12-10 | 부분 복원 추가 조사: 기존 산출물만으로 누락 스키마의 원본 Incident를 결정적으로 재구성할 근거 미확인. 101건은 집계 차이이며 실제 손실 건수 미확인 | ADR-0077, EXP-0103 |
| 2026-12-10 | Docker 호스트 초기화 후 off-VM 암호화 백업 경로: Postgres 3 DB + intelligence-db 전체 스키마, strict restore tables·rows 일치, VM wipe 전용 컨테이너 drill. 당시 보관 7세트 설정은 이후 자동 삭제 중단 | ADR-0075, EXP-0101 |
| 2026-12-10 | intelligence-db 스키마 복구: 과거 목록 32개와 신규 4개, 합계 507건 복원; 과거 합계 569건과 복원분 468건의 차이 101건은 산술값, 실제 손실 미확인; KPI CLI·API 일치 | ADR-0077, EXP-0103 |
| 2026-12-10 | 실험 종료 시 `remediation_trial.py`가 intelligence 스키마 `pg_dump -Fc`를 trial logs에 저장하도록 변경 (다음 실행에서 검증 예정) | ADR-0077 후속 |
| 2026-12-10 | 자원 재배분: evidence-capture 2GiB→1GiB, Grafana 1GiB→1280MiB; 콜드스타트 5분·3RPS 150초 throttling 0, 450/450 HTTP 201; 30분 post-recovery 최대 비율 0.630, ADR proposed | ADR-0076, EXP-0102 |
| 2026-12-10 | 데이터 복구 후 off-VM backup 재검증: Postgres·intelligence-db backup-now 후 strict table/row restore 일치, intelligence 925 tables·3,380 rows | ADR-0075, EXP-0101 |
| 2026-12-10 | 실험 스키마 복원: 과거 목록 복원분 468건 + 신규 `p29`~`p32` 39건, 총 507건; 소실 전 합계와 차이 101건, 개별 동일성·실제 손실 미확인 | ADR-0077, EXP-0103 |
| 2026-12-10 | Docker 컨테이너 DNS: `192.168.5.1`에서 외부 CDN 응답 누락 → dockerd DNS `1.1.1.1`·`8.8.8.8`, 6/6 확인, `make up` 통과 | `docs/evidence/2026-12-10/docker-wipe/` |
| 2026-12-09 | ADR-0072 accepted: 실주입으로 선언 없는 runbook의 첫 DB 풀 고갈 4/4 L3 VERIFIED(개입 0, 94.0~106.4 s), provider 지연 L2 유지. 신규 Incident `capture_evidence` 성공, trace crop 1909→1400 전체 waterfall, `assistant-basic` 출력 한도 1024 | ADR-0072, EXP-0100 |
| 2026-12-09 | cAdvisor `name` 라벨 경쟁 근본 원인(factory 등록 순서 무작위): `containerd_namespace` 변경으로 재생성 실패 4/5→0/16, Colima VM 오늘 4회 종료(guest OOM·sleep·디스크 배제, 원인 미확정), launchd(`brew services`) 기동 | ADR-0074, EXP-0099 |
| 2026-12-09 | intelligence-api 전용 SELECT 전용 role `intelligence_reader`: 쓰기·DDL·`SET ROLE` 전부 거부, 이후 생성 스키마 자동 조회, KPI 569·17·20 동일 | ADR-0073, EXP-0098 |
| 2026-12-09 | 첫 발생 자율 조치 구조 판정(proposed): 선언 없는 runbook 재생 승인 28→9, 호출 2→2, 오조치 0, 배포 카탈로그는 이미 첫 발생 승인 0 | ADR-0072, EXP-0097 |
| 2026-12-09 | 컨테이너 31개 전부 mem_limit·restart·로그 회전, 최대 사용률 0.554, 메모리 알림 실발화(0.948 probe 330초), `ContainerRestarted`·`CadvisorContainerSeriesMissing` 규칙, `container_oom_events_total` 사용 불가(alloy#7361) | ADR-0071, EXP-0096 |
| 2026-12-09 | 대표 원인 선정: 해소된 Fault가 더 강한 증거 등급의 다른 서명 알림을 흡수하지 않음, 재생 57건 중 허위 자동 해결 1→0, 사람 호출 4→4, 첫 발생 L2 승인이 자동 처리율 주요 요인 | ADR-0070, EXP-0095 |
| 2026-12-09 | Incident 조회 브리지: `intelligence-api`(8093, 읽기 전용) + 툴 `incident_list`·`incident_detail`·`automation_kpi`, KPI가 `make kpi`와 9개 지표 일치(569건), 채팅 답변이 DB 값과 일치 | ADR-0069, EXP-0094 |
| 2026-12-09 | 단계 한도 도달 시 도구 없는 최종 모델 호출 1회로 응답 확보, `assistant-basic` max_steps 6→10: 한도 강제 5/5 응답, 변경 전 0/2, 원 요청 5스텝 완료 | ADR-0068, EXP-0092 |
| 2026-12-09 | 미수집 지표 해소: SQS 큐 깊이 gauge, Alloy cAdvisor(462 series), Alertmanager preset, 알림 규칙 2종, Grafana panel 24~29 | ADR-0067, EXP-0093 |
| 2026-12-09 | 전 인프라 지표: Loki·Tempo·Alertmanager·Grafana scrape, Redis exporter, Prometheus target 17 up, Redis preset 3종 | ADR-0066, EXP-0091 |
| 2026-12-09 | trace 증거: 자체 waterfall 제거, Grafana Trace panel `Show all spans` crop 1080×493 | ADR-0063 개정, EXP-0091 |
| 2026-12-09 | 채팅 UI 로컬 라벨 제거: `로컬`·`assistant-basic` 표기 삭제, Grafana trace panel 단일 crop | ADR-0064 개정 |
| 2026-12-09 | 인프라 수치 도구: `infra_metrics` preset 11종, HTTP p95·PostgreSQL·HikariCP·OTel·Loki 실제 조회, 3초 timeout | ADR-0065 |
| 2026-12-09 | dashboard 증거 검증: target·postgres·logs·spanmetrics·traces 5종 201, 13.683~18.613초, PNG 1100×700 | EXP-0090 |
| 2026-12-09 | 증거 링크·다중 dashboard: target·postgres·logs·spanmetrics·traces catalog, `panel_observation`·`dashboard_url`·`trace_explore_url`, timeout 60/70/90/100s | ADR-0063 개정 |
| 2026-12-09 | KPI 실험 스키마 집계: `p8_p25` 9건·auto 2·MTTD 20.977 s·MTTR 137.571 s, p7·p8·p9 전체 569건 | ADR-0060 개정 |
| 2026-12-09 | 채팅 UI: React·Vite·Tailwind·shadcn/ui·Sidebar 전면 교체, monochrome·icon-first, 기존 `static/index.html` 삭제 | ADR-0064 |
| 2026-12-09 | 에이전트 증거 캡처: `capture_evidence` 툴, evidence-capture 8092, 실제 17.9초·PNG 2장, timeout 40/60/70s | ADR-0063 |
| 2026-12-09 | 채팅 UI: shadcn 토큰·컴포넌트 이식, Markdown 7종, 증거 시작·끝 범위 조회, `from`·`to` 툴, `INTERVAL` 캡처 | ADR-0062, ADR-0061 |
| 2026-12-09 | 자동화 KPI CLI: incidents·auto_verified·paged·human_interventions·MTTD·MTTR, 빈 DB 0/null, 테스트 3건 | ADR-0060, EXP-0089 |
| 2026-12-08 | PostgreSQL 백업 age 암호화: `.dump.age`, 2.295초, 복원 1.328초, table 9=9, legacy fallback | ADR-0059, EXP-0088 |
| 2026-12-08 | PostgreSQL 백업 상태 exporter: last_success·age·크기, Prometheus up=1, 알림 14개 | ADR-0058, EXP-0087 |
| 2026-12-08 | OTel Tempo 영구 큐: file_storage, Tempo 중지 큐 2, 복구 후 0, trace 3건, 규칙 12 | ADR-0057, EXP-0086 |
| 2026-12-08 | PostgreSQL 논리 백업·복원 검증: 20MB 3.212초, 복원 1.760초, table 9=9, keep 7 | ADR-0055, EXP-0084 |
| 2026-12-08 | 인프라 증거 캡처: Playwright로 Grafana 지표·Tempo trace 실제 PNG, 14.913초, `make evidence-capture` | ADR-0056, EXP-0085 |
| 2026-12-08 | OTel span metrics: spanmetrics connector, 165 series, 4 서비스, p95 26.244ms, Grafana 대시보드 | ADR-0054, EXP-0083 |
| 2026-12-08 | Alertmanager 3-node cluster: gossip 9094, Prometheus 3 targets, 같은 알림 3회 주입→sink 1회, AM1 중지 중 AM2 전달 | ADR-0053, EXP-0082 |
| 2026-12-08 | Loki ruler 로그 알림: 규칙 2종, synthetic push→sink 11.073초, Alertmanager 공유 | ADR-0052, EXP-0081 |
| 2026-12-12 | 로컬 인프라 슬림화: Redis replica·sentinel 3·Alertmanager 2개 제거(32→26 컨테이너), Alertmanager 알림 전달 40→10초, Loki 알림 경로 단절 수정 | ADR-0081, EXP-0107 |
| 2026-12-08 | PostgreSQL 관측: pg_stat_statements·auto_explain, exporter 630지표, slow SQL 252ms plan, 대시보드·규칙 4종 | ADR-0050, EXP-0079 |
| 2026-12-08 | Promtail → Grafana Alloy 이관: Docker 로그 수집 동등, Alloy 메모리 125.6MiB(Promtail 39.8MiB), Alloy UI 12345 | ADR-0049, EXP-0078 |
| 2026-12-08 | Prometheus Alertmanager 알림 라우팅: 규칙 6종, critical·warning 억제, sink JSONL, tool-runtime 중단 2분+10초 전달 | ADR-0048, EXP-0077 |
| 2026-12-08 | 외부 MCP 카탈로그 서버: Streamable HTTP, `catalog_search`·`service_status`·`service_list`, 리소스·프롬프트, Actuator 상태 2초 캐시, bearer token·요청 제한·감사 로그, 상태 이력·가동률·Prometheus 지표, Compose 8091, fail-open | ADR-0039, EXP-0068 |
| 2026-12-08 | MCP 세션 복구·연결 재사용·병렬 발견: 목록 404 재초기화 1회, 동시 호출 16건 초기화 1회, 갱신 지표 | ADR-0038, EXP-0067 |
| 2026-12-08 | Loki 로그 집계: Promtail Docker 수집, `service` 라벨·trace_id 보존, LogQL 0.08초, Grafana `logs.json` | ADR-0047, EXP-0076 |
| 2026-12-08 | Redis 공유 멱등 기록: Lua 원자 claim, JSON 기록, 같은 키 2회 같은 invocation_id, Compose AOF | ADR-0046, EXP-0075 |
| 2026-12-08 | Tempo trace 저장·조회: Collector dual write, trace_id 0.18초 vs 파일 1.18초(124MB), Grafana datasource | ADR-0045, EXP-0074 |
| 2026-12-08 | Bedrock Knowledge Base 검색 백엔드: `search` Bedrock 런타임·`search-pg` 오프라인, metadata→Incident, PG 한계 문서화 | ADR-0044, EXP-0073 |
| 2026-12-08 | assistant-basic 외부 MCP 카탈로그 툴: `mcp_catalog_*` 4종 허용, 툴 부재 시 자동 제외, 사가 38건 | ADR-0043, EXP-0072 |
| 2026-12-08 | 첨부 본문 검색: V8 `content_search` tsvector·GIN, `plainto_tsquery`·`ts_rank_cd`·`ts_headline`, 대화 격리 | ADR-0040, EXP-0069 |
| 2026-12-08 | 대화 텍스트 첨부: 대화당 2건·4,000자, `text/plain`·`text/markdown`, Agent Run 맥락 8,000자 포함, 메시지 이력 미저장, 내보내기·가져오기·분기 복제, 본문 조회·다운로드·교체·전문 검색 | ADR-0037, EXP-0066 |
| 2026-12-08 | agent-orchestrator 일괄 소비: 2건 이상 호출은 일괄 API, 정책 거절 제외·결과 순서 보존, 단건·예산 부족은 순차 폴백 | ADR-0036, EXP-0065 |
| 2026-12-08 | 툴 일괄 실행: 호출별 멱등 키, 최대 16건 병렬, 항목별 `COMPLETED`·`REJECTED`·`FAILED`·`TIMED_OUT`, 배치 풀 4 | ADR-0035, EXP-0064 |
| 2026-12-08 | 툴 입력 객체 배열: `InputProperty.itemProperties`, 중첩 객체·배열·기본값 검증, MCP 객체 배열 매핑 | ADR-0034, EXP-0063 |
| 2026-12-08 | 툴 입력 검증 API: `POST /v1/tools/{tool_name}/validate`, 실행 없이 기본값 적용 | ADR-0034, EXP-0063 |
| 2026-12-08 | `evaluate_expressions` 툴: 객체 배열 1~20건, 항목별 성공·실패 | EXP-0063 |
| 2026-12-08 | OpenAI 호환 SSE 스트리밍: 8줄, role/content/finish/[DONE], 약 2.97 s | EXP-0059 |
| 2026-12-08 | 분기 트리 API: 조상·모든 자손, 자식 1·부모 자손 1 | EXP-0062 |
| 2026-12-08 | 분기 계보: `conversation_fork` V6, 부모/자식 lineage API, UI 이동 버튼, 요약 복제 | EXP-0062 |
| 2026-12-08 | 대화 분기: assistant 메시지까지 복제, 201, 메시지 2·제목 `(fork)` | EXP-0061 |
| 2026-12-08 | 대화 JSON 내보내기·가져오기: 형식 `aiops.conversation.v1`, 2메시지 왕복, FAILED 제외 | EXP-0060 |
| 2026-12-08 | OpenAI 호환 API: `/v1/models` 2개, 비스트리밍 chat completion 3,068.3 ms·usage 12 | ADR-0033, EXP-0058 |
| 2026-12-08 | 대화 휴지통·복구: `trash=true` 목록, `POST /restore`, 삭제 후 1건·복구 후 1건 | EXP-0057 |
| 2026-12-08 | 대화 검색·페이지네이션·소프트 삭제: 커서 `(created_at,id)`, 제목·본문 ILIKE, 삭제 204 | EXP-0056, `ConversationControllerTests` |
| 2026-12-08 | 대화 목록 API·UI 사이드바: 워크스페이스 대화 30건, 선택 시 이력 로드 | `GET /v1/conversations`, EXP-0055 |
| 2026-12-08 | 요약 생성기·프롬프트 버전 저장: `generator`, `prompt_version`, L2 응답 필드. 실호출 2,815.8 ms·66/17 토큰 | ADR-0031, V4 마이그레이션 |
| 2026-12-08 | MCP 리소스 구독·해제 수락(정적 문서, 변경 알림 0건). 미등록 URI -32602 | ADR-0029, `McpControllerTests` |
| 2026-12-08 | 채팅 UI 브라우저 스모크: 대화 생성·메시지 전송·`COMPLETED` 표시 확인 | EXP-0054, 스크린샷 |
| 2026-12-08 | L2 식별자 보존 열세: 합성 FACT 20건 중 L2 2/20, L1 9/9. 기본값 L1 유지 | EXP-0053 |
| 2026-12-08 | L2 LLM 요약: agent-orchestrator `/v1/conversation-summaries`, 쿼터 재사용, chat-api `mode=llm` 선택·L1 대체. 실호출 2,560 ms·98/54 토큰 | ADR-0031, EXP-0051 |
| 2026-12-08 | 도구 선택 정책: 의도 없는 calculator·current_time 거부, 영어 산술 인식. OpenAI 준수 75% → 100%, 정확도 유지, p50 2336.3 ms | ADR-0032, EXP-0052 |
| 2026-12-08 | OpenAI 도구 준수 기준선: 정확도 100%, 도구 준수 75%, 호출 13건. 수정 프로브 사용 | EXP-0050, `tool-quality-openai-20261208.json` |
| 2026-12-08 | 요약 TTL 90일, 1시간 주기 정리 | ADR-0030, `ConversationSummaryCleanupTests` |
| 2026-12-08 | 최소 채팅 UI: 정적 `index.html`에서 대화 생성·메시지 전송·응답 표시. 별도 프론트엔드 빌드 0건 | PR #229, `ChatUiResourceTests` |
| 2026-12-08 | 대화 맥락 초과 시 제거 구간을 추출 요약 1건으로 보존(L1). 추가 LLM 호출 0건 | ADR-0030, `conversation_summary` 영속 저장, `ConversationServiceTests`·`ConversationSummaryTests`, EXP-0047·0048 |
| 2026-12-08 | tool-runtime에 MCP Streamable HTTP 채택. 기존 레지스트리·검증·timeout 재사용, 무상태 엔드포인트 | ADR-0029, `McpControllerTests` 7건·`McpClientTests` 3건, 공식 MCP SDK 서버 연결, 461.46 RPS·p95 24.55 ms·오류 0 (EXP-0046)·주기 재발견 |
| 2026-12-08 | 상용화 역량은 프레임워크 전면 도입 대신 필요한 구조만 이식(수명주기 콜백·실행 훅·맥락 예산·궤적 채점) | ADR-0028, PR #207~#211, EXP-0045: 정확도 93.6%, 도구 준수 재측정 필요 |
| 2026-12-01 | 자율 조치(L3)는 같은 서명·같은 runbook의 가장 최근 실행 결과가 VERIFIED일 때만. 설정 드리프트는 기준값 미만이면 값 복원 | EXP-0016·0017: 서명 혼합 차단, 검증 후 실패 시 L2 회귀 |
| 2026-12-01 | 대표 서명에 포화 근거가 없으면 대표 감지 후 60초까지 계획 보류 | EXP-0017: 호출 측 오류·콜드스타트 지연의 대표 선점 제거 |
| 2026-12-01 | L3에 runbook 정의 지문 일치 조건 추가 (정의 변경 시 L2 회귀) | EXP-0018: 변경 전 정의 검증 이력으로 자율 조치되는 공백 차단, 회귀 시험 자율도 경로 동일 |
| 2026-12-01 | runbook 없는 원인은 120초까지 신호 정상 재확인 후 정상이면 호출 없이 종료(VERIFIED `SIGNALS_NORMAL`). `watch`·`work`는 DB 단절 시 백오프 재연결 | EXP-0019: 자기 해소 60초 호출 0, 지속 150초 호출 1, DB 단절로 시험 무효(EXP-0017) 재발 방지 |
| 2026-12-01 | 사전 승인 runbook(`requires_approval = false`, rollback 필수, 서비스 범위)은 이력 0건·최근 VERIFIED에서 L3. 최근 실패·지문 불일치는 L2 | EXP-0020: 신규 S03 승인 요청 0·사람 개입 0, 최근 실패 L2·rollback 불변식 단위 테스트 |
| 2026-12-01 | 장기 시험 전 `make exp-preflight` 필수. 클라이언트 오류(4xx)는 장애 대상 제외(ERROR_RATIO 5xx만 집계) | EXP-0021: S01·S02 알림·호출 0, 점검이 모델 별칭 실패를 조기 확인 |
| 2026-12-01 | 게이트 기술은 측정된 미충족과 미측정을 구분. 검색 Recall@10은 미측정 → Top-10 조회·평가셋 선행 후 판단 | ADR-0016, EXP-0022: trace 누락 0·재구성 5.5 s·검색 23 s, 큐 2,000/s 유실 0. 분류 Recall을 검색 Recall로 인용한 초안 오류 정정 |
| 2026-12-02 | 검색 저장소 교체 보류. 전문 Recall@10 0.830·임베딩 0.836(후보 기준 0.882·0.888), 상위 50 96.2% → 순위 우선 | ADR-0017, EXP-0023, 외부 조사(하이브리드·교차부호화 재정렬) |
| 2026-12-02 | 범용 교차부호화 재정렬 부적합(대칭 문서 과제). RRF +0.021로 목표 미달 → 도메인 적응 순위 우선 | ADR-0018, EXP-0024, 외부 조사(융합 손실·과제 형태) |
| 2026-12-02 | 도메인 적응 학습도 RRF 대비 이득 0건, Elasticsearch BM25도 열세. Recall@10은 코호트(이력 밀도) 의존 → 소비 기능·코호트 평가 우선 | EXP-0025: eval RRF 0.953 vs train 0.824, ES 0.817 |
| 2026-12-02 | 이력 20+ 코호트에서도 RRF 0.925로 95% 미달. 코호트별 최적 방식 상이(5–19 전문, 20+ RRF) | EXP-0026: 546건 20+ 코호트, RRF @10 0.925 |
| 2026-12-02 | 검색 소비 CLI 추가(`search --text --k`), 680건 코퍼스 중앙값 0.35초 | EXP-0027 |
| 2026-12-02 | pgvector 채택: 짧은 질의 RRF 0.826(전문 0.761, +0.065), 지연 0.32~0.43초. 기본 전문, hybrid 옵션, 실패 시 자동 대체 | ADR-0019, EXP-0028 |
| 2026-12-02 | 10장애 연속 배치에서 조치 대상 6건 중 자동 4·호출 2, 사람 개입 0.20/장애, 오조치 0, S01·S02 Incident 0 | EXP-0029 |
| 2026-12-02 | 10k 검색: 전문 2.4초(긴 문서)·HNSW 16~27 ms·인덱스 39MB. CLI는 fulltext 0.77초·vector 0.46초·hybrid 1.06초(전문 비용 포함) → 대화형은 vector, 정확도 우선 hybrid | EXP-0030 |
| 2026-12-08 | 상용화 역량 로드맵: A 도구 정책 완료, B 대화 맥락 32,000자 예산 적용. C~F는 트리거 기반 | ADR-0028 |
| 2026-12-08 | 외부 프레임워크 재사용: AgentScope Apache-2.0 인터셉터 패턴만 이식, Dify·Open WebUI·Mastra 코드 복사 제외. 라이선스·출처 기록 | ADR-0027, NOTICE |
| 2026-12-08 | 실제 6단계 초과 2/2 유도, chat-api 201·FAILED·안내 문구 확인. 8개 계산 요구 사용 | EXP-0044 |
| 2026-12-08 | 단계 한도: 오케스트레이터 INCOMPLETE 계약 확인, chat-api 502→201 FAILED+AGENT_RUN_INCOMPLETE 수정. 도구 입력 오류 2/2 복구 | ADR-0026, EXP-0043 |
| 2026-12-08 | 산술 도구 선택 강제: calculator 외 도구 사전 차단, divide 3/3. 응답 18/18·도구 15/18, 불필요 호출·누락 잔존 | ADR-0025, EXP-0042 |
| 2026-12-08 | 리마인더 패턴 확장: 한국어 산술 3/3·시간 3/3·연도 오탐 0, 응답 18/18. 불필요/대체 도구 선택 2건 | EXP-0041 |
| 2026-12-08 | calculator 리마인더: 응답 15/15·기대 도구 13/15, two-step 1/3→3/3. 질의별 새 대화로 문맥 오염 제거 | ADR-0024, EXP-0040 |
| 2026-12-08 | 동일 도구 호출 재사용: Run 단위 캐시, 중복 2번째 실행 0회. 런타임 응답 10/10·기대 도구 9/10, 지연 우열 미판정 | ADR-0023, EXP-0039 |
| 2026-12-07 | OpenAI 다단계 도구: 응답 10/10·기대 도구 10/10, p50 2.2초. 시간 질의 도구 2회 중복 호출 | EXP-0038 |
| 2026-12-07 | OpenAI 도구 호출: calculator 391·current_time ISO 응답, trace 도구 span 확인 (폴백 비활성) | EXP-0037 |
| 2026-12-07 | 폴백 실동작·동시성: OpenAI 실패→로컬 1.38초(콜드)·0.04~0.06초, 동시 2·4·8 오류 0·RPS 2.3/4.0/6.9 | EXP-0036 |
| 2026-12-07 | 폴백 관측성: 성공 응답 `X-Provider`, health에 기본·폴백 노출, preflight 폴백 경고. 장애 시험은 폴백 비활성 절차 | ADR-0022 |
| 2026-12-07 | OpenAI 동시성 부하(4·8) 시도: Colima VM 중단으로 40건 전부 URLError, 측정 무효. 안정 호스트에서 재측정 필요 | 이슈 #193 |
| 2026-12-07 | OpenAI 기본·로컬 폴백: 5xx·timeout·연결 실패만 다음 후보, 4xx·장애 주입은 폴백 배제. 로컬 fault 비교는 사용자 지시로 중단 | ADR-0022 |
| 2026-12-07 | 제공자 비교(EXP-0035): 형식 준수 small OpenAI 1.000·로컬 0.875, large 동률. p50 로컬 108/130ms·OpenAI 908/675ms, p95 로컬 변동 큼 | ADR-0021 |
| 2026-12-07 | OpenAI 연결 확인: 별칭 2개·health UP·대화 COMPLETED·preflight PASS. 품질·지연 비교 미측정. `make exp-preflight`를 제공자 공통 점검으로 변경 | ADR-0021 |
| 2026-12-07 | 다중 LLM 제공자 경로: LLM_PROVIDERS·별칭 라우팅·키 헤더·제공자별 상한. 외부 제공자 품질·지연 미측정 | ADR-0021, docs/guides/llm-provider.md |
| 2026-12-07 | 제공자 지연 runbook 채택: 게이트웨이 17s+오케스트레이터 18s 다단계, 런타임 5초 갱신, 오류 신호만 확인. S06 15초 PAGE 0·MTTR 219.5초 | ADR-0020, EXP-0034 |
| 2026-12-07 | 제공자 지연 runbook 보류: 15초 지연 > 게이트웨이 11초·오케스트레이터 12초 사슬. 단일 파라미터 조치 실패·롤백 확인. 선행: 다단계 조치 + 오케스트레이터 상한 갱신 | EXP-0033 |
| 2026-12-07 | 근거 대기 60 vs 90초 A/B 2+2회: 모두 승인 경로·MTTR 유효, 차이 미관측. 60초 실패는 p18c 1건(상관 정착 64초). 90초는 꼬리 여유, 호출 지연 비용 발생 0건 | EXP-0032 |
| 2026-12-07 | 실행별 trace 백필: 165개 실행 추출(기존 102→267/285). 구간 밖 9개·시각 미기록 9개. 전역 회전 768MB는 보고서 재현 경로가 참조해 보존 | `experiments/tools/extract_run_traces.py` |
| 2026-12-07 | 인프라 승인 게이트: compose 서비스 인벤토리·이미지 해시·accepted ADR 검사(11개). 추가 도입 0건, Prometheus 보관 상한 1GB | docs/guides/infra-admission.md |
| 2026-12-02 | 승인 경로: 요청→승인 30.9초, MTTR 143.3초(해제 167초 전 확인). MTTR 유효성 가드(해제 이후·시작 이전·중복 Incident·장애 전 onset) 추가 | EXP-0031 |
| 2026-11-29 | 방향 전환: 장애 실험 연구 → AX 관점 운영 자동화(사람 개입 최소화), 장애 주입은 테스트베드 | ADR-0015, 사용자 결정 |
| 2026-11-29 | Phase 2 판정 방식 a7-v2 채택 (a4는 반복 묶음 혼합 확인용 보조 비교) | EXP-0008 갱신 절 |
| 2026-11-28 | Phase 1 완료 조건에서 담당자 검토 시간 제외 | 사용자 결정 (#96) |
| 2026-11-28 | Phase 2는 A7 규칙 기반부터, A4~A6 생략(근거 측정 예정). 2026-11-29 a4 비교 추가로 변경(ROADMAP Phase 2 계획 변경) | ROADMAP Phase 2, EXP-0006 지문 1개 |
| 2026-11-27 | trace 저장소 L0 Collector file exporter, Jaeger(L1)는 상향 조건 충족 시 | ADR-0005 |
| 2026-11-27 | ADR-0007~0010 accepted 확정 (구현·병합 완료) | 각 ADR 결정 승인 절 |
| 2026-11-27 | 명명 정리: `aiops.target.*` 패키지, `aiops.target.` 설정 접두사, SSM `/aiops/target/`, 모델 별칭 `aiops-chat-*`, `CANCELLED` 유지 | `docs/guides/naming-reference.md` 결정 적용 기록 |
| 2026-11-27 | `response_model`은 llm-provider `X-Upstream-Model` 헤더로 실제 모델 기록, 메시지 `OUTCOME_UNKNOWN` 추가, `finish_reason=length`는 `INCOMPLETE` | PR #75, ADR-0006·0008·0009 개정 |
| 2026-11-27 | S03 주입 메커니즘: usage-service 내부 커넥션 점유 스위치 `db.connection-hold` (TTL 필수), 획득 timeout은 HikariCP 기본 30s 유지 | ADR-0012 (PR #78) |
| 2026-11-27 | Java 계측: OTel Java agent + GenAI·SQS 수동 span, 지표는 Micrometer 유지 | ADR-0011 (PR #79) |
| 2026-11-27 | trace 저장 Jaeger(L1) 미도입 유지: L0(Collector file)로 P0-18 관계 확인 충족 | EXP-0006, ADR-0005 |

## 인계 메모 (최신순)

- 2026-12-08 — OpenAI 호환 SSE 스트리밍 추가, [DONE]까지 확인
- 2026-12-08 — OpenAI 호환 Chat Completions·모델 목록 추가, 외부 UI 연동 경로 확보
- 2026-12-08 — 대화 휴지통·복구 API/UI 추가
- 2026-12-08 — 대화 검색·페이지네이션·삭제 추가, 검색 1건·active 표시 확인
- 2026-12-08 — 대화 목록 API·UI 사이드바 추가, 30건 표시·이력 로드 확인
- 2026-12-08 — 요약 생성기·프롬프트 버전 저장 추가, L2 응답 `prompt_version=1` 확인
- 2026-12-08 — MCP 리소스 구독·해제 추가. 정적 문서라 변경 알림은 미구현
- 2026-12-08 — 채팅 UI 브라우저 스모크 통과(대화 생성·응답·COMPLETED)
- 2026-12-08 — L2 식별자 보존 2/20, L1 9/9. L2 기본값 전환 보류
- 2026-12-08 — L2 LLM 요약: OpenAI 호출 2,560 ms, 입력 98·출력 54 토큰. chat-api 기본값은 L1
- 2026-12-08 — 도구 선택 정책 후 OpenAI 12/12 준수·정확도 100%. p50 2336.3 ms
- 2026-12-08 — OpenAI 기준선: 정확도 12/12, 도구 준수 9/12, 호출 13. 실패는 two-step·time-then-year·no-tool 각 1회
- 2026-12-08 — 요약 TTL 90일·1시간 정리 추가
- 2026-12-08 — 최소 채팅 UI: `/index.html` 정적 자산, 기존 chat-api 계약만 사용
- 2026-12-08 — 대화 요약 영속화: `conversation_summary`(V3), through 메시지까지 재사용, 저장 실패는 응답 비차단
- 2026-12-08 — 요약 문장 선택 보강: 첫·마지막·숫자 문장 우선. 끝 사실 8/8(절단 0/8), 앞 사실 9/9 유지
- 2026-12-08 — 추출 요약 장기 사실 보존: 합성 표식 9/9(절단 0/9), 실제 의미 보존은 미측정
- 2026-12-08 — 대화 맥락 추출 요약 L1: 예산 초과 시 역할·앞부분 2,000자 보존. 의미 요약 품질은 미측정
- 2026-12-08 — MCP 프롬프트·리소스: prompts 2건, knowledge resources 6건, 공식 SDK read 통과
- 2026-12-08 — MCP 외부 서버 연결: 공식 SDK 참조 서버 툴 3개 발견·실행, 50요청/10 worker 오류 0
- 2026-12-08 — MCP 툴 노출·클라이언트: `/mcp` 서버, 외부 MCP 서버 툴 레지스트리 브리지. 실제 HTTP·공식 Python SDK probe 통과. 주기 재발견·number/boolean·배열·중첩 객체 스키마 적용. 실서비스 외부 연결은 후속
- 2026-12-08 — 역량 이식 4건: 맥락 문자 예산, 도구 전후 훅, 도구 수명주기 콜백, 궤적 채점기. 통합 채점 141요청 정확도 93.6%. 도구 준수는 기대 도구 오류로 미산출
- 2026-12-07 — 동시성 재측정 성공(2·4·8 오류 0). 폴백 실동작·지연 측정. 이전 무효 시도는 폐기
- 2026-12-07 — OpenAI 기본·로컬 폴백. 로컬 arm 중단, p28l3~l5는 중첩·기준값 오염으로 무효
- 2026-12-07 — OpenAI 이관 준비: 다중 제공자 설정·테스트·가이드. 키는 .env 전용, 실측은 env 수령 후
- 2026-12-07 — 제공자 지연 자동 조치: 17s/18s 다단계, PAGE 0·MTTR 219.5초. 잔여 Incident 2건·여유 1초 미만 한계
- 2026-12-07 — runbook 확장 1차: 제공자 15초 지연은 11초 상향으로 해소 불가, 오케스트레이터 12초 사슬. 선행 기능 필요. p22b 미선택·p22c 실패·롤백 정상
- 2026-12-07 — 근거 대기 A/B: 90초 2회·60초 2회 모두 승인 경로, 차이 미관측. p19c는 CLI 기본값 60초 실행. p19·p19b는 동시 실행 무효
- 2026-12-07 — trace 백필 165건, 남은 18건은 구간 밖 9개·시각 미기록 9개. 전역 회전 파일 삭제 보류(EXP-0022 재현 경로)
- 2026-12-07 — 인프라 승인 게이트: `infra/inventory.toml` + 검사. 현재 12개 서비스 통과, 외부 추가 0건
- 2026-12-02 — 승인 경로·가드(EXP-0031): S10 L2 승인 지연 30.9초, MTTR 143.3초, 잔여 L1 Incident 2건은 플래그 표시. p18/p18b/p18c는 가드로 무효 표시
- 2026-12-02 — 검색 10k 확장(EXP-0030): 전문 검색 p50 2,135 ms(10k 실제 문서), HNSW p50 5~16 ms·인덱스 39MB. 독립 난수 근사 Recall@10 1.000(ef=40). ef_search 유지, 대규모 hybrid 권장
- 2026-12-02 — 대규모 통합 배치(EXP-0029): 10장애 48분, S10·S03 자동 4건·S06 호출 2건, 사람 개입 0.20/장애, 오조치 0, S01·S02 Incident 0, 주입·SSM 원복 확인
- 2026-12-02 — 하이브리드 검색 도입(EXP-0028·ADR-0019): pgvector 이미지·V0014·`embed-documents`·`search --matcher hybrid`. 짧은 질의 RRF 0.826(+0.065), 지연 0.32~0.43초, 실패 시 전문 대체
- 2026-12-02 — 검색 소비 CLI(EXP-0027): `search --text --k`, 680건 코퍼스 중앙값 0.35초. 운영 경로 미연결(RRF·벡터), 실제 사용 과업 측정 대기
- 2026-12-02 — 검색 코호트 분해(EXP-0026): 이력 20+ 546건에서도 RRF 0.925로 95% 미달, 5–19는 전문 우위. 인프라 도입 근거 0건 유지
- 2026-12-02 — 도메인 적응·코호트 실험(EXP-0025): 학습 순위 RRF 동일(0.953 eval·0.809 train), ES BM25 0.817. 인프라 교체 근거 0건, 검색 소비 기능·코호트 평가로 전환
- 2026-12-02 — 검색 순위 실험(EXP-0024): RRF 0.851(전문 0.830 대비 +0.021), FlashRank 재정렬 0.752(악화). 대칭 문서 과제에 범용 교차부호화 부적합 → 도메인 적응 순위 다음 단계(ADR-0018)
- 2026-12-02 — 검색 Recall@10 측정(EXP-0023): 코퍼스 111회·680건, 전문 0.830·임베딩 0.836·후보 기준 0.882/0.888, 상위 50 96.2%. 순위 병목 → 재정렬 우선, pgvector·ES 교체 보류(ADR-0017)
- 2026-12-01 — 기술 게이트 재평가(ADR-0016·EXP-0022): 측정된 미충족(trace·큐·사가·부하)과 미측정(검색 Recall@10·네트워크 장애·채팅 처리량 상한) 구분. 초안의 분류 Recall 0.987 → 검색 Recall 오인 정정
- 2026-12-01 — Phase 15 완료(EXP-0021): `make exp-preflight`(스택·DB·Prometheus·모델) 추가, S01·S02에서 알림·Incident·호출 0. EXP-0020 SSM 원복 2건 정정
- 2026-12-01 — Phase 14 완료(EXP-0020): 사전 승인 runbook으로 신규 S03 L3(승인 요청 0), 반복 L3, 사람 개입 0, 오조치 0. 최근 실행 실패·정의 지문 불일치 L2, `reversible ⇒ rollback` 불변식
- 2026-12-01 — Phase 13 완료(EXP-0019): 자기 해소 지연(60초) 호출 0·VERIFIED(제거 65초 후 확인), 지속 지연(150초) 호출 1. 감시 DB 재연결. 조치 자동과 자기 해소 분리 집계
- 2026-12-01 — Phase 12 완료(EXP-0018): runbook 정의 지문 저장(V0013)·L3 지문 일치 조건. 회귀 S03 2회(신규 L2→반복 L3, MTTR 109.1·99.5 s, 오조치 0), 정의 변경 L2 회귀 단위 테스트
- 2026-12-01 — Phase 11 완료(EXP-0017): S03 2회 모두 포화 근거가 대표, 반복 S03 L3 자율(사람 0)·MTTR 122.6 s, 사람 개입 장애당 0.5회, 오조치 0. 시험 3회 중 2회 무효(준비 타임아웃·DB 복구) 기록
- 2026-12-01 — Phase 10 완료(EXP-0016): 설정 드리프트 복원 runbook(S10 2회 VERIFIED, MTTR 113.7·117.3 s), 서명별 runbook 이력 가드로 S03 반복 서명 L2 승인. 발견: S03 2회차 대표 원인이 잔여 llm-provider 지연으로 오분류(L1 호출), 전체 0.75/0.25·오분류 제외 0.67/0.33

- 2026-11-30 — Phase 9 완료(EXP-0015): 장애 3건 1회 실행. 사람 개입 장애당 0.67회(수동 기준 2회), 자동 처리율 0.33, MTTR 109.2·109.8 s, 오조치 0, 무장애 오탐 0, 기동 직후 과거 장애 재감지 재발 0. 자동 처리율 상한은 runbook이 덮지 않는 원인(S06)
- 2026-11-30 — Phase 8 완료(EXP-0014): 장애당 Incident 1건, S03 반복 서명 L3 자동 조치 사람 개입 0·MTTR 92 s, S06 오조치 0(사람 호출). 감시자 기동 직후 이미 끝난 과거 장애를 신규로 감지하던 결함 수정. runbook에서 `/admin/` 금지(guardrails)
- 2026-11-30 — Phase 7 완료(EXP-0013): 상시 감시로 사람 명령 0건 감지, MTTD 46.8 s, 사람 호출 3·자동 종료 7. JVM 서비스 메모리 상한 768m·힙 75%, 배치 전 VM 가용 메모리 확인
- 2026-11-29 — 방향 전환(ADR-0015): 목표 = 감지→분류→분석→검증→조치→학습 자동화, 1차 지표 = 장애당 사람 개입 횟수·자동 처리율·MTTD·원인 확정 시간·MTTR·잘못된 자동 조치 비율·사람 호출 정밀도(ROADMAP §방향). LLM 작업 축소, 규칙 기반 자동화 우선
- 2026-11-29 — Phase 6 완료(EXP-0012): 조사 전략 재사용으로 학습한 원인 도구 호출 4.0 → 1.7, 학습하지 않은 원인 전이 0건. 지식 승인은 자동 승인으로 대체(사람 검토 0건)
- 2026-11-29 — Phase 5 완료(EXP-0011): PostgreSQL 큐 E2 유실 0·그룹당 분석 1회, E1 500/s부터 유실. Kafka·Redis 상향 조건 미충족
