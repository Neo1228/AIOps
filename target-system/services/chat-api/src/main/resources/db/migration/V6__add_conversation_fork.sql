-- 대화 분기 계보. child는 parent의 through_message_id까지 복제됐다.
CREATE TABLE conversation_fork (
    child_conversation_id  uuid        PRIMARY KEY REFERENCES conversation (conversation_id),
    parent_conversation_id uuid        NOT NULL REFERENCES conversation (conversation_id),
    through_message_id     uuid        NOT NULL REFERENCES message (message_id),
    created_at             timestamptz NOT NULL
);

CREATE INDEX conversation_fork_parent_idx ON conversation_fork (parent_conversation_id, created_at);
