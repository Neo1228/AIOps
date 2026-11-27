rootProject.name = "aiops-target"

include(":libs:shared-web")
include(":libs:shared-ssm")
include(":libs:shared-kernel")
include(":libs:shared-telemetry")
include(":libs:arch-rules")
include(":libs:contract-test")

// 서비스 자동 등록: build.gradle.kts가 있는 services/<name> 디렉터리 전부.
// 서비스 하나만 복사하는 Docker 빌드에서도 같은 설정 파일 사용 가능.
file("services")
    .listFiles { dir -> dir.resolve("build.gradle.kts").isFile }
    .orEmpty()
    .sortedBy { it.name }
    .forEach { include(":services:${it.name}") }
