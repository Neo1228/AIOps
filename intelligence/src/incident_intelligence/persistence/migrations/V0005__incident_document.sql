-- a4: Incident 문서 전문 검색(PostgreSQL tsvector, A4 최하단 단계)과 판정 검색 점수

CREATE TABLE incident_document (
    incident_id     uuid PRIMARY KEY REFERENCES incident (incident_id) ON DELETE CASCADE,
    document        text NOT NULL,
    -- 'simple' 구성: 어간 추출·불용어 없음 (식별자·오류 코드 토큰 보존)
    document_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple', document)) STORED,
    -- 문서 고유 단어 OR 질의 (역방향 점수: 현재 문서가 과거 문서 단어를 포함하는 정도)
    document_query  tsquery
);

CREATE INDEX incident_document_vector_idx ON incident_document USING gin (document_vector);

-- a4 NEW·REPEAT 판정의 전문 검색 1순위 점수 (ts_rank_cd). 그 밖 방식·판정은 NULL
ALTER TABLE judgment ADD COLUMN match_score double precision;
ALTER TABLE judgment ADD CONSTRAINT judgment_match_score_decision
    CHECK (match_score IS NULL OR decision IN ('NEW', 'REPEAT'));

ALTER TABLE incident DROP CONSTRAINT incident_method_check;
ALTER TABLE incident ADD CONSTRAINT incident_method_check
    CHECK (method IN ('a1', 'a2', 'a2-location', 'a4', 'a7'));

ALTER TABLE judgment DROP CONSTRAINT judgment_method_check;
ALTER TABLE judgment ADD CONSTRAINT judgment_method_check
    CHECK (method IN ('a1', 'a2', 'a2-location', 'a4', 'a7'));
