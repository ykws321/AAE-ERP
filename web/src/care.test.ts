import { describe, expect, it } from "vitest";
import { cardDeals, claimRows, claimStart, sampleRows } from "./care";
import { t } from "./strings";
import type { Claim, Deal, SampleRequest } from "./types";

const sample = (over: Partial<SampleRequest>) =>
  ({
    id: 1,
    status: "requested",
    result: "",
    created_at: "2026-12-01T10:00:00Z",
    issued_at: null,
    done_at: null,
    lines: [{ name: "Глазурь белая" }, { name: "Начинка вишня" }],
    ...over,
  }) as SampleRequest;

const claim = (over: Partial<Claim>) =>
  ({
    id: 7,
    status: "check",
    decision: "",
    product: { id: 3, name: "Глазурь белая" },
    problem: "Комки",
    created_at: "2026-12-02T10:00:00Z",
    late: false,
    ...over,
  }) as Claim;

describe("образцы и претензии в карточке клиента", () => {
  it("заявка: товары, состояние и день последнего шага", () => {
    expect(sampleRows([sample({})])[0]).toEqual({
      id: 1,
      title: "Глазурь белая, Начинка вишня",
      facts: ["Ждёт выдачи", "01.12.2026"],
    });
    const issued = sample({ status: "issued", issued_at: "2026-12-05T10:00:00Z" });
    expect(sampleRows([issued])[0].facts).toEqual(["Выдано", "05.12.2026"]);
  });

  it("после отзыва виден отзыв, а не «Есть отзыв»", () => {
    const done = sample({
      status: "done",
      result: "good",
      issued_at: "2026-12-05T10:00:00Z",
      done_at: "2026-12-09T10:00:00Z",
    });
    expect(sampleRows([done])[0].facts).toEqual(["Подошло", "09.12.2026"]);
  });

  it("претензия: товар или суть, решение, этап, срок", () => {
    expect(claimRows([claim({ late: true })])[0]).toEqual({
      id: 7,
      title: "Глазурь белая",
      facts: ["На проверке", "02.12.2026"],
      late: true,
    });
    const closed = claim({ status: "closed", decision: "replace", product: null });
    expect(claimRows([closed])[0]).toMatchObject({
      title: "Комки",
      facts: ["Замена", "Закрыта", "02.12.2026"],
    });
  });

  it("претензия не стоит в карточке 2 раза", () => {
    const deals = [{ funnel: "complaint" }, { funnel: "new_client" }] as Deal[];
    expect(cardDeals(deals, true).map((deal) => deal.funnel)).toEqual(["new_client"]);
    expect(cardDeals(deals, false)).toHaveLength(2);
  });

  it("длинный список называет 2 имени и число остальных", () => {
    expect(t.shortList(["А", "Б"])).toBe("А, Б");
    expect(t.shortList(["А", "Б", "В", "Г"])).toBe("А, Б и ещё\u00a02");
  });
});

describe("с какого этапа открываются «Претензии»", () => {
  const counts = { accepted: 2, check: 1, decision: 1, execution: 1, closed: 4 };

  it("с этапа, где ждут этого сотрудника", () => {
    expect(claimStart(["claims.check"], counts)).toBe("check");
    expect(claimStart(["claims.execute"], counts)).toBe("execution");
    expect(claimStart(["claims.create", "claims.decide"], counts)).toBe("decision");
  });

  it("с «Принята», когда работы нет", () => {
    expect(claimStart(["claims.check"], { ...counts, check: 0 })).toBe("accepted");
    expect(claimStart([], counts)).toBe("accepted");
  });
});
