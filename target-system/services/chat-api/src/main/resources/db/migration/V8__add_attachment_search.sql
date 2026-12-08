-- 첨부 본문 전문 검색. simple 구성은 언어별 형태소 분석 없이 공백·구두점 토큰화.
ALTER TABLE conversation_attachment
    ADD COLUMN content_search tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED;

CREATE INDEX conversation_attachment_content_search_idx
    ON conversation_attachment USING GIN (content_search);
