-- 수집 단위(관측 디렉터리)와 오류 Event (P1-02)

CREATE TABLE observation_run (
    run_id      text PRIMARY KEY,
    started_at  timestamptz NOT NULL,
    ended_at    timestamptz,
    ingested_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE event (
    event_id        uuid PRIMARY KEY,
    run_id          text NOT NULL REFERENCES observation_run (run_id),
    source          text NOT NULL,
    observed_at     timestamptz NOT NULL,
    service         text NOT NULL,
    logger          text,
    level           text,
    error_code      text,
    category        text CHECK (category IN ('POLICY_REJECTION', 'SYSTEM_FAILURE')),
    message         text NOT NULL,
    trace_id        text,
    exception_class text,
    http_status     integer,
    -- 같은 원본 위치의 재수집은 중복 (멱등 수집)
    CONSTRAINT event_run_source_unique UNIQUE (run_id, source)
);

CREATE INDEX event_run_observed_idx ON event (run_id, observed_at, source);
