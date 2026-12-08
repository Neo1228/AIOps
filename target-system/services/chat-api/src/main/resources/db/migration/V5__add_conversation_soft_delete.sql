-- 대화 소프트 삭제. 목록·조회에서 제외한다.
ALTER TABLE conversation ADD COLUMN deleted_at timestamptz;

CREATE INDEX conversation_workspace_created_idx
    ON conversation (workspace_id, created_at DESC, conversation_id DESC)
    WHERE deleted_at IS NULL;
