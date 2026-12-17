import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SafeMarkdown } from "@/components/common/SafeMarkdown";
import { validateChartSpec } from "@/lib/chartUtils";
import { buildSafeCsvContent, sanitizeCsvCell } from "@/lib/exportCsv";

afterEach(() => {
  cleanup();
});

describe("Frontend Security Guards", () => {
  it("strips raw HTML injection and blocks javascript: URIs in SafeMarkdown", () => {
    const untrusted =
      'Total revenue is **$215,956.20**. <script>alert(1)</script><img src="x" onerror="alert(2)"> [Exploit](javascript:alert(3)) [Safe Docs](https://example.com)';
    const { container } = render(<SafeMarkdown content={untrusted} />);

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();

    const links = Array.from(container.querySelectorAll("a"));
    expect(links).toHaveLength(1);
    expect(links[0].getAttribute("href")).toBe("https://example.com");
    expect(links[0].getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByText("Exploit").tagName).toBe("SPAN");
  });

  it("neutralizes CSV formula injection payloads while preserving negative numbers", () => {
    expect(sanitizeCsvCell("=CMD|'/C calc'!A0")).toBe("'=CMD|'/C calc'!A0");
    expect(sanitizeCsvCell("+SUM(A1:A2)")).toBe("'+SUM(A1:A2)");
    expect(sanitizeCsvCell("-10+20")).toBe("'-10+20");
    expect(sanitizeCsvCell("@IMPORTXML()")).toBe("'@IMPORTXML()");
    expect(sanitizeCsvCell(-2719)).toBe("-2719");

    const csv = buildSafeCsvContent(
      ["product", "profit"],
      [{ product: "=HYPERLINK(\"http://evil\")", profit: -2719 }],
    );
    expect(csv).toContain("\"'=HYPERLINK(\"\"http://evil\"\")\",-2719");
  });

  it("sanitizes unsafe Plotly layout/trace fields while keeping verified data intact", () => {
    const cleaned = validateChartSpec({
      chart_type: "bar",
      title: "Revenue by Region",
      subtitle: null,
      data: [
        {
          type: "bar",
          x: ["North", "West"],
          y: [215956.2, 30680.25],
          onload: "alert(1)",
          imageUrl: "https://evil.example/track.png",
        },
      ],
      layout: {
        images: [{ source: "https://evil.example/bg.png" }],
        xaxis: { title: "region" },
      },
      source_columns: ["region", "total_revenue"],
      point_count: 2,
    });

    expect(cleaned).not.toBeNull();
    expect(cleaned?.data[0].x).toEqual(["North", "West"]);
    expect(cleaned?.data[0].y).toEqual([215956.2, 30680.25]);
    expect(cleaned?.data[0]).not.toHaveProperty("onload");
    expect(cleaned?.data[0]).not.toHaveProperty("imageUrl");
    expect(cleaned?.layout).not.toHaveProperty("images");

    expect(validateChartSpec(null)).toBeNull();
  });
});
