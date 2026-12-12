// A fractional canvas origin or an odd extent puts the center between mouse
// coordinates. At a small fit scale that can move a point several source pixels.
function align(origin: number, size: number) {
  const inset = Math.ceil(origin) - origin;
  return { inset, size: Math.max(2, 2 * Math.floor((size - inset) / 2)) };
}

export function stageBounds(
  x: number,
  y: number,
  width: number,
  height: number,
) {
  const horizontal = align(x, width);
  const vertical = align(y, height);
  return {
    left: horizontal.inset,
    top: vertical.inset,
    width: horizontal.size,
    height: vertical.size,
  };
}
