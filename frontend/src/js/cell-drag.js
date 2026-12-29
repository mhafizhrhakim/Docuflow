/**
 * v2.42 Following a drag from table cell to table cell.
 *
 * Used for picking a block of cells to merge or copy (cell-select.js) and for
 * a range to add up in Hitung (hitung-panel.js). It reports the cell under the
 * pointer and scrolls the table along near its edge; what a "cell" is and what
 * happens with it is up to the caller.
 */

const EDGE = 28;

/** The element that scrolls ``node``: the table's own box, or the page. */
export function scrollParent(node) {
  for (let parent = node?.parentElement; parent; parent = parent.parentElement) {
    const style = globalThis.getComputedStyle?.(parent);
    if (/(auto|scroll)/.test(`${style?.overflowY} ${style?.overflowX}`)
      && (parent.scrollHeight > parent.clientHeight + 1 || parent.scrollWidth > parent.clientWidth + 1)) return parent;
  }
  return document.scrollingElement;
}

/**
 * Follow the pointer after a pointerdown. ``cellAt(element)`` turns an element
 * into whatever the caller calls a cell (or null). onMove(cell, element) runs
 * when the pointer reaches another cell than the last one; onEnd(cell, moved)
 * once at the end; onCancel() when the drag is interrupted (Esc, lost pointer).
 * ``from`` is the element of the first cell when something floats over it.
 */
export function followCellDrag(event, { cellAt, same, onMove, onEnd, onCancel = () => {}, from = event.target }) {
  const start = cellAt(from);
  if (!start) return;
  const pointerId = event.pointerId;
  const scroller = scrollParent(from);
  let last = start;
  let moved = false;
  let point = { x: event.clientX, y: event.clientY };
  let timer = null;

  const look = ({ x, y }, { behindHeader = false } = {}) => {
    const element = behindHeader
      ? document.elementsFromPoint(x, y).find((candidate) => cellAt(candidate)) : document.elementFromPoint(x, y);
    const cell = element ? cellAt(element) : null;
    if (!cell || same(cell, last)) return;
    last = cell;
    moved = true;
    onMove(cell, element);
  };
  const scrollAlong = () => {
    if (!moved || !scroller) return;
    const box = scroller === document.scrollingElement
      ? { top: 0, left: 0, bottom: window.innerHeight, right: window.innerWidth } : scroller.getBoundingClientRect();
    const down = point.y > box.bottom - EDGE ? 1 : point.y < box.top + EDGE ? -1 : 0;
    const across = point.x > box.right - EDGE ? 1 : point.x < box.left + EDGE ? -1 : 0;
    if (!down && !across) return;
    scroller.scrollBy({ top: down * 14, left: across * 14 });
    // The pointer stands still while the table moves under it: look at the
    // nearest place inside the visible part (at the top, under the header
    // row that stays in place).
    look({
      x: Math.min(Math.max(point.x, box.left + 4), box.right - 22),
      y: Math.min(Math.max(point.y, box.top + 4), box.bottom - 22),
    }, { behindHeader: down < 0 });
  };
  const stop = () => {
    clearInterval(timer);
    document.removeEventListener("pointermove", move, true);
    document.removeEventListener("pointerup", up, true);
    document.removeEventListener("pointercancel", cancel, true);
    document.removeEventListener("keydown", key, true);
  };
  const move = (next) => {
    if (next.pointerId !== pointerId) return;
    if (next.buttons === 0) { cancel(); return; }
    point = { x: next.clientX, y: next.clientY };
    look(point);
    if (moved) next.preventDefault();
  };
  const up = (next) => {
    if (next.pointerId !== pointerId) return;
    stop();
    onEnd(last, moved);
  };
  const cancel = () => { stop(); onCancel(); };
  const key = (next) => {
    if (next.key !== "Escape" || !moved) return;
    next.preventDefault();
    next.stopPropagation();
    cancel();
  };
  document.addEventListener("pointermove", move, true);
  document.addEventListener("pointerup", up, true);
  document.addEventListener("pointercancel", cancel, true);
  document.addEventListener("keydown", key, true);
  timer = setInterval(scrollAlong, 40);
}
