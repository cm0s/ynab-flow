/** Where a fixed popover anchored to an element goes so that it stays entirely inside the window. */

export interface Box { top: number; bottom: number; left: number }
export interface Size { width: number; height: number }
export interface Placement {
  side: 'below' | 'above';
  /** Set for "below"; for "above" the popover is pinned by its bottom edge so its height can shrink. */
  top?: number;
  bottom?: number;
  left: number;
  maxHeight: number;
}

/** Distance kept from the window edges, and between the anchor and the popover. */
export const EDGE = 8;
export const GAP = 4;

/**
 * Below the anchor when the popover fits there or there is at least as much room as above; above otherwise.
 * Its height is capped to the room on that side (its content scrolls beyond) and it never leaves the window sideways.
 */
export function placePopover(anchor: Box, viewport: Size, popover: Size): Placement {
  const below = Math.max(0, viewport.height - anchor.bottom - GAP - EDGE);
  const above = Math.max(0, anchor.top - GAP - EDGE);
  const left = Math.max(EDGE, Math.min(anchor.left, viewport.width - popover.width - EDGE));
  if (popover.height <= below || below >= above) {
    return { side: 'below', top: anchor.bottom + GAP, left, maxHeight: below };
  }
  return { side: 'above', bottom: viewport.height - anchor.top + GAP, left, maxHeight: above };
}

/** Whether the anchor can still be seen inside its clipping area (the window, or a scrolling table). */
export function anchorVisible(anchor: Box, clip: { top: number; bottom: number }): boolean {
  return anchor.bottom > clip.top && anchor.top < clip.bottom;
}
