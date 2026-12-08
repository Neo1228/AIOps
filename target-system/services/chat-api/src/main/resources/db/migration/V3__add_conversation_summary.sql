-- 대화 요약: 문자 예산을 넘긴 오래된 메시지를 요약해 다음 요청에 재사용한다. 근거: ADR-0030
CREATE TABLE conversation_summary (
    conversation_id     uuid        PRIMARY KEY REFERENCES conversation (conversation_id),
    content             text        NOT NULL CHECK (char_length(content) <= 8000),
    through_message_id  uuid        NOT NULL REFERENCES message (message_id),
    updated_at          timestamptz NOT NULL
);
