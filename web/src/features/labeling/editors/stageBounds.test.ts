import { expect, it } from "vitest";

import { stageBounds } from "./stageBounds";

it.each([
  [414, 155.390625, 690, 377],
  [14.5, 191, 355.25, 489],
  [-5.5, -8.25, 597, 573.75],
  [0, 0, 720, 480],
])(
  "aligns the center at %f, %f without clipping the image",
  (x, y, width, height) => {
    const stage = stageBounds(x, y, width, height);
    for (const [origin, inset, extent, available] of [
      [x, stage.left, stage.width, width],
      [y, stage.top, stage.height, height],
    ]) {
      expect(Number.isInteger(origin + inset)).toBe(true);
      expect(Number.isInteger(origin + inset + extent / 2)).toBe(true);
      expect(inset).toBeGreaterThanOrEqual(0);
      expect(inset + extent).toBeLessThanOrEqual(available);
      expect(available - extent).toBeLessThan(3);
    }
  },
);
