import { describe, expect, it } from "vitest";
import { formatBytes, formatDuration, formatNumber, timeAgo } from "./format";

describe("format helpers", () => {
  it("formats bytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(null)).toBe("—");
  });
  it("formats durations", () => {
    expect(formatDuration(15)).toBe("15s");
    expect(formatDuration(75)).toBe("1:15");
  });
  it("never invents numbers for missing metrics", () => {
    expect(formatNumber(null)).toBe("—");
    expect(formatNumber(undefined)).toBe("—");
    expect(formatNumber(0)).toBe("0");
  });
  it("describes relative time", () => {
    const now = new Date("2026-01-01T12:00:00Z");
    expect(timeAgo("2026-01-01T11:00:00Z", now)).toBe("1h ago");
    expect(timeAgo("2026-01-01T12:05:00Z", now)).toBe("in 5m");
  });
});
