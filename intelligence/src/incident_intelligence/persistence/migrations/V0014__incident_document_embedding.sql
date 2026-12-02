-- Incident 검색 하이브리드(임베딩) 지원 (ADR-0019): pgvector 확장과 문서 임베딩 컬럼.
-- 이미지: pgvector/pgvector:pg17. 임베딩은 `intelligence embed-documents`로 채운다(모델 Ollama nomic-embed-text).
CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;

ALTER TABLE incident_document ADD COLUMN IF NOT EXISTS embedding public.vector(768);

CREATE INDEX IF NOT EXISTS incident_document_embedding_hnsw
    ON incident_document USING hnsw (embedding public.vector_cosine_ops);
