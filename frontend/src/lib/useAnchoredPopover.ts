import { useCallback, useLayoutEffect, useState, type CSSProperties, type RefObject } from 'react';
import { anchorVisible, placePopover } from './popover';

const HIDDEN: CSSProperties = { visibility: 'hidden' };

/** The visible part of the anchor's nearest scrolling ancestors (the review table card), within the window. */
function clipOf(el: HTMLElement): { top: number; bottom: number } {
  let top = 0;
  let bottom = window.innerHeight;
  for (let p = el.parentElement; p; p = p.parentElement) {
    const overflow = getComputedStyle(p).overflowY;
    if (overflow === 'auto' || overflow === 'scroll' || overflow === 'hidden') {
      const r = p.getBoundingClientRect();
      top = Math.max(top, r.top);
      bottom = Math.min(bottom, r.bottom);
    }
  }
  return { top, bottom };
}

/**
 * Position style for a fixed popover anchored to an element: opens below or above, fits the window, follows the
 * anchor on scroll and resize, and calls onClose when the anchor scrolls out of view. The popover's first child
 * is its content: changes in its size (e.g. a confirmation appearing) re-place the popover.
 */
export function useAnchoredPopover(
  open: boolean, anchorRef: RefObject<HTMLElement | null>, popoverRef: RefObject<HTMLElement | null>,
  width: number, onClose: () => void,
): CSSProperties {
  const [style, setStyle] = useState<CSSProperties>(HIDDEN);

  const update = useCallback(() => {
    const anchor = anchorRef.current;
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    if (!anchorVisible(rect, clipOf(anchor))) {
      onClose();
      return;
    }
    const height = popoverRef.current?.scrollHeight ?? 0;
    const p = placePopover(rect, { width: window.innerWidth, height: window.innerHeight }, { width, height });
    setStyle({ top: p.top, bottom: p.bottom, left: p.left, maxHeight: p.maxHeight });
  }, [anchorRef, popoverRef, width, onClose]);

  useLayoutEffect(() => {
    if (!open) return;
    update();
    window.addEventListener('scroll', update, true);      // captured: the table card's own scroll counts
    window.addEventListener('resize', update);
    const content = popoverRef.current?.firstElementChild;
    const observer = content && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(update) : null;
    if (content && observer) observer.observe(content);
    return () => {
      window.removeEventListener('scroll', update, true);
      window.removeEventListener('resize', update);
      observer?.disconnect();
    };
  }, [open, update, popoverRef]);

  return open ? style : HIDDEN;
}
