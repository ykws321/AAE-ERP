import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { getJson, watchView } from "./api";

const assign = vi.fn();

beforeEach(() => {
  assign.mockClear();
  vi.stubGlobal("location", { ...window.location, assign });
  window.localStorage.clear();
});

afterEach(() => vi.unstubAllGlobals());

const answer = (status: number, body: object) =>
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );

test("просмотр кончился на сервере: экран грузится заново", async () => {
  answer(409, { error: "view_over" });
  await expect(getJson("/api/v1/orders")).rejects.toMatchObject({ code: "view_over" });
  expect(assign).toHaveBeenCalledWith("/");
  expect(window.localStorage.getItem("aae-view-changed")).toBeTruthy();
});

test("другой отказ 409 экран не перезагружает", async () => {
  answer(409, { error: "own_login" });
  await expect(getJson("/api/v1/orders")).rejects.toMatchObject({ code: "own_login" });
  expect(assign).not.toHaveBeenCalled();
});

test("другая вкладка узнаёт о просмотре через хранилище", () => {
  const stop = watchView();
  window.dispatchEvent(new StorageEvent("storage", { key: "aae-rail" }));
  expect(assign).not.toHaveBeenCalled();
  window.dispatchEvent(new StorageEvent("storage", { key: "aae-view-changed" }));
  expect(assign).toHaveBeenCalledTimes(1);
  stop();
  window.dispatchEvent(new StorageEvent("storage", { key: "aae-view-changed" }));
  expect(assign).toHaveBeenCalledTimes(1);
});
