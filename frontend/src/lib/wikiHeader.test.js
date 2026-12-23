import { describe, expect, it } from "vitest";

import { absolutizeWikiLinks } from "./wikiHeader.js";

/** DOM 없이 querySelectorAll, get/setAttribute만 흉내 내는 최소 노드 */
function node(attrs) {
  return {
    attrs: { ...attrs },
    getAttribute(name) {
      return this.attrs[name] ?? null;
    },
    setAttribute(name, value) {
      this.attrs[name] = value;
    },
    removeAttribute(name) {
      delete this.attrs[name];
    }
  };
}

describe("absolutizeWikiLinks", () => {
  it("points relative links and forms at the wiki", () => {
    const links = [node({ href: "/index.php/대문" }), node({ href: "#p-search" }), node({ href: "https://x.test/a" }), node({ href: "javascript:alert(1)" })];
    const forms = [node({ action: "/index.php" })];
    const root = { querySelectorAll: (selector) => (selector === "[href]" ? links : forms) };

    absolutizeWikiLinks(root, "https://sffwiki.org/");

    expect(links.map((link) => link.attrs.href)).toEqual([
      "https://sffwiki.org/index.php/대문",
      "#p-search",
      "https://x.test/a",
      undefined
    ]);
    expect(forms[0].attrs.action).toBe("https://sffwiki.org/index.php");
  });
});
