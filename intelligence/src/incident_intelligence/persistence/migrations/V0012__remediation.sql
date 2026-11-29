-- 장애 상관(P8-01)과 조치 자동화 감사 기록(P8-02, ADR-0015)
-- TRIAGE 결정 추가: CORRELATE(진행 중 장애 연결, correlated_to = 장애 대표 Incident), REMEDIATE(조치 단계 인계)
-- 원인 서명 = 원인 후보 서비스 + 연산 (오류 유형 제외)

ALTER TABLE automation_decision ADD COLUMN correlated_to uuid REFERENCES alert_incident (incident_id);
ALTER TABLE automation_decision DROP CONSTRAINT automation_decision_action_check;
ALTER TABLE automation_decision ADD CONSTRAINT automation_decision_action_check
    CHECK (action IN ('ALERT', 'PAGE', 'AUTO_CLOSE', 'CORRELATE', 'REMEDIATE'));
ALTER TABLE automation_decision DROP CONSTRAINT automation_decision_repeat;
ALTER TABLE automation_decision ADD CONSTRAINT automation_decision_repeat CHECK (
    (action <> 'AUTO_CLOSE' OR repeat_of IS NOT NULL) AND (repeat_of IS NULL OR action IN ('AUTO_CLOSE', 'REMEDIATE'))
);
ALTER TABLE automation_decision ADD CONSTRAINT automation_decision_correlated
    CHECK ((action = 'CORRELATE') = (correlated_to IS NOT NULL));
CREATE INDEX automation_decision_correlated_idx ON automation_decision (correlated_to) WHERE correlated_to IS NOT NULL;

-- 조치 1건 = 장애 1건 (대표 Incident). 상태: PROPOSED → AWAITING_APPROVAL(L2) | EXECUTING(L3) | PAGED(L0·L1)
--   AWAITING_APPROVAL → EXECUTING(승인) | PAGED(거절·시간 초과), EXECUTING → VERIFIED | ROLLED_BACK → PAGED | PAGED(조치 실패)
-- level = min(runbook 등급, 근거 신뢰도 상한). targets = 확인 대상 신호 [{signal, service, threshold}]
-- saved = 되돌림 입력 (조치 전 값)
CREATE TABLE remediation (
    remediation_id    uuid PRIMARY KEY,
    incident_id       uuid NOT NULL UNIQUE REFERENCES alert_incident (incident_id),
    signature         text,
    root_service      text,
    runbook           text,
    runbook_level     smallint CHECK (runbook_level BETWEEN 0 AND 3),
    level             smallint NOT NULL CHECK (level BETWEEN 0 AND 3),
    confidence        text NOT NULL CHECK (confidence IN ('STRONG', 'INSUFFICIENT')),
    novelty           text NOT NULL CHECK (novelty IN ('NEW', 'REPEAT')),
    state             text NOT NULL
        CHECK (state IN ('PROPOSED', 'AWAITING_APPROVAL', 'EXECUTING', 'VERIFIED', 'ROLLED_BACK', 'PAGED')),
    reason            text,
    targets           jsonb NOT NULL DEFAULT '[]',
    saved             jsonb NOT NULL DEFAULT '{}',
    proposed_at       timestamptz NOT NULL,
    approval_deadline timestamptz,
    started_at        timestamptz,
    verify_deadline   timestamptz,
    finished_at       timestamptz,
    CONSTRAINT remediation_runbook_level CHECK ((runbook IS NULL) = (runbook_level IS NULL)),
    CONSTRAINT remediation_action_needs_runbook CHECK (level <= 1 OR runbook IS NOT NULL),
    CONSTRAINT remediation_approval CHECK (state <> 'AWAITING_APPROVAL' OR approval_deadline IS NOT NULL),
    CONSTRAINT remediation_terminal CHECK ((state IN ('VERIFIED', 'PAGED')) = (finished_at IS NOT NULL))
);

CREATE INDEX remediation_active_idx ON remediation (state) WHERE state IN ('AWAITING_APPROVAL', 'EXECUTING');

-- 상태 전이 감사 기록 (1행 = 전이 1건). actor: 자동 = remediation, 사람 = 승인 CLI 사용자
CREATE TABLE remediation_transition (
    id             bigserial PRIMARY KEY,
    remediation_id uuid NOT NULL REFERENCES remediation (remediation_id),
    from_state     text,
    to_state       text NOT NULL,
    actor          text NOT NULL,
    reason         text NOT NULL,
    detail         jsonb NOT NULL DEFAULT '{}',
    at             timestamptz NOT NULL
);

CREATE INDEX remediation_transition_idx ON remediation_transition (remediation_id, at);
