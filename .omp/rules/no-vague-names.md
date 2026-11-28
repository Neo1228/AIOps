---
description: 책임이 드러나지 않는 타입 이름 감지 (design-conventions §3.2)
condition: "\\b(class|interface|record|enum)\\s+(\\w*(Manager|Helper|Utils?|Processor|Data|Info|Item|Object|Common|Impl|Wrapper)|Base\\w+|Abstract\\w+|I[A-Z][a-z]\\w*)\\b"
scope: "tool:edit(**/*.java), tool:write(**/*.java), tool:edit(**/*.py), tool:write(**/*.py)"
interruptMode: tool-only
repeatMode: always
---

금지 이름 감지 (design-conventions §3.2, §3.3).

- 금지: `Manager`, `Helper`, `Util(s)`, `Processor`, `Data`, `Info`, `Item`, `Object`, `Common`, `Impl`, `Wrapper` 접미사, `Base`·`Abstract` 접두사, `I` 접두사 인터페이스
- 대안: 책임을 드러내는 도메인 이름. 인터페이스는 역할, 구현은 구현 방식 + 역할
- 용어 근거: `docs/architecture/target-system.md` 도메인 용어 표, `docs/guides/naming-reference.md`
- 기계적 검사: ArchUnit(Java), `make lint-guardrails`(Python)
