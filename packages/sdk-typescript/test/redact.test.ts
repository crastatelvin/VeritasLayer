import { describe, expect, test } from "vitest";

import { resolveConfig } from "../src/config.ts";
import { redactString, redactValue } from "../src/redact.ts";

const options = { sensitiveKeys: true, patterns: true };

describe("redactValue", () => {
  test("redacts sensitive keys at any depth", () => {
    const input = {
      password: "hunter2",
      nested: { api_key: "abc", Authorization: "Bearer x", safe: "hello" },
      list: [{ token: "t" }, "plain"],
    };
    expect(redactValue(input, options)).toEqual({
      password: "[REDACTED:secret]",
      nested: {
        api_key: "[REDACTED:secret]",
        Authorization: "[REDACTED:secret]",
        safe: "hello",
      },
      list: [{ token: "[REDACTED:secret]" }, "plain"],
    });
    // The input is never mutated.
    expect(input.password).toBe("hunter2");
  });

  test("redacts email, JWT and API-key patterns inside strings", () => {
    // Assembled at runtime so the fixture is not mistaken for a leaked credential.
    const jwt = ["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"].join(".");
    const text = redactString(
      `mail alice@example.com jwt ${jwt} key sk-abcdefghijklmnop1234`,
      options,
    );
    expect(text).toContain("[REDACTED:email]");
    expect(text).toContain("[REDACTED:jwt]");
    expect(text).toContain("[REDACTED:api_key]");
    expect(text).not.toContain("alice@example.com");
    expect(text).not.toContain("sk-abcdefghijklmnop1234");
  });

  test("pattern redaction can be disabled", () => {
    const disabled = { sensitiveKeys: true, patterns: false };
    expect(redactString("alice@example.com", disabled)).toBe("alice@example.com");
  });
});

describe("resolveConfig", () => {
  test("applies defaults and validates batchSize", () => {
    const config = resolveConfig({ apiKey: "k", baseUrl: "http://example.test/" });
    expect(config.apiKey).toBe("k");
    expect(config.baseUrl).toBe("http://example.test");
    expect(config.batchSize).toBe(100);
    expect(config.maxRetries).toBe(3);
    expect(() => resolveConfig({ batchSize: 0 })).toThrow(/batchSize/);
  });
});
