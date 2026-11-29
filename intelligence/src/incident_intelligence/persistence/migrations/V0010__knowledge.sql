-- 운영 지식 저장·승인 (P6-01, PROJECT.md §8.2·§8.3): Episodic(EPISODE)·Procedural(STRATEGY)·기각 가설(REFUTATION)
-- 관계형 열 = 버전·상태·서명(조회 조건), JSONB = 종류별 내용. 승인(APPROVED)된 (종류, 키)별 최신 버전만 Planner 조회 대상

CREATE TABLE knowledge_item (
    knowledge_id       uuid PRIMARY KEY,
    kind               text NOT NULL CHECK (kind IN ('EPISODE', 'STRATEGY', 'REFUTATION')),
    -- 버전 관리 단위: 서명 + 종류별 주장(원인 서비스, 도구 순서, 기각 서비스·사유)
    key                text NOT NULL CHECK (key <> ''),
    version            integer NOT NULL CHECK (version >= 1),
    status             text NOT NULL CHECK (status IN ('CANDIDATE', 'APPROVED', 'REJECTED')),
    -- Incident 서명: a2 지문 + a7-v2 원인 후보. 단어 배열 = 유사도 계산용 (knowledge/domain/knowledge.py tokens)
    fingerprint        text NOT NULL,
    candidate_service  text NOT NULL,
    operation          text NOT NULL,
    error_type         text NOT NULL,
    fingerprint_tokens text[] NOT NULL,
    operation_tokens   text[] NOT NULL,
    content            jsonb NOT NULL,
    content_hash       text NOT NULL,
    created_at         timestamptz NOT NULL,
    updated_at         timestamptz NOT NULL,
    CONSTRAINT knowledge_item_version UNIQUE (kind, key, version)
);

CREATE INDEX knowledge_item_retrieval_idx ON knowledge_item (status, kind, error_type);
CREATE INDEX knowledge_item_operation_tokens_idx ON knowledge_item USING gin (operation_tokens);

-- 출처 Investigation (검토 근거). Investigation은 Incident 재판정 시 삭제될 수 있어 외래 키 없이 값 보존
CREATE TABLE knowledge_source (
    knowledge_id        uuid NOT NULL REFERENCES knowledge_item (knowledge_id) ON DELETE CASCADE,
    investigation_id    uuid NOT NULL,
    run_id              text NOT NULL,
    incident_id         uuid NOT NULL,
    incident_started_at timestamptz NOT NULL,
    label               text NOT NULL,
    root_cause_service  text,
    PRIMARY KEY (knowledge_id, investigation_id)
);

CREATE TABLE knowledge_review (
    id           bigserial PRIMARY KEY,
    knowledge_id uuid NOT NULL REFERENCES knowledge_item (knowledge_id) ON DELETE CASCADE,
    version      integer NOT NULL CHECK (version >= 1),
    from_status  text NOT NULL CHECK (from_status IN ('CANDIDATE', 'APPROVED')),
    to_status    text NOT NULL CHECK (to_status IN ('APPROVED', 'REJECTED')),
    reviewer     text NOT NULL CHECK (reviewer <> ''),
    reason       text NOT NULL,
    reviewed_at  timestamptz NOT NULL
);

CREATE INDEX knowledge_review_item_idx ON knowledge_review (knowledge_id, id);
