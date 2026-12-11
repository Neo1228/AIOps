import { beforeAll, describe, expect, it, vi } from "vitest";
import { MESSAGE_MAX_CHARS, evidenceSrc, formatDateTime, formatLocal, titleFrom } from "./api";

describe("titleFrom", () => {
  it("첫 줄만 사용하고 공백을 접는다", () => {
    expect(titleFrom("  지연   원인 분석\n두 번째 줄")).toBe("지연 원인 분석");
  });

  it("40자를 넘으면 말줄임으로 자른다", () => {
    const title = titleFrom("가".repeat(100));
    expect([...title]).toHaveLength(40);
    expect(title.endsWith("…")).toBe(true);
  });

  it("서버 제목 상한(200자)을 넘지 않는다", () => {
    expect(titleFrom("x".repeat(MESSAGE_MAX_CHARS)).length).toBeLessThanOrEqual(200);
  });
});

describe("evidenceSrc", () => {
  beforeAll(() => {
    vi.stubGlobal("window", { location: { origin: "http://127.0.0.1:8080" } });
  });

  it("증거 경로만 허용한다", () => {
    expect(evidenceSrc("/v1/evidence/a/metrics.png?v=1")).toBe("/v1/evidence/a/metrics.png");
    expect(evidenceSrc("https://example.com/evil.png")).toBeNull();
    expect(evidenceSrc(undefined)).toBeNull();
  });
});

describe("formatDateTime", () => {
  it("잘못된 값은 원문을 그대로 돌려준다", () => {
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });

  it("formatLocal 과 같은 시각을 가리킨다", () => {
    const ms = Date.UTC(2026, 11, 9, 2, 23, 59);
    expect(formatLocal(ms)).toMatch(/^2026-12-0[89]T\d{2}:\d{2}$/);
    expect(formatDateTime(ms)).toContain("2026");
  });
});
