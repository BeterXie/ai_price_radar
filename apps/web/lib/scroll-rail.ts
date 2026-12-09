export type ScrollEdgeState = {
  fadeLeft: boolean;
  fadeRight: boolean;
};

const EDGE_EPSILON = 2;

/** Compute which edges of a horizontally scrollable rail have hidden overflow. */
export function computeScrollEdgeState(
  scrollLeft: number,
  clientWidth: number,
  scrollWidth: number,
): ScrollEdgeState {
  if (!Number.isFinite(clientWidth) || !Number.isFinite(scrollWidth) || clientWidth <= 0 || scrollWidth <= clientWidth + EDGE_EPSILON) {
    return { fadeLeft: false, fadeRight: false };
  }
  const left = Math.max(0, Number.isFinite(scrollLeft) ? scrollLeft : 0);
  return {
    fadeLeft: left > EDGE_EPSILON,
    fadeRight: left + clientWidth < scrollWidth - EDGE_EPSILON,
  };
}
