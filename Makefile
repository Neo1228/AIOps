# AIOps 품질 게이트
# 게이트 목록·추가 절차·오탐 처리: docs/guides/quality-gates.md
# GNU Make 3.81(macOS 기본) ~ 4.x 공용. 저장소 루트에서 실행
SHELL := /bin/bash
.DEFAULT_GOAL := help

# ── 도구 버전(이 블록에서만 고정) ─────────────────────────────────────────
# Python 프로젝트의 ruff·pytest 버전은 각 프로젝트 uv.lock 기준
RUFF_VERSION          := 0.17.6
SHELLCHECK_PY_VERSION := 0.11.0.1
YAMLLINT_VERSION      := 1.38.0
MARKDOWNLINT_VERSION  := 0.24.2
REDOCLY_VERSION       := 2.84.0
HADOLINT_VERSION      := v2.15.1

# ── 경로·명령 ────────────────────────────────────────────────────────────
TARGET_SYSTEM := target-system
COMPOSE       := docker compose -f infra/compose.yaml
GRADLE        := cd $(TARGET_SYSTEM) && ./gradlew --console=plain -q
UVX_RUFF      := uvx ruff@$(RUFF_VERSION)
BUNX          := bunx --bun
KNS           := python3 tools/korean-noun-style/check.py
HASH          := \#
KNS_ALLOW     := $(shell sed -e 's/$(HASH).*//' -e 's/[[:space:]]//g' -e '/^$$/d' tools/korean-noun-style/allow.txt 2>/dev/null | paste -sd, -)
KNS_FLAGS     := $(if $(KNS_ALLOW),--allow $(KNS_ALLOW))
# 로컬 설치본 우선, 없으면 고정 버전
SHELLCHECK    := $(or $(shell command -v shellcheck 2>/dev/null),uvx --from shellcheck-py==$(SHELLCHECK_PY_VERSION) shellcheck)

# ── 대상 파일 선택 ───────────────────────────────────────────────────────
# 저장소 파일 목록: git 작업 트리면 추적 + 미추적(.gitignore 제외), 아니면 find(빌드·캐시 제외)
LIST_FILES = { if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then \
	  git ls-files --cached --others --exclude-standard; \
	else \
	  find . \( -name .git -o -name .venv -o -name node_modules -o -name build -o -name .gradle \
	    -o -name .pytest_cache -o -name .ruff_cache -o -name __pycache__ -o -path ./experiments/runs \) -prune \
	    -o -type f -print | sed 's|^\./||'; \
	fi; } | sort -u | while IFS= read -r f; do [ -f "$$f" ] && printf '%s\n' "$$f"; done
# STAGED=1: 스테이징 파일만 / FILES="a b": 그 목록만 / 둘 다 없음: 저장소 전체
SOURCE_FILES = if [ -n "$(STAGED)" ]; then git diff --cached --name-only --diff-filter=ACMR; \
	elif [ -n "$(strip $(FILES))" ]; then printf '%s\n' $(FILES); else $(LIST_FILES); fi
# $(call files,<포함 ERE>[,<제외 ERE>]): 저장소 전체에서 선택
files = { { $(LIST_FILES); } | grep -E '$(1)' | grep -Ev '$(if $(2),$(2),^$$)' || true; }
# $(call pick,<포함 ERE>[,<제외 ERE>]): STAGED·FILES 반영 선택
pick = { { $(SOURCE_FILES); } | grep -E '$(1)' | grep -Ev '$(if $(2),$(2),^$$)' || true; }
# pyproject.toml 프로젝트 디렉터리
PY_PROJECTS = $(call files,$(PYPROJECT_RE)) | sed -e 's|/[^/]*$$||' -e 's|^pyproject\.toml$$|.|'
# pytest `integration` 마커를 선언한 pyproject.toml 프로젝트 디렉터리
PY_INTEGRATION_PROJECTS = for d in $$($(PY_PROJECTS)); do \
	  grep -Eq '^[[:space:]]*"integration:' "$$d/pyproject.toml" && printf '%s\n' "$$d"; done; true
# 어느 pyproject.toml 프로젝트에도 속하지 않는 Python 파일(루트 ruff.toml 적용)
LOOSE_PY = projs=$$($(PY_PROJECTS) | tr '\n' ' '); $(call files,\.py$$) | awk -v p="$$projs" \
	'BEGIN { n = split(p, a, " ") } { for (i = 1; i <= n; i++) if (a[i] == "." || index($$0, a[i] "/") == 1) next; print }'
# $(call no_docker,<게이트>): 경고 후 건너뜀. CI 재도입 시 실패로 전환(docs/guides/quality-gates.md CI 절)
no_docker = echo "  SKIP: docker 미설치 — $(1) 미실행"

DOC_RE        := ^(AGENTS|README)\.md$$|^(docs|\.omp|contracts|infra|experiments|evaluation|intelligence|target-system|tools)/.*\.md$$
DOC_EXCL_RE   := ^docs/PROJECT\.md$$
MD_RE         := \.md$$
SHELL_RE      := \.sh$$|^\.githooks/[^/]+$$
YAML_RE       := \.ya?ml$$
PYPROJECT_RE  := (^|/)pyproject\.toml$$
OPENAPI_RE    := ^contracts/http/[^/]+\.openapi\.ya?ml$$
DOCKERFILE_RE := (^|/)Dockerfile(\.[A-Za-z0-9_-]+)?$$|\.Dockerfile$$

.PHONY: help check lint test fmt pre-commit hooks git-identity approve-spec up down logs \
	lint-guardrails lint-java lint-py lint-shell lint-yaml lint-md lint-docs lint-openapi lint-docker \
	test-guardrails test-java test-py test-integration llm-up llm-down llm-status exp-load exp-run exp-preflight exp-mcp-catalog trace-query trace-search tempo-smoke redis-smoke log-query loki-smoke alert-smoke alloy-smoke pg-stat pg-smoke pg-backup-key pg-backup pg-restore-check pg-backup-status backup-now backup-restore-check backup-usage evidence-capture loki-alert-smoke exp-summary eval eval-changes eval-investigations eval-knowledge intel intel-db kpi kpi kpi

##@ 종합

help: ## 명령 목록
	@awk 'BEGIN { FS = ":.*## " } \
	  /^##@ / { printf "\n%s\n", substr($$0, 5); next } \
	  /^[a-zA-Z_-]+:.*## / { printf "  %-16s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
	@echo
	@echo "  변수: STAGED=1(스테이징 파일만), FILES=\"a.md b.sh\"(지정 파일만) — lint-docs·lint-shell·lint-md 적용"

check: lint test ## 전체 검사(lint + test). 완료 조건
	@echo "check: OK"

lint: lint-guardrails lint-java lint-py lint-shell lint-yaml lint-md lint-docs lint-openapi lint-docker ## 모든 lint-* (실패 전체 보기: make -k lint)

test: test-guardrails test-java test-py ## 모든 test-*

fmt: ## 자동 정렬(Spotless + ruff format)
	@echo "==> fmt: Spotless(spotlessApply) — $(TARGET_SYSTEM)"
	@$(GRADLE) spotlessApply
	@set -e; for dir in $$($(PY_PROJECTS)); do \
	  echo "==> fmt: ruff format(uv.lock 버전) — $$dir"; \
	  (cd "$$dir" && uv run --locked ruff format .); \
	done
	@py=$$($(LOOSE_PY)); \
	echo "==> fmt: ruff format $(RUFF_VERSION) — pyproject.toml 밖 Python $$(echo $$py | wc -w | tr -d ' ')개(ruff.toml)"; \
	[ -z "$$py" ] || $(UVX_RUFF) format --force-exclude $$py

pre-commit: ## 커밋 전 빠른 검사(.githooks/pre-commit에서 호출)
	@if [ -x tools/git-identity.sh ]; then echo "==> git-identity: 커밋 작성자 확인"; tools/git-identity.sh check; fi
	@$(MAKE) --no-print-directory lint-guardrails
	@$(MAKE) --no-print-directory lint-docs lint-shell STAGED=1

##@ 정적 검사

lint-guardrails: ## 규칙 검사(AGENTS.md R2 R4 R7)
	@echo "==> lint-guardrails: python3 tools/guardrails/guardrails.py"
	@python3 tools/guardrails/guardrails.py

lint-java: ## Java 형식(Spotless, palantir-java-format)
	@echo "==> lint-java: Spotless spotlessCheck — $(TARGET_SYSTEM)/**"
	@$(GRADLE) spotlessCheck

lint-py: ## Python 린트·형식(ruff). pyproject.toml 프로젝트 자동 탐색
	@rc=0; for dir in $$($(PY_PROJECTS)); do \
	  echo "==> lint-py: ruff check + format --check(uv.lock 버전) — $$dir"; \
	  (cd "$$dir" && uv run --locked ruff check . && uv run --locked ruff format --check .) || rc=1; \
	done; \
	py=$$($(LOOSE_PY)); \
	echo "==> lint-py: ruff $(RUFF_VERSION) check + format --check — pyproject.toml 밖 Python $$(echo $$py | wc -w | tr -d ' ')개(ruff.toml)"; \
	if [ -n "$$py" ]; then \
	  { $(UVX_RUFF) check --force-exclude $$py && $(UVX_RUFF) format --check --force-exclude $$py; } || rc=1; \
	fi; \
	exit $$rc

lint-shell: ## 셸 스크립트(shellcheck): *.sh, .githooks/*
	@files=$$($(call pick,$(SHELL_RE))); \
	echo "==> lint-shell: shellcheck($(SHELLCHECK)) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	[ -z "$$files" ] || $(SHELLCHECK) $$files

lint-yaml: ## YAML(yamllint, .yamllint.yaml)
	@files=$$($(call files,$(YAML_RE))); \
	echo "==> lint-yaml: yamllint $(YAMLLINT_VERSION) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	[ -z "$$files" ] || uvx yamllint@$(YAMLLINT_VERSION) -c .yamllint.yaml $$files

lint-md: ## Markdown 구조(markdownlint-cli2, .markdownlint-cli2.yaml)
	@files=$$($(call pick,$(MD_RE))); \
	echo "==> lint-md: markdownlint-cli2 $(MARKDOWNLINT_VERSION) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	[ -z "$$files" ] || $(BUNX) markdownlint-cli2@$(MARKDOWNLINT_VERSION) $$files

lint-docs: ## 한국어 문서 문체(korean-noun-style). docs/PROJECT.md 제외
	@files=$$($(call pick,$(DOC_RE),$(DOC_EXCL_RE))); \
	echo "==> lint-docs: korean-noun-style(tools/korean-noun-style) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	[ -z "$$files" ] || $(KNS) $(KNS_FLAGS) $$files

lint-openapi: ## HTTP 계약(Redocly CLI, redocly.yaml): contracts/http/*.openapi.yaml
	@files=$$($(call files,$(OPENAPI_RE))); \
	echo "==> lint-openapi: @redocly/cli $(REDOCLY_VERSION) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	[ -z "$$files" ] || REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_UPDATE_NOTICE=true \
	  $(BUNX) @redocly/cli@$(REDOCLY_VERSION) lint --config redocly.yaml $$files

lint-docker: ## Dockerfile(hadolint, .hadolint.yaml)
	@files=$$($(call files,$(DOCKERFILE_RE))); \
	echo "==> lint-docker: hadolint $(HADOLINT_VERSION) — $$(echo $$files | wc -w | tr -d ' ')개"; \
	if [ -z "$$files" ]; then exit 0; \
	elif command -v hadolint >/dev/null 2>&1; then hadolint --config .hadolint.yaml $$files; \
	elif docker info >/dev/null 2>&1; then \
	  docker run --rm -v "$$PWD:/work:ro" -w /work hadolint/hadolint:$(HADOLINT_VERSION) \
	    hadolint --config .hadolint.yaml $$files; \
	else $(call no_docker,lint-docker); fi


##@ 테스트

test-guardrails: ## 규칙 검사기 자체 테스트
	@echo "==> test-guardrails: unittest — tools/guardrails"
	@python3 -m unittest discover -s tools/guardrails -q

test-java: ## Gradle 전체 테스트(ArchUnit 포함)
	@echo "==> test-java: gradlew test — $(TARGET_SYSTEM)"
	@$(GRADLE) test

test-py: ## Python 테스트(pytest). tests/가 있는 pyproject.toml 프로젝트 자동 탐색
	@rc=0; for dir in $$($(PY_PROJECTS)); do \
	  if [ ! -d "$$dir/tests" ]; then echo "==> test-py: tests/ 부재 — $$dir 생략"; continue; fi; \
	  echo "==> test-py: pytest(uv.lock 버전) — $$dir"; \
	  (cd "$$dir" && uv run --locked pytest -q) || rc=1; \
	done; exit $$rc

test-integration: ## DB 통합 테스트. Java: Gradle integrationTest(Compose postgres), Python: pytest -m integration(Compose intelligence-db). 선행 make up, make check 제외
	@echo "==> test-integration: gradlew integrationTest — $(TARGET_SYSTEM) (Compose postgres localhost:5432 필요)"
	@$(GRADLE) integrationTest
	@dirs=$$($(PY_INTEGRATION_PROJECTS)); \
	if [ -z "$$dirs" ]; then echo "  실패: integration 마커 선언 pyproject.toml 프로젝트 0개" >&2; exit 1; fi; \
	rc=0; for dir in $$dirs; do \
	  echo "==> test-integration: pytest -m integration(uv.lock 버전) — $$dir (Compose intelligence-db localhost:5433 필요, 미연결 시 실패)"; \
	  (cd "$$dir" && uv run --locked pytest -q -m integration) || rc=1; \
	done; exit $$rc

##@ 로컬 환경

up: ## 로컬 실험 환경 시작(infra/compose.yaml). 주 작업 사본 한정(추가 git worktree는 ALLOW_WORKTREE_UP=1)
	@# bind mount(infra/otel/output 등)가 실행한 사본 경로에 고정 → worktree 삭제 시 Collector trace 유실 (r-20261128-ef77 외 3회)
	@if [ "$$(git rev-parse --git-common-dir)" != "$$(git rev-parse --git-dir)" ] && [ -z "$(ALLOW_WORKTREE_UP)" ]; then \
	  echo "실패: 추가 git worktree에서 make up 금지 — bind mount가 이 사본 경로에 고정, 사본 삭제 시 trace 유실. 주 작업 사본에서 실행 또는 ALLOW_WORKTREE_UP=1" >&2; exit 2; fi
	$(COMPOSE) up -d --build --wait
	@# cAdvisor name 라벨 확인 (ADR-0074): 재기동(docker restart) 우회 제거. aiops-* 이름이 노출될 때까지 최대 60초 대기, 실패 시 경고
	@ok=0; for i in $$(seq 1 12); do \
	  if curl -s -m 4 http://127.0.0.1:12345/api/v0/component/prometheus.exporter.cadvisor.docker/metrics | grep -q '^container_memory_working_set_bytes{.*name="aiops-'; then ok=1; break; fi; sleep 5; done; \
	  if [ $$ok -ne 1 ]; then echo "경고: cAdvisor name 라벨에 aiops-* 없음 — docs/decisions/0074-host-capacity-and-cadvisor-labels.md 점검 (알림 CadvisorContainerSeriesMissing)" >&2; fi

down: ## 로컬 실험 환경 종료(볼륨 유지)
	$(COMPOSE) down

logs: ## 로컬 실험 환경 로그
	$(COMPOSE) logs -f --tail=100

llm-up: ## 호스트 Ollama 기동(포트 11435, 실험 시에만, ADR-0003)
	@tools/ollama.sh start

llm-down: ## 호스트 Ollama 종료
	@tools/ollama.sh stop

llm-status: ## 호스트 Ollama 상태와 필요 모델 확인
	@tools/ollama.sh status

##@ 실험 (선행: make up, LLM 호출 시 make llm-up. make check 제외)

EXP := uv run --project experiments --locked python -m aiops_experiments

exp-load: ## 고정 RPS 부하 단독 실행(주입 없음). RPS=1 DURATION=60 SEED=42
	$(EXP).loadgen --rps $(or $(RPS),1) --duration $(or $(DURATION),60) --seed $(or $(SEED),42)

exp-run: ## 실험 1회(baseline→inject→hold→remove→recover). SCENARIO=<toml> [PHASE_SECONDS= RPS=]
	@test -n "$(SCENARIO)" || { echo "SCENARIO 필요: make exp-run SCENARIO=evaluation/scenarios/<파일>.toml" >&2; exit 2; }
	$(EXP).runner --scenario $(SCENARIO) $(if $(PHASE_SECONDS),--phase-seconds $(PHASE_SECONDS)) $(if $(RPS),--rps $(RPS))

trace-query: ## Tempo trace 조회. TRACE_ID=… [TEMPO_URL=…]
	@test -n "$(TRACE_ID)" || { echo "TRACE_ID 필요" >&2; exit 2; }
	uv run --project experiments python experiments/tools/tempo_trace.py $(TRACE_ID) $(if $(TEMPO_URL),--tempo-url $(TEMPO_URL))

log-query: ## Loki 로그 조회. QUERY='{service="…"}' [MINUTES=60] [LIMIT=100]
	@test -n "$(QUERY)" || { echo "QUERY 필요" >&2; exit 2; }
	uv run --project experiments python experiments/tools/loki_query.py --query '$(QUERY)' $(if $(MINUTES),--minutes $(MINUTES)) $(if $(LIMIT),--limit $(LIMIT))

loki-alert-smoke: ## Loki ruler 로그 알림 스모크 (Loki·Alertmanager·sink 필요)
	uv run --project experiments python experiments/tools/loki_alert_smoke.py

evidence-capture: ## 인프라 증거 캡처. TRACE_ID=... FROM=<epoch_ms> TO=<epoch_ms> [INTERVAL=1m] [OUT=...]
	@test -n "$(TRACE_ID)" || { echo "TRACE_ID 필요" >&2; exit 2; }
	@test -n "$(FROM)" && test -n "$(TO)" || { echo "FROM·TO(epoch ms) 필요" >&2; exit 2; }
	uv run --project experiments python experiments/tools/infra_evidence.py --trace-id $(TRACE_ID) --from $(FROM) --to $(TO) $(if $(INTERVAL),--interval $(INTERVAL),) --out $(or $(OUT),evidence)

pg-backup-key: ## age 백업 키 생성·공개 키 출력 (~/.aiops/age.key)
	mkdir -p $(HOME)/.aiops
	docker run --rm -v $(HOME)/.aiops:/keys alpine:3.22 sh -c 'apk add --no-cache age >/dev/null; test -f /keys/age.key || age-keygen -o /keys/age.key; grep "public key" /keys/age.key'

pg-backup: ## PostgreSQL 논리 백업 1회 (postgres-backup 컨테이너)
	docker compose -f infra/compose.yaml run --rm --entrypoint /scripts/backup.sh postgres-backup

pg-backup-status: ## PostgreSQL 백업 상태 exporter 지표
	curl -s http://127.0.0.1:19188/metrics

pg-restore-check: ## 최신 PostgreSQL 백업 복원 검증 [DB=chat]
	docker compose -f infra/compose.yaml run --rm --entrypoint /scripts/restore-check.sh -e RESTORE_CHECK_DB=$(or $(DB),chat) postgres-backup

AIOPS_BACKUP_DIR ?= $(HOME)/.local/state/aiops/backups

backup-now: ## 암호화 논리 백업 1회(postgres + intelligence-db) → 호스트 디렉터리 [AIOPS_BACKUP_DIR=~/.local/state/aiops/backups]
	mkdir -p -m 700 $(AIOPS_BACKUP_DIR)
	AIOPS_BACKUP_DIR=$(AIOPS_BACKUP_DIR) $(COMPOSE) run --rm --entrypoint /scripts/backup.sh postgres-backup
	AIOPS_BACKUP_DIR=$(AIOPS_BACKUP_DIR) $(COMPOSE) run --rm --entrypoint /scripts/backup.sh intelligence-db-backup
	@echo "==> 호스트 백업 파일: $(AIOPS_BACKUP_DIR)"; for set in postgres intelligence-db; do latest=$$(ls -1d $(AIOPS_BACKUP_DIR)/$$set/2* | tail -1); ls -l $$latest; done

backup-usage: ## 백업 사용량 보고(읽기 전용, 삭제 0건)와 수동 승인용 정리 후보 목록 [AIOPS_BACKUP_DIR=…] [KEEP=28 set별 최신 보존 수]
	BACKUP_KEEP_NEWEST=$(or $(KEEP),28) infra/postgres/backup/usage-report.sh $(AIOPS_BACKUP_DIR)

backup-restore-check: ## 호스트 디렉터리의 최신 백업을 임시 DB로 복원해 table·행 수 비교(postgres·intelligence-db). 실제 DB 덮어쓰기 0건 [STRICT=1: 행 수 불일치도 실패]
	@test -d $(AIOPS_BACKUP_DIR) || { echo "백업 디렉터리 없음: $(AIOPS_BACKUP_DIR)" >&2; exit 2; }
	AIOPS_BACKUP_DIR=$(AIOPS_BACKUP_DIR) $(COMPOSE) run --rm --entrypoint /scripts/restore-check.sh -e RESTORE_CHECK_ROWS_STRICT=$(or $(STRICT),0) postgres-backup
	AIOPS_BACKUP_DIR=$(AIOPS_BACKUP_DIR) $(COMPOSE) run --rm --entrypoint /scripts/restore-check.sh -e RESTORE_CHECK_ROWS_STRICT=$(or $(STRICT),0) intelligence-db-backup

pg-smoke: ## PostgreSQL exporter 스모크 (exporter·Prometheus 필요)
	uv run --project experiments python experiments/tools/postgres_smoke.py

pg-stat: ## PostgreSQL 상위 쿼리(pg_stat_statements). [LIMIT=10]
	LIMIT=$(or $(LIMIT),10) infra/postgres/slow-queries.sh

alloy-smoke: ## Alloy 로그 수집 스모크 (Alloy·Loki·tool-runtime 필요)
	uv run --project experiments python experiments/tools/alloy_smoke.py

alert-smoke: ## Alertmanager webhook 스모크 (Alertmanager·sink 필요)
	uv run --project experiments python experiments/tools/alertmanager_smoke.py

loki-smoke: ## Loki 수집·조회 스모크 (Loki 필요)
	uv run --project experiments python experiments/tools/loki_smoke.py

redis-smoke: ## Redis 멱등 스모크 (tool-runtime·Redis 필요)
	uv run --project experiments python experiments/tools/redis_idempotency_smoke.py

tempo-smoke: ## Tempo 수신·조회 스모크 (Collector·Tempo 필요)
	uv run --project experiments python experiments/tools/tempo_smoke.py

trace-search: ## Tempo trace 검색. [SERVICE=…] [START=…] [END=…] [LIMIT=20] [TEMPO_URL=…]
	uv run --project experiments python experiments/tools/tempo_search.py $(if $(SERVICE),--service $(SERVICE)) $(if $(START),--start $(START)) $(if $(END),--end $(END)) $(if $(LIMIT),--limit $(LIMIT)) $(if $(TEMPO_URL),--tempo-url $(TEMPO_URL))

exp-mcp-catalog: ## 외부 MCP 카탈로그 툴 발견·호출 스모크(스택 필요). TOOL_RUNTIME_URL=… MCP_TOOL_NAME=…
	python3 experiments/tools/mcp_catalog_smoke.py

exp-preflight: ## 시험 사전 점검(스택·DB·Prometheus·Ollama). 실패 시 종료 코드 1
	uv run --project intelligence python experiments/tools/preflight.py $(ARGS)

exp-summary: ## 실행 결과 요약(단계별 성공률·오류·지연, 회복 시간, 원인 span 집계: 실행별 traces.jsonl.gz 우선, 없으면 TRACES=infra/otel/output/traces.jsonl). RUNS="r-… r-…"
	@test -n "$(RUNS)" || { echo "RUNS 필요: make exp-summary RUNS=\"r-YYYYMMDD-xxxx …\"" >&2; exit 2; }
	$(EXP).analysis $(RUNS) $(if $(TRACES),--traces $(TRACES))

eval: ## 평가기 실행(판정 JSONL과 정답 비교). JUDGMENTS=<jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
	@test -n "$(JUDGMENTS)" || { echo "JUDGMENTS 필요: make eval JUDGMENTS=/tmp/judgments-a2.jsonl SPLIT=eval" >&2; exit 2; }
	@case "$(or $(SPLIT),all)" in all|train|eval) ;; *) echo "SPLIT은 all|train|eval: $(SPLIT)" >&2; exit 2;; esac
	uv run --project evaluation --locked python -m aiops_evaluation --judgments $(JUDGMENTS) --split $(or $(SPLIT),all) $(if $(OUT),--out $(OUT))

eval-changes: ## 변경 추적 평가(변경 후보 순위 JSONL과 정답 원인 변경 비교, Top-1·Top-3). RANKINGS=<jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
	@test -n "$(RANKINGS)" || { echo "RANKINGS 필요: make eval-changes RANKINGS=/tmp/rankings-b1.jsonl SPLIT=train" >&2; exit 2; }
	@case "$(or $(SPLIT),all)" in all|train|eval) ;; *) echo "SPLIT은 all|train|eval: $(SPLIT)" >&2; exit 2;; esac
	uv run --project evaluation --locked python -m aiops_evaluation --change-rankings $(RANKINGS) --split $(or $(SPLIT),all) $(if $(OUT),--out $(OUT))

eval-investigations: ## Investigation 평가(결과 JSONL과 정답 원인 서비스 비교: 정확도, 잘못된 확정·공개·보류 비율, 복구, 토큰). INVESTIGATIONS=<jsonl> SPLIT=all|train|eval [OUT=<보고.json>]
	@test -n "$(INVESTIGATIONS)" || { echo "INVESTIGATIONS 필요: make eval-investigations INVESTIGATIONS=/tmp/investigations.jsonl SPLIT=train" >&2; exit 2; }
	@case "$(or $(SPLIT),all)" in all|train|eval) ;; *) echo "SPLIT은 all|train|eval: $(SPLIT)" >&2; exit 2;; esac
	uv run --project evaluation --locked python -m aiops_evaluation --investigations $(INVESTIGATIONS) --split $(or $(SPLIT),all) $(if $(OUT),--out $(OUT))

eval-knowledge: ## 지식 자동 검토, 사람 검토 대체(지식 후보 JSONL의 학습 분리 출처만 정답 대조 → 승인·기각 결정 JSONL). KNOWLEDGE=<jsonl> DECISIONS=<jsonl> [OUT=<보고.json>]
	@test -n "$(KNOWLEDGE)" -a -n "$(DECISIONS)" || { echo "KNOWLEDGE·DECISIONS 필요: make eval-knowledge KNOWLEDGE=/tmp/knowledge.jsonl DECISIONS=/tmp/knowledge-decisions.jsonl" >&2; exit 2; }
	uv run --project evaluation --locked python -m aiops_evaluation --knowledge-candidates $(KNOWLEDGE) --decisions-out $(DECISIONS) $(if $(OUT),--out $(OUT))

##@ Incident Intelligence (선행: make up 또는 make intel-db. 대상 postgres와 별도 DB localhost:5433. make check 제외)

INTEL := uv run --project intelligence --locked python -m incident_intelligence

kpi: ## 자동화 KPI (최근 DAYS일, 기본 30, SCHEMA=실험 스키마·SCHEMAS=여러 개·ALL=1)
	uv run --project intelligence --locked python -m incident_intelligence automation-kpi --days $(or $(DAYS),30) $(if $(SCHEMA),--schema $(SCHEMA),) $(foreach s,$(SCHEMAS),--schema $(s)) $(if $(ALL),--all-experiments,)

intel: ## 분석 CLI 실행. ARGS="ingest --runs-dir experiments/runs --run-id r-…" | "classify --method a2" | "export --method a2 --out …"
	@test -n "$(ARGS)" || { echo "ARGS 필요: make intel ARGS=\"classify --method a2\"" >&2; exit 2; }
	$(INTEL) $(ARGS)

intel-db: ## 분석 DB(intelligence-db)만 기동. 대상 시스템 미기동 상태의 분석·Python 통합 테스트용(bind mount 없음 → 추가 git worktree 허용)
	$(COMPOSE) up -d --wait intelligence-db

##@ 저장소 설정

hooks: ## git 훅 경로 설정(.githooks)
	git config core.hooksPath .githooks
	@echo "훅 경로: .githooks"

git-identity: ## 이 저장소의 커밋 작성자 설정
	tools/git-identity.sh configure

approve-spec: ## (사용자 전용) docs/PROJECT.md 변경 승인
	@python3 tools/guardrails/guardrails.py --approve-spec
