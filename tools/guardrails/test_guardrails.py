"""guardrails.py 테스트. 표준 라이브러리 unittest만 사용한다.

python3 -m unittest discover -s tools/guardrails
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import tempfile
import textwrap
import unittest
from pathlib import Path

import guardrails as g

LADDER_BODY = (
    "| 항목 | 내용 |\n| --- | --- |\n| 현재 단계 | L0 |\n| 하위·대체 기술과 검토한 대안 | 하위 단계 기각 |\n"
)
FULL_ADR_BODY = "\n".join(
    f"## {name}\n\n{LADDER_BODY if name == g.LADDER_SECTION else '내용 있음'}\n"
    for name in g.ADR_REQUIRED_SECTIONS
)


def adr(status: str, tech: str = "[]", body: str = FULL_ADR_BODY, adr_id: str = "ADR-0002") -> str:
    return (
        textwrap.dedent(f"""\
        ---
        id: {adr_id}
        title: 테스트
        status: {status}   # 주석
        tech: {tech}
        date: 2026-11-27
        ---
        """)
        + body
    )


class ForbiddenDirectoryTests(unittest.TestCase):
    def test_third_party_directory_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "third_party" / "vendor").mkdir(parents=True)
            (root / "third_party" / "vendor" / "LICENSE").write_text("x", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "Main.java").write_text("class Main {}", encoding="utf-8")

            violations = g.check_forbidden_directories(root)

            self.assertTrue(violations)
            self.assertTrue(all(v.rule == "STRUCTURE" for v in violations))

    def test_no_forbidden_directory_is_clean(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "src").mkdir()
            (root / "src" / "Main.java").write_text("class Main {}", encoding="utf-8")

            self.assertEqual(g.check_forbidden_directories(root), [])


class RepoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.write("docs/PROJECT.md", "원본 기획서\n")
        self.approve()

    def approve(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            g.main(["--root", str(self.root), "--approve-spec"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, content: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def rules(self) -> list[str]:
        return [v.rule for v in g.run_all(self.root)]


class CleanRepoTest(RepoTestCase):
    def test_clean_repo_passes(self) -> None:
        self.write("target-system/app/build.gradle.kts", 'implementation("org.postgresql:postgresql")\n')
        self.assertEqual([v.message for v in g.run_all(self.root) if "인벤토리" not in v.message], [])


class InfraAdmissionTest(RepoTestCase):
    def inventory(self, name: str, image: str, decision: str = "ADR-0002", kind: str = "external") -> None:
        digest = hashlib.sha256(image.encode()).hexdigest()
        self.write(
            "infra/inventory.toml",
            f'version = 1\n\n[services.{name}]\nkind = "{kind}"\nimage_sha256 = "{digest}"\n'
            'purpose = "테스트"\ndecision = "' + decision + '"\nremove_when = "테스트 종료"\n',
        )

    def test_service_without_inventory_fails(self) -> None:
        self.write("infra/compose.yaml", "services:\n  extra:\n    image: nginx:1.29-alpine\n")
        messages = [v.message for v in g.run_all(self.root)]
        self.assertTrue(any("인벤토리" in m for m in messages))

    def test_image_change_fails(self) -> None:
        self.write("infra/compose.yaml", "services:\n  db:\n    image: postgres:17\n")
        self.inventory("db", "postgres:16")
        messages = [v.message for v in g.run_all(self.root)]
        self.assertTrue(any("이미지가 인벤토리와 다르다" in m for m in messages))

    def test_inventory_with_accepted_adr_passes(self) -> None:
        self.write("docs/decisions/0002-db.md", adr("accepted"))
        self.write("infra/compose.yaml", "services:\n  db:\n    image: postgres:17\n")
        self.inventory("db", "postgres:17")
        messages = [
            v.message for v in g.run_all(self.root) if "인벤토리" in v.message or "이미지" in v.message
        ]
        self.assertEqual(messages, [])


class GatedTechTest(RepoTestCase):
    def test_gated_dependency_without_adr_fails(self) -> None:
        self.write(
            "target-system/app/build.gradle.kts", 'implementation("org.springframework.kafka:spring-kafka")\n'
        )
        self.assertIn("R2", self.rules())

    def test_gated_service_in_compose_fails(self) -> None:
        self.write("infra/docker-compose.yml", "services:\n  cache:\n    image: redis:7\n")
        self.assertIn("R2", self.rules())

    def test_gated_tech_in_infra_config_fails(self) -> None:
        self.write("infra/otel/collector.yaml", "exporters:\n  otlp/jaeger:\n    endpoint: x\n")
        self.assertIn("R2", self.rules())

    def test_commented_mention_is_ignored(self) -> None:
        self.write("infra/docker-compose.yml", "# kafka는 Phase 5에서 검토한다\nservices: {}\n")
        self.assertNotIn("R2", self.rules())

    def test_proposed_adr_does_not_unlock(self) -> None:
        self.write("docs/decisions/0002-kafka.md", adr("proposed", "[kafka]", body=""))
        self.write("infra/docker-compose.yml", "services:\n  k:\n    image: apache/kafka\n")
        self.assertIn("R2", self.rules())

    def test_accepted_adr_unlocks_only_listed_tech(self) -> None:
        self.write("docs/decisions/0002-kafka.md", adr("accepted", "[kafka]"))
        self.write(
            "infra/docker-compose.yml", "services:\n  k:\n    image: apache/kafka\n  r:\n    image: redis\n"
        )
        violations = g.run_all(self.root)
        self.assertEqual(len(violations), 1)
        self.assertIn("redis", violations[0].message)

    def test_aws_emulator_and_sdk_are_gated(self) -> None:
        self.write("infra/compose.yaml", "services:\n  floci:\n    image: floci/floci:2.5.0-compat\n")
        self.write("target-system/app/build.gradle.kts", 'implementation("software.amazon.awssdk:sqs")\n')
        self.write("target-system/mock/pyproject.toml", 'dependencies = ["boto3>=1.35"]\n')
        messages = [v.message for v in g.run_all(self.root) if v.rule == "R2" and "인벤토리" not in v.message]
        self.assertTrue(any("aws-emulator" in m for m in messages))
        self.assertTrue(any("aws-sdk" in m for m in messages))
        self.assertEqual(len(messages), 4)  # compose 2줄 + gradle + pyproject

    def test_localstack_and_moto_server_are_gated(self) -> None:
        self.write(
            "infra/compose.yaml",
            "services:\n  a:\n    image: localstack/localstack\n  b:\n    image: motoserver/moto\n",
        )
        violations = g.run_all(self.root)
        self.assertEqual([v.rule for v in violations if "인벤토리" not in v.message], ["R2", "R2"])

    def test_accepted_aws_adr_unlocks_emulator_and_sdk(self) -> None:
        self.write("docs/decisions/0002-aws.md", adr("accepted", "[aws-emulator, aws-sdk]"))
        self.write("infra/compose.yaml", "services:\n  floci:\n    image: floci/floci:2.5.0-compat\n")
        self.write(
            "target-system/app/build.gradle.kts",
            'implementation(platform("software.amazon.awssdk:bom:2.29.0"))\nimplementation("software.amazon.awssdk:sqs")\n',
        )
        self.assertEqual([v.message for v in g.run_all(self.root) if "인벤토리" not in v.message], [])

    def test_harness_typescript_and_rules_are_not_manifests(self) -> None:
        self.write(
            ".omp/hooks/guard.ts", 'const banned = ["kafka", "redis", "langchain", "@aws-sdk/client-s3"];\n'
        )
        self.write(".omp/rules/gated-tech.md", "kafka, redis, testcontainers 금지\n")
        self.assertEqual([v.message for v in g.run_all(self.root) if "인벤토리" not in v.message], [])


class AwsServicesTest(RepoTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("docs/decisions/0002-aws.md", adr("accepted", "[aws-emulator, aws-sdk]"))

    def aws(self) -> list[g.Violation]:
        return [v for v in g.run_all(self.root) if v.rule == "AWS"]

    def test_allowed_sdk_artifacts_pass(self) -> None:
        self.write(
            "target-system/app/build.gradle.kts",
            'implementation(platform("software.amazon.awssdk:bom:2.29.0"))\n'
            'implementation("software.amazon.awssdk:sqs")\n'
            'implementation("software.amazon.awssdk:ssm")\n'
            'implementation("software.amazon.awssdk:url-connection-client")\n'
            'implementation("io.awspring.cloud:spring-cloud-aws-starter-sqs:3.2.0")\n'
            'implementation("io.awspring.cloud:spring-cloud-aws-starter-parameter-store")\n',
        )
        self.write(
            "target-system/gradle/libs.versions.toml",
            'awssdk-ssm = { group = "software.amazon.awssdk", name = "ssm" }\n',
        )
        self.assertEqual(self.aws(), [])

    def test_disallowed_sdk_artifact_fails(self) -> None:
        self.write("target-system/app/build.gradle.kts", 'implementation("software.amazon.awssdk:s3")\n')
        self.write(
            "target-system/gradle/libs.versions.toml",
            'ddb = { module = "software.amazon.awssdk:dynamodb" }\n',
        )
        violations = self.aws()
        self.assertEqual(len(violations), 2)
        self.assertTrue(any("s3" in v.message for v in violations))
        self.assertTrue(violations[0].path.endswith(":1"))

    def test_disallowed_artifact_in_pom_and_awspring_and_npm_fails(self) -> None:
        self.write(
            "target-system/app/pom.xml",
            "<dependency>\n  <groupId>software.amazon.awssdk</groupId>\n  <artifactId>sns</artifactId>\n</dependency>\n",
        )
        self.write(
            "target-system/app2/build.gradle",
            "implementation 'io.awspring.cloud:spring-cloud-aws-starter-s3'\n",
        )
        self.write("target-system/web/package.json", '{"dependencies": {"@aws-sdk/client-dynamodb": "3"}}\n')
        self.assertEqual(len(self.aws()), 3)

    def test_commented_disallowed_artifact_is_ignored(self) -> None:
        self.write("target-system/app/build.gradle.kts", '// implementation("software.amazon.awssdk:s3")\n')
        self.assertEqual(self.aws(), [])

    def test_allowed_cli_calls_pass(self) -> None:
        self.write(
            "infra/floci/init/ready.d/01-init.sh",
            "#!/bin/bash\nset -euo pipefail\n"
            "# aws s3 mb s3://never  (주석)\n"
            "awslocal sqs create-queue --queue-name model-usage-events-dlq\n"
            "aws --endpoint-url http://floci:4566 sqs create-queue --queue-name model-usage-events\n"
            "aws --region us-east-1 ssm put-parameter \\\n  --name /aiops/target/chat-api/timeout --value 1000\n"
            'ARN=$(aws --endpoint-url="$EP" sqs get-queue-attributes --queue-url "$URL" | jq .)\n'
            "AWS_PAGER= aws configure set region us-east-1\n"
            'echo "aws s3 is not used"\n',
        )
        self.assertEqual(self.aws(), [])

    def test_disallowed_cli_calls_fail(self) -> None:
        self.write(
            "infra/floci/init/ready.d/01-init.sh",
            "#!/bin/bash\n"
            "awslocal s3 mb s3://bucket\n"
            "aws --endpoint-url http://floci:4566 --region us-east-1 dynamodb list-tables\n"
            "aws sqs list-queues && aws --profile x sns list-topics\n"
            "aws \\\n  --endpoint-url http://floci:4566 \\\n  secretsmanager list-secrets\n",
        )
        violations = self.aws()
        self.assertEqual(len(violations), 4)
        self.assertEqual(
            [v.path.rsplit(":", 1)[1] for v in violations],
            ["2", "3", "4", "5"],
        )

    def test_extensionless_infra_shell_and_any_sh_are_scanned(self) -> None:
        self.write("infra/floci/init", "#!/usr/bin/env sh\naws lambda list-functions\n")
        self.write("tools/seed.sh", "aws kinesis list-streams\n")
        self.assertEqual(len(self.aws()), 2)

    def test_cli_in_non_shell_file_is_ignored(self) -> None:
        self.write("target-system/app/README.txt", "aws s3 ls\n")
        self.write("infra/notes.txt", "aws s3 ls\n")
        self.assertEqual(self.aws(), [])

    def test_boto3_clients(self) -> None:
        self.write(
            "target-system/mocks/x/ok.py",
            'import boto3\nsqs = boto3.client("sqs")\nssm = session.client(\'ssm\')\n# s3 = boto3.client("s3")\n',
        )
        self.assertEqual(self.aws(), [])
        self.write(
            "target-system/mocks/x/bad.py",
            'import boto3\ns3 = boto3.client("s3")\nt = boto3.resource(service_name="dynamodb")\n'
            'c = boto3.session.Session().client("sns")\n',
        )
        self.assertEqual(len(self.aws()), 3)

    def test_tools_python_is_not_scanned(self) -> None:
        self.write("tools/analysis/x.py", 'boto3.client("s3")\n')
        self.assertEqual(self.aws(), [])


class AwsCliParserTest(unittest.TestCase):
    def test_parses_global_options(self) -> None:
        self.assertEqual(g.aws_cli_services("aws --endpoint-url http://x:4566 sqs create-queue"), ["sqs"])
        self.assertEqual(
            g.aws_cli_services("aws --region=us-east-1 --no-cli-pager ssm get-parameter"), ["ssm"]
        )
        self.assertEqual(g.aws_cli_services("/usr/local/bin/aws --output json s3 ls"), ["s3"])
        self.assertEqual(g.aws_cli_services("if awslocal sqs list-queues; then echo ok; fi"), ["sqs"])

    def test_ignores_non_commands(self) -> None:
        self.assertEqual(g.aws_cli_services('echo "aws s3 ls"'), [])
        self.assertEqual(g.aws_cli_services("aws configure set region x"), [])
        self.assertEqual(g.aws_cli_services('aws "$SERVICE" ls'), [])


class GroundTruthIsolationTest(RepoTestCase):
    def test_intelligence_reading_ground_truth_fails(self) -> None:
        self.write("intelligence/agent/loader.py", 'open("../evaluation/ground-truth/r1.json")\n')
        self.assertIn("R4", self.rules())

    def test_intelligence_importing_evaluation_fails(self) -> None:
        self.write("intelligence/agent/x.py", "from evaluation.scenarios import load\n")
        self.assertIn("R4", self.rules())

    def test_intelligence_readme_may_mention_rule(self) -> None:
        self.write("intelligence/README.md", "evaluation/ 은 접근 금지\n")
        self.assertNotIn("R4", self.rules())


class FaultChannelIsolationTest(RepoTestCase):
    def test_intelligence_calling_fault_admin_api_fails(self) -> None:
        self.write("intelligence/runbooks/x.toml", 'action = { path = "/admin/faults" }\n')
        self.assertIn("R4", self.rules())

    def test_intelligence_test_code_is_scanned(self) -> None:
        self.write("intelligence/tests/test_x.py", 'URL = "http://svc/admin/faults"\n')
        self.assertIn("R4", self.rules())

    def test_intelligence_docs_may_mention_channel(self) -> None:
        self.write("intelligence/README.md", "`/admin/faults` 호출 금지\n")
        self.assertNotIn("R4", self.rules())


class ScenarioLeakTest(RepoTestCase):
    def test_scenario_id_in_target_system_fails(self) -> None:
        self.write("target-system/app/src/Fault.java", 'log.info("S03 injected");\n')
        self.assertIn("R4", self.rules())

    def test_scenario_word_in_target_config_fails(self) -> None:
        self.write("target-system/app/application.yml", "fault:\n  scenario: pool\n")
        self.assertIn("R4", self.rules())

    def test_mechanism_name_is_fine(self) -> None:
        self.write("target-system/mock-pg/faults.py", "latency_ms = 3000  # SKU S100 is fine\n")
        self.assertNotIn("R4", self.rules())

    def test_scenario_word_in_contracts_fails(self) -> None:
        self.write("contracts/openapi/chat-api.yaml", "x-fault-scenario: S05\n")
        self.assertIn("R4", self.rules())

    def test_contracts_mechanism_names_pass(self) -> None:
        self.write("contracts/events/model-usage-event.schema.json", '{"title": "ModelUsageEvent"}\n')
        self.assertNotIn("R4", self.rules())


class NamingTest(RepoTestCase):
    def naming(self) -> list[g.Violation]:
        return [v for v in g.run_all(self.root) if v.rule == "NAMING"]

    def test_forbidden_java_names_fail(self) -> None:
        self.write(
            "target-system/services/chat-api/src/main/java/aiops/chat/X.java",
            "public class ConversationManager {}\n"
            "final class StringUtils {}\n"
            "public record UserData(String id) {}\n"
            "class ChatServiceImpl implements ChatService {}\n"
            "public abstract class BaseRepository {}\n"
            "abstract class AbstractClient {}\n"
            "public interface IConversationStore {}\n"
            "enum StatusInfo { A }\n"
            "class ResponseWrapper {}\n",
        )
        self.assertEqual(len(self.naming()), 9)

    def test_ordinary_java_names_pass(self) -> None:
        self.write(
            "target-system/services/chat-api/src/main/java/aiops/chat/Y.java",
            "/** This class Helper is mentioned in a comment. */\n"
            "/*\n * class FooManager\n */\n"
            "public record Metadata(String key) {}\n"
            "public interface ConversationStore {}\n"
            "public class InvalidMessageException extends RuntimeException {}\n"
            "class Database {}\n"
            "interface IOBoundStep {}\n"
            'String s = "class FooHelper"; // class BarUtil\n'
            "var type = Foo.class;\n"
            "public @interface Idempotent {}\n",
        )
        self.assertEqual(self.naming(), [])

    def test_python_names(self) -> None:
        self.write(
            "target-system/mocks/mock-llm-provider/src/mock_llm_provider/x.py",
            "class CompletionHelper:\n    pass\n\nclass BaseResponder:\n    pass\n\nclass Metadata:\n    pass\n"
            "class Base(DeclarativeBase):\n    pass\n",
        )
        violations = self.naming()
        self.assertEqual([v.path.rsplit(":", 1)[1] for v in violations], ["1", "4"])

    def test_python_interface_i_prefix_is_java_only(self) -> None:
        self.write("intelligence/x.py", "class IOStream:\n    pass\n")
        self.assertEqual(self.naming(), [])

    def test_tools_and_build_dirs_are_excluded(self) -> None:
        self.write("tools/x/y.py", "class FooHelper:\n    pass\n")
        self.write("target-system/services/a/build/generated/Z.java", "class FooImpl {}\n")
        self.write("target-system/mocks/m/.venv/lib/z.py", "class FooUtils:\n    pass\n")
        self.assertEqual(self.naming(), [])

    def test_names_aligned_with_arch_rules_fail(self) -> None:
        self.write(
            "target-system/services/chat-api/src/main/java/aiops/chat/Z.java",
            "public record MessageItem(String id) {}\nclass ValueObject {}\nclass ErrorCommon {}\n"
            "class CommonErrors {}\nclass Base64Codec {}\n",
        )
        self.write("intelligence/src/p/x.py", "class EventItem:\n    pass\n\nclass CommonParser:\n    pass\n")
        names = sorted(v.message.split()[3] for v in self.naming())
        self.assertEqual(
            names,
            [
                "Base64Codec",
                "CommonErrors",
                "CommonParser",
                "ErrorCommon",
                "EventItem",
                "MessageItem",
                "ValueObject",
            ],
        )

    def test_names_not_matching_arch_rules_pass(self) -> None:
        self.write(
            "target-system/services/chat-api/src/main/java/aiops/chat/W.java",
            "class Commonwealth {}\nclass ObjectStore {}\nclass ItemCount {}\nclass Basement {}\n",
        )
        self.write("intelligence/src/p/y.py", "class Common:\n    pass\n")
        violations = self.naming()
        self.assertEqual([v.message.split()[3] for v in violations], ["Common"])

    def test_python_catch_all_packages_fail(self) -> None:
        for name in ("support", "common", "commons", "util", "utils", "helper", "helpers", "misc"):
            self.write(f"intelligence/src/incident_intelligence/{name}/__init__.py", "")
            self.write(f"intelligence/src/incident_intelligence/{name}/database.py", "X = 1\n")
        paths = sorted(v.path for v in self.naming())
        self.assertEqual(
            paths,
            sorted(f"intelligence/src/incident_intelligence/{name}" for name in g.FORBIDDEN_PYTHON_PACKAGES),
        )
        self.assertEqual(len(paths), 8)

    def test_python_role_packages_and_modules_pass(self) -> None:
        self.write("intelligence/src/incident_intelligence/persistence/database.py", "X = 1\n")
        self.write("intelligence/src/incident_intelligence/ingestion/supporting.py", "X = 1\n")
        self.write("tools/support/x.py", "X = 1\n")
        self.write("target-system/services/a/src/main/java/aiops/a/support/Config.java", "class Config {}\n")
        self.assertEqual(self.naming(), [])


class SpecIntegrityTest(RepoTestCase):
    def test_modified_spec_fails(self) -> None:
        self.write("docs/PROJECT.md", "몰래 바꾼 기획서\n")
        self.assertIn("R7", self.rules())

    def test_approve_spec_restores(self) -> None:
        self.write("docs/PROJECT.md", "승인된 변경\n")
        self.approve()
        self.assertNotIn("R7", self.rules())


class AdrFormatTest(RepoTestCase):
    def test_accepted_adr_requires_all_sections(self) -> None:
        self.write("docs/decisions/0002-x.md", adr("accepted", body="## 문제\n\n있음\n## 측정 근거\n\nTBD\n"))
        violations = [v for v in g.run_all(self.root) if v.rule == "ADR"]
        self.assertEqual(len(violations), len(g.ADR_REQUIRED_SECTIONS) - 1)

    def test_accepted_adr_requires_ladder_review(self) -> None:
        body = FULL_ADR_BODY.replace(f"## 단계 검토\n\n{LADDER_BODY}\n", "")
        self.write("docs/decisions/0002-x.md", adr("accepted", body=body))
        violations = [v for v in g.run_all(self.root) if v.rule == "ADR"]
        self.assertEqual(len(violations), 1)
        self.assertIn("단계 검토", violations[0].message)

    def test_ladder_review_needs_two_rows(self) -> None:
        one_row = "| 항목 | 내용 |\n| --- | --- |\n| 현재 단계 | L0 |\n"
        self.write(
            "docs/decisions/0002-x.md", adr("accepted", body=FULL_ADR_BODY.replace(LADDER_BODY, one_row))
        )
        violations = [v for v in g.run_all(self.root) if v.rule == "ADR"]
        self.assertEqual(len(violations), 1)
        self.assertIn("2행", violations[0].message)

    def test_ladder_review_needs_alternative_row(self) -> None:
        no_alternative = "| 항목 | 내용 |\n| --- | --- |\n| 현재 단계 | L0 |\n| 상향 조건 | 측정값 |\n"
        self.write(
            "docs/decisions/0002-x.md",
            adr("accepted", body=FULL_ADR_BODY.replace(LADDER_BODY, no_alternative)),
        )
        violations = [v for v in g.run_all(self.root) if v.rule == "ADR"]
        self.assertEqual(len(violations), 1)
        self.assertIn("하위", violations[0].message)

    def test_ladder_review_accepts_alternative_column(self) -> None:
        columns = "| 영역 | 현재 단계 | 하위·대체 기술과 검토한 대안 | 상향 조건 |\n| --- | --- | --- | --- |\n| 큐 | L2 | L0 기각 | 독립 소비자 2개 |\n| 로그 | L0 | 해당 없음 | 조회 시간 |\n"
        self.write(
            "docs/decisions/0002-x.md", adr("accepted", body=FULL_ADR_BODY.replace(LADDER_BODY, columns))
        )
        self.assertEqual(self.rules(), [])

    def test_rejected_adr_also_needs_ladder_rows(self) -> None:
        one_row = "| 항목 | 내용 |\n| --- | --- |\n| 현재 단계 | L0 |\n"
        self.write(
            "docs/decisions/0002-x.md", adr("rejected", body=FULL_ADR_BODY.replace(LADDER_BODY, one_row))
        )
        self.assertEqual(self.rules().count("ADR"), 1)

    def test_ladder_rows_parses_data_rows_only(self) -> None:
        self.assertEqual(
            g.ladder_rows(LADDER_BODY),
            [["현재 단계", "L0"], ["하위·대체 기술과 검토한 대안", "하위 단계 기각"]],
        )
        self.assertEqual(g.ladder_rows("검토 설명만 있는 절\n"), [])

    def test_proposed_adr_ladder_is_not_enforced(self) -> None:
        one_row = "| 항목 | 내용 |\n| --- | --- |\n| 현재 단계 | L0 |\n"
        self.write(
            "docs/decisions/0002-x.md", adr("proposed", body=FULL_ADR_BODY.replace(LADDER_BODY, one_row))
        )
        self.assertEqual(self.rules(), [])

    def test_proposed_adr_may_be_incomplete(self) -> None:
        self.write("docs/decisions/0002-x.md", adr("proposed", body="## 문제\n\n초안\n"))
        self.assertEqual(self.rules(), [])

    def test_unknown_tech_key_and_bad_status(self) -> None:
        self.write("docs/decisions/0002-x.md", adr("done", "[kafkaa]"))
        self.assertEqual(self.rules().count("ADR"), 2)

    def test_filename_must_match_id(self) -> None:
        self.write("docs/decisions/0003-x.md", adr("proposed", adr_id="ADR-0002"))
        self.assertIn("ADR", self.rules())


class ExperimentReportTest(RepoTestCase):
    def test_report_without_raw_data_fails(self) -> None:
        self.write("docs/experiments/0001-x.md", "# EXP\n\n## 결과\n\n성공률 99%\n")
        self.assertEqual(self.rules().count("R3"), 2)

    def test_report_with_sections_passes(self) -> None:
        self.write(
            "docs/experiments/0001-x.md",
            "# EXP\n\n## 원시 데이터\n\n- experiments/runs/r-1/\n\n## 재현 명령\n\n```\nmake up\n```\n",
        )
        self.assertNotIn("R3", self.rules())


class AllowMarkerTest(RepoTestCase):
    JAVA = "target-system/libs/arch-rules/src/test/java/aiops/naming/OrderManager.java"

    def test_java_marker_with_reason_allows_naming(self) -> None:
        self.write(
            self.JAVA,
            "// guardrails: allow-file NAMING — ArchUnit 규칙 음성 테스트용 의도적 위반 샘플\n"
            "package aiops.naming;\n\npublic class OrderManager {}\n",
        )
        self.assertEqual([v.message for v in g.run_all(self.root) if "인벤토리" not in v.message], [])

    def test_python_marker_with_reason_allows_naming(self) -> None:
        self.write(
            "intelligence/fixtures/x.py",
            '"""샘플."""\n# guardrails: allow-file NAMING -- 의도적 위반 샘플\nclass FooHelper:\n    pass\n',
        )
        self.assertEqual([v.message for v in g.run_all(self.root) if "인벤토리" not in v.message], [])

    def test_marker_without_reason_reports_and_does_not_allow(self) -> None:
        self.write(self.JAVA, "// guardrails: allow-file NAMING\npublic class OrderManager {}\n")
        self.assertEqual(sorted(self.rules()), ["ALLOW", "NAMING"])
        self.write(self.JAVA, "// guardrails: allow-file NAMING —   \npublic class OrderManager {}\n")
        self.assertEqual(sorted(self.rules()), ["ALLOW", "NAMING"])

    def test_marker_only_allows_listed_rules(self) -> None:
        self.write(
            self.JAVA,
            '// guardrails: allow-file NAMING — 샘플\npublic class OrderManager {}\nString id = "S03";\n',
        )
        self.assertEqual(self.rules(), ["R4"])

    def test_non_allowable_rule_is_reported(self) -> None:
        self.write(
            "target-system/app/build.gradle.kts",
            '// guardrails: allow-file R2 — 그냥\nimplementation("org.springframework.kafka:spring-kafka")\n',
        )
        self.assertEqual(sorted(self.rules()), ["ALLOW", "R2"])

    def test_malformed_marker_is_reported(self) -> None:
        self.write(
            self.JAVA, "// guardrails: allow-file NAMING 이유 없이 붙임\npublic class OrderManager {}\n"
        )
        self.assertEqual(sorted(self.rules()), ["ALLOW", "NAMING"])

    def test_marker_after_line_20_is_ignored(self) -> None:
        self.write(
            self.JAVA, "\n" * 20 + "// guardrails: allow-file NAMING — 늦음\npublic class OrderManager {}\n"
        )
        self.assertEqual(self.rules(), ["NAMING"])

    def test_parse_allow_markers(self) -> None:
        allowed, problems = g.parse_allow_markers(["# guardrails: allow-file NAMING, NAMING — 이유"])
        self.assertEqual((allowed, problems), ({"NAMING"}, []))
        allowed, problems = g.parse_allow_markers(["// guardrails: allow-file NAMING,AWS — 이유"])
        self.assertEqual(allowed, set())
        self.assertEqual(len(problems), 1)


if __name__ == "__main__":
    unittest.main()
