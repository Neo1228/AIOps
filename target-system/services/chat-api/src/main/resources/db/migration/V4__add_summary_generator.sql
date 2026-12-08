-- 요약 생성기·프롬프트 버전. 기존 행은 추출 요약 1버전으로 채운다.
ALTER TABLE conversation_summary
    ADD COLUMN generator text NOT NULL DEFAULT 'extractive',
    ADD COLUMN prompt_version integer NOT NULL DEFAULT 1;
