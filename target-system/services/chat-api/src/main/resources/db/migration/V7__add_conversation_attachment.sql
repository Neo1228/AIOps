-- 대화 첨부 텍스트. 대화당 상한은 애플리케이션이 적용한다.
CREATE TABLE conversation_attachment (
    attachment_id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversation (conversation_id),
    filename varchar(128) NOT NULL,
    media_type varchar(64) NOT NULL,
    content text NOT NULL,
    created_at timestamptz NOT NULL
);

CREATE INDEX conversation_attachment_conversation_created_idx
    ON conversation_attachment (conversation_id, created_at);
