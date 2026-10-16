import { describe, expect, it } from "vitest";

import { buildFormData, inputLimitError, textSnapshot } from "./forms.svelte.js";

describe("forms", () => {
  const limits = { maxText: 1000, maxImages: 4 };

  it("reports text before image limits and passes within both", () => {
    expect(inputLimitError({ ...limits, textLength: 1001, imageCount: 9 })).toBe(
      "텍스트는 최대 1,000자까지 입력할 수 있습니다."
    );
    expect(inputLimitError({ ...limits, textLength: 10, imageCount: 5 })).toBe(
      "이미지는 최대 4장까지 업로드할 수 있습니다."
    );
    expect(inputLimitError({ ...limits, textLength: 1000, imageCount: 4 })).toBe("");
  });

  it("backs up only the listed text fields", () => {
    const form = { pageTitle: "제목", text: "본문", images: ["file"], draftId: "d1" };
    expect(textSnapshot(form, ["pageTitle", "text"])).toEqual({ pageTitle: "제목", text: "본문" });
  });

  it("skips empty values and keeps the first representative image", () => {
    const image = new File(["a"], "a.png", { type: "image/png" });
    const rep = new File(["b"], "b.png", { type: "image/png" });
    const body = buildFormData({ page_title: "문서", instruction: null }, { images: [image], representative: [rep] });
    expect(body.get("page_title")).toBe("문서");
    expect(body.has("instruction")).toBe(false);
    expect(body.getAll("images")).toHaveLength(1);
    expect(body.get("representative_image").name).toBe("b.png");
  });
});
