import { describe, expect, it, vi } from "vitest";
import { ApiError, withCheckoutQueue } from "../api/client";

const queued = (retryAfter?: number) =>
  new ApiError(429, "CHECKOUT_QUEUE", "Forte affluence", undefined, retryAfter);

describe("checkout waiting room", () => {
  it("sends the same attempt again after the announced delay", async () => {
    const send = vi
      .fn()
      .mockRejectedValueOnce(queued(4))
      .mockRejectedValueOnce(queued())
      .mockResolvedValue({ order_id: 7 });
    const waits: number[] = [];
    const sleep = vi.fn().mockResolvedValue(undefined);
    await expect(
      withCheckoutQueue(send, (s) => waits.push(s), 20, sleep),
    ).resolves.toEqual({ order_id: 7 });
    expect(send).toHaveBeenCalledTimes(3);
    expect(waits).toEqual([4, 3]); // missing Retry-After: 3 s
    expect(sleep).toHaveBeenNthCalledWith(1, 4000);
  });

  it("never retries another error", async () => {
    const send = vi
      .fn()
      .mockRejectedValue(new ApiError(409, "OUT_OF_STOCK", "Épuisé"));
    await expect(
      withCheckoutQueue(send, vi.fn(), 20, vi.fn()),
    ).rejects.toMatchObject({ code: "OUT_OF_STOCK" });
    expect(send).toHaveBeenCalledOnce();
  });

  it("gives up after the allowed attempts", async () => {
    const send = vi.fn().mockRejectedValue(queued(2));
    await expect(
      withCheckoutQueue(send, vi.fn(), 3, vi.fn().mockResolvedValue(undefined)),
    ).rejects.toMatchObject({ code: "CHECKOUT_QUEUE" });
    expect(send).toHaveBeenCalledTimes(3);
  });
});
