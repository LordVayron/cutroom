import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("brand folder creation", () => {
  it.each([
    ["an unselected file", new File([], ""), false],
    ["a selected PNG", new File(["png"], "logo.png", { type: "image/png" }), true],
    ["a selected empty file", new File([], "empty.png", { type: "image/png" }), true],
  ])("handles %s", async (_description, watermark, expectedFile) => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);
    const form = new FormData();
    form.set("name", "Brand");
    form.set("watermark", watermark);

    await api.createBrandFolder(form);

    const body = fetchMock.mock.calls[0][1].body as FormData;
    expect(body.get("name")).toBe("Brand");
    expect(body.has("watermark")).toBe(expectedFile);
    if (expectedFile) expect((body.get("watermark") as File).name).toBe(watermark.name);
  });
});
