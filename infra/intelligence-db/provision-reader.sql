-- intelligence-api 전용 SELECT 전용 역할 (ADR-0073). 멱등: 몇 번을 실행해도 같은 결과, 데이터 변경 없음.
-- 실행: provision-reader.sh (소유자 intelligence로 psql 실행, 변수 reader_password 필수)
-- 미래 객체: 소유자 intelligence가 만드는 스키마·테이블은 ALTER DEFAULT PRIVILEGES로 자동 부여되어 별도 단계 불필요.

SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'intelligence_reader') AS create_reader \gset
\if :create_reader
CREATE ROLE intelligence_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT;
\endif
ALTER ROLE intelligence_reader WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'reader_password';
ALTER ROLE intelligence_reader SET default_transaction_read_only = on;

-- 연결만 허용, 임시 테이블·스키마 생성 금지 (PUBLIC 기본 TEMPORARY 회수: 소유자는 슈퍼유저라 영향 없음)
REVOKE ALL ON DATABASE intelligence FROM PUBLIC;
GRANT CONNECT ON DATABASE intelligence TO intelligence_reader, intelligence;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- 기존 스키마·테이블
DO $$
DECLARE s text;
BEGIN
  FOR s IN SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema' LOOP
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO intelligence_reader', s);
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO intelligence_reader', s);
  END LOOP;
END $$;

-- 이후 intelligence가 만드는 스키마·테이블 (스키마 지정 없음 = 데이터베이스 전체)
ALTER DEFAULT PRIVILEGES FOR ROLE intelligence GRANT USAGE ON SCHEMAS TO intelligence_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE intelligence GRANT SELECT ON TABLES TO intelligence_reader;
