import { expect, test } from "vitest";
import { ofView } from "./viewPage";

test("страница другого вида не показана", () => {
  const page = { view: "accepted", items: [1] };
  expect(ofView(page, "accepted")).toBe(page);
  expect(ofView(page, "check")).toBeNull();
  expect(ofView(null, "check")).toBeNull();
});
