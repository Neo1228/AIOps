-- 알림 수신·그룹 작업 큐·그룹 분석 (P5-01~P5-04, PROJECT.md §10, §15)
-- 알림 멱등 키 = 발신 측 알림 ID(alert_key), 그룹 키 = a2 지문 + 시간 창 (정답 미사용)
-- 그룹 작업 상태 머신: PENDING → RUNNING → DONE | PENDING(재시도·후속 알림) | DEAD(시도 상한, DLQ)
--                      RUNNING(lease 만료) → RUNNING(다른 Worker 재획득), DEAD → PENDING(reprocess-dlq)

CREATE TABLE alert (
    alert_key     text PRIMARY KEY,
    group_key     text NOT NULL,
    event_id      uuid NOT NULL REFERENCES event (event_id),
    -- 수신 시점 a2 지문 (그룹 키 구성 요소)
    fingerprint   text NOT NULL,
    occurred_at   timestamptz NOT NULL,
    -- 발신 측 최초 전송 시각 (재전송에도 동일, 처리 지연 측정)
    first_sent_at timestamptz,
    received_at   timestamptz NOT NULL
);

CREATE INDEX alert_group_idx ON alert (group_key);

CREATE TABLE alert_group_job (
    group_key        text PRIMARY KEY,
    status           text NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'DONE', 'DEAD')),
    -- 수신 알림 수(중복 제외)와 분석 반영 알림 수. alert_count > judged_count = 미처리 적체
    alert_count      integer NOT NULL CHECK (alert_count >= 1),
    judged_count     integer NOT NULL DEFAULT 0 CHECK (judged_count >= 0),
    -- 현재 처리 단위의 시도 수 (성공 시 0)
    attempt          integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    available_at     timestamptz NOT NULL,
    lease_owner      text,
    lease_expires_at timestamptz,
    last_error       text,
    created_at       timestamptz NOT NULL,
    updated_at       timestamptz NOT NULL,
    CONSTRAINT alert_group_job_lease CHECK (
        (status = 'RUNNING') = (lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
    )
);

-- 획득 대상: PENDING(available_at 도래), RUNNING(lease 만료)
CREATE INDEX alert_group_job_pending_idx ON alert_group_job (available_at) WHERE status = 'PENDING';
CREATE INDEX alert_group_job_running_idx ON alert_group_job (lease_expires_at) WHERE status = 'RUNNING';

-- 분석 1회 기록. mode SYNC(E1, 알림마다 동기 분석) | QUEUE(E2, 그룹 작업)
-- kind FULL(그룹 전체 분석) | ATTACH(분석 완료 그룹의 후속 알림만 반영)
CREATE TABLE alert_analysis (
    analysis_id       uuid PRIMARY KEY,
    group_key         text NOT NULL,
    mode              text NOT NULL CHECK (mode IN ('SYNC', 'QUEUE')),
    kind              text NOT NULL CHECK (kind IN ('FULL', 'ATTACH')),
    trigger_alert_key text,
    worker            text,
    attempt           integer NOT NULL CHECK (attempt >= 1),
    member_count      integer NOT NULL CHECK (member_count >= 0),
    judged_count      integer NOT NULL CHECK (judged_count >= 0),
    primary_candidate text,
    processing_ms     double precision NOT NULL CHECK (processing_ms >= 0),
    started_at        timestamptz NOT NULL,
    finished_at       timestamptz NOT NULL
);

-- E2 그룹당 전체 분석 1회 (중복 분석 DB 차단)
CREATE UNIQUE INDEX alert_analysis_queue_full_unique ON alert_analysis (group_key) WHERE mode = 'QUEUE' AND kind = 'FULL';
CREATE INDEX alert_analysis_group_idx ON alert_analysis (group_key);

-- a7 지문 Incident (알림 경로). 같은 그룹·지문 1건
CREATE TABLE alert_incident (
    incident_id uuid PRIMARY KEY,
    group_key   text NOT NULL,
    fingerprint text NOT NULL,
    analysis_id uuid NOT NULL REFERENCES alert_analysis (analysis_id),
    detected_at timestamptz NOT NULL,
    repeat_of   uuid REFERENCES alert_incident (incident_id),
    CONSTRAINT alert_incident_group_fingerprint_unique UNIQUE (group_key, fingerprint)
);

CREATE INDEX alert_incident_fingerprint_idx ON alert_incident USING hash (fingerprint);

-- 알림 1건의 판정 1건 (분석 결과 중복 저장 DB 차단)
CREATE TABLE alert_judgment (
    alert_key   text PRIMARY KEY REFERENCES alert (alert_key),
    analysis_id uuid NOT NULL REFERENCES alert_analysis (analysis_id),
    fingerprint text NOT NULL,
    decision    text NOT NULL CHECK (decision IN ('NEW', 'REPEAT', 'ATTACHED', 'IGNORED', 'DEFERRED')),
    incident_id uuid REFERENCES alert_incident (incident_id),
    root_cause  text,
    judged_at   timestamptz NOT NULL,
    CONSTRAINT alert_judgment_incident CHECK ((decision IN ('IGNORED', 'DEFERRED')) = (incident_id IS NULL))
);

CREATE INDEX alert_judgment_analysis_idx ON alert_judgment (analysis_id);

-- DLQ: 시도 상한 초과 그룹 작업. reprocessed_at = reprocess-dlq 재투입 시각
CREATE TABLE alert_dead_letter (
    id             bigserial PRIMARY KEY,
    group_key      text NOT NULL REFERENCES alert_group_job (group_key),
    attempt        integer NOT NULL CHECK (attempt >= 1),
    last_error     text NOT NULL,
    dead_at        timestamptz NOT NULL,
    reprocessed_at timestamptz
);

CREATE INDEX alert_dead_letter_pending_idx ON alert_dead_letter (dead_at) WHERE reprocessed_at IS NULL;
