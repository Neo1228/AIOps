-- Investigation 방식 추가: safe-nocand (safe에서 규칙 기반 후보만 제외한 ablation, P4-02)

ALTER TABLE investigation DROP CONSTRAINT investigation_mode_check;
ALTER TABLE investigation ADD CONSTRAINT investigation_mode_check CHECK (mode IN ('safe', 'safe-nocand', 'a0'));
