-- 서비스별 DB와 사용자 (database-per-service). 최초 기동 시 1회 실행, 볼륨 존재 시 미실행.
-- 비밀번호: 로컬 실험 전용 고정값 (사용자 이름과 동일)
-- 새 서비스 DB 추가: 아래 3줄 묶음 복제 → compose.yaml의 해당 서비스 SPRING_DATASOURCE_* 지정 → `docker compose -f infra/compose.yaml down -v` 후 재기동

CREATE USER chat WITH PASSWORD 'chat';
CREATE DATABASE chat OWNER chat;
REVOKE ALL ON DATABASE chat FROM PUBLIC;

CREATE USER orchestrator WITH PASSWORD 'orchestrator';
CREATE DATABASE orchestrator OWNER orchestrator;
REVOKE ALL ON DATABASE orchestrator FROM PUBLIC;

CREATE USER usage WITH PASSWORD 'usage';
CREATE DATABASE usage OWNER usage;
REVOKE ALL ON DATABASE usage FROM PUBLIC;

-- Incident Intelligence 저장소 (target 밖 분석 시스템, ADR-0013)
CREATE USER intelligence WITH PASSWORD 'intelligence';
CREATE DATABASE intelligence OWNER intelligence;
REVOKE ALL ON DATABASE intelligence FROM PUBLIC;
