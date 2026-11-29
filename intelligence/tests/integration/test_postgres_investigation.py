"""V0007·V0008: Investigation 실행 상태·lease·단계 기록 저장, 조건부 전이, lease 만료 복구 (PostgreSQL)."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from in_memory_investigation import FixedResponseLanguageModel
from test_investigation_agent import RUN, SCHEMA, T0, Killed, World, plan_json
from test_judgment_export_contract import schema_errors

from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.investigation.adapters.postgres_investigation_repository import (
    PostgresInvestigationRepository,
)
from incident_intelligence.investigation.application.export_investigations import export_investigations
from incident_intelligence.investigation.application.run_investigation import RecoverInvestigations
from incident_intelligence.investigation.domain.fault_profile import FaultProfile
from incident_intelligence.investigation.domain.investigation import (
    Investigation,
    InvestigationMode,
    InvestigationStatus,
    InvestigationStep,
    StepKind,
    StepOutcome,
)

pytestmark = pytest.mark.integration

TTL = timedelta(seconds=30)


def _incident(connection, incident_id=None):
    PostgresEventRepository(connection).save_run(ObservationRun(RUN, T0, T0 + timedelta(minutes=2)))
    incident = Incident.detect(incident_id or uuid4(), FingerprintMethod.A7, "fp", RUN, T0)
    PostgresIncidentRepository(connection).add(incident, "test")
    return incident.incident_id


def _pending(incident_id) -> Investigation:
    return Investigation(
        investigation_id=uuid4(),
        incident_id=incident_id,
        run_id=RUN,
        incident_started_at=T0,
        mode=InvestigationMode.SAFE,
        label="it",
        status=InvestigationStatus.PENDING,
        created_at=T0,
        updated_at=T0,
        fault_profile={"name": "x", "seed": 1},
        settings={"max_rounds": 3},
    )


def test_conditional_transitions_steps_and_history_round_trip(connection):
    repository = PostgresInvestigationRepository(connection)
    created = _pending(_incident(connection))
    repository.add(created)
    key = created.investigation_id

    running = repository.acquire(key, "w1", T0, TTL)
    assert running.status is InvestigationStatus.RUNNING and running.attempt == 1
    assert running.lease.owner == "w1" and running.fault_profile == {"name": "x", "seed": 1}
    assert repository.acquire(key, "w2", T0, TTL) is None  # 선점됨
    assert not repository.renew(key, "w2", T0, TTL)  # 소유자 불일치
    assert repository.renew(key, "w1", T0 + timedelta(seconds=10), TTL)
    step = InvestigationStep(
        key, 1, 1, StepKind.TOOL, StepOutcome.TIMEOUT, T0, 3.5, "logs.search", {"a": 1}, None, "x"
    )
    repository.add_step(step)
    with pytest.raises(psycopg.errors.UniqueViolation):
        repository.add_step(step)
    assert repository.list_steps(key) == [step]
    assert repository.finish(key, "w1", InvestigationStatus.DEFERRED, {"reason": "insufficient_evidence"}, T0)
    assert not repository.finish(key, "w1", InvestigationStatus.COMPLETED, {"reason": None}, T0)

    done = repository.get(key)
    assert done.status is InvestigationStatus.DEFERRED and done.lease is None
    assert done.decision == {"reason": "insufficient_evidence"}
    assert [(t.from_status, t.to_status) for t in repository.list_transitions(key)] == [
        (None, InvestigationStatus.PENDING),
        (InvestigationStatus.PENDING, InvestigationStatus.RUNNING),
        (InvestigationStatus.RUNNING, InvestigationStatus.DEFERRED),
    ]
    assert [i.investigation_id for i in repository.list_investigations("it")] == [key]


def test_expired_lease_is_released_and_late_owner_cannot_finish(connection):
    repository = PostgresInvestigationRepository(connection)
    created = _pending(_incident(connection))
    repository.add(created)
    key = created.investigation_id
    repository.acquire(key, "w1", T0, TTL)

    assert repository.release_expired(T0 + timedelta(seconds=29)) == []
    assert repository.release_expired(T0 + TTL) == [key]
    assert not repository.renew(key, "w1", T0 + TTL, TTL)
    assert not repository.finish(key, "w1", InvestigationStatus.COMPLETED, {"reason": None}, T0 + TTL)
    assert repository.get(key).status is InvestigationStatus.PENDING
    assert [i.investigation_id for i in repository.list_pending()] == [key]
    assert [i.investigation_id for i in repository.list_pending("it")] == [key]
    assert repository.list_pending("other-label") == []
    assert repository.acquire(key, "w2", T0 + TTL, TTL).attempt == 2


def test_mode_constraint_accepts_safe_nocand_and_rejects_unknown(connection):
    repository = PostgresInvestigationRepository(connection)
    ablation = replace(_pending(_incident(connection)), mode=InvestigationMode.SAFE_NOCAND)
    repository.add(ablation)
    assert repository.get(ablation.investigation_id).mode is InvestigationMode.SAFE_NOCAND
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "UPDATE investigation SET mode = 'careful' WHERE investigation_id = %s",
            (ablation.investigation_id,),
        )


def test_schema_constraints_reject_inconsistent_rows(connection):
    repository = PostgresInvestigationRepository(connection)
    created = _pending(_incident(connection))
    repository.add(created)
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "UPDATE investigation SET status = 'RUNNING', attempt = 1 WHERE investigation_id = %s",
            (created.investigation_id,),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "UPDATE investigation SET status = 'COMPLETED', attempt = 1 WHERE investigation_id = %s",
            (created.investigation_id,),
        )


def test_killed_investigation_recovers_through_postgres_lease(connection):
    world = World()
    _incident(connection, world.incident_id)
    world.repository = PostgresInvestigationRepository(connection)
    profile = FaultProfile.from_mapping({"name": "kill-after-step", "process": {"kill_after_step": 2}})
    runner = world.runner(FixedResponseLanguageModel(plan_json()), kill=True)
    created = runner.create(world.incident_id, InvestigationMode.SAFE, "it-kill", profile)

    with pytest.raises(Killed):
        runner.execute(created.investigation_id)

    assert world.repository.get(created.investigation_id).status is InvestigationStatus.RUNNING
    world.clock.now += timedelta(seconds=61)
    assert RecoverInvestigations(world.repository, world.clock).execute() == [created.investigation_id]
    result = world.runner(FixedResponseLanguageModel(plan_json())).execute(created.investigation_id)

    assert result.status is InvestigationStatus.COMPLETED and result.attempt == 2
    (record,) = export_investigations(world.repository, "it-kill")
    assert record["lease_recoveries"] == 1 and record["fault_profile"] == "kill-after-step"
    assert schema_errors(record, SCHEMA) == []
    assert [s.attempt for s in world.repository.list_steps(created.investigation_id)][:2] == [1, 1]
