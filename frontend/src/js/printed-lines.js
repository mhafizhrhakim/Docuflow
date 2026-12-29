/**
 * Straight lines in a grey picture (0 dark … 255 light), asked for in points.
 * A line differs from the paper on both of its sides, so the edge of a shaded
 * header does not count, and a white line on a dark header does. ``low`` and
 * ``high`` keep the search out of words next to it: the strokes of "H" are as
 * straight as a short line.
 */
export function createLineReader({ width, height, light, scale }) {
  const REACH = 5;
  const CONTRAST = 24;
  const value = (x, y) => (x < 0 || y < 0 || x >= width || y >= height ? 255 : light[y * width + x]);
  return (kind, at, from, to, { low: least = -Infinity, high: most = Infinity, slack = 5 } = {}) => {
    const vertical = kind === "v";
    const low = Math.round(Math.min(from, to) * scale);
    const high = Math.round(Math.max(from, to) * scale);
    const margin = Math.round((high - low) * 0.05);
    const samples = [];
    const step = Math.max(1, Math.floor((high - low - 2 * margin) / 60));
    for (let along = low + margin; along <= high - margin; along += step) samples.push(along);
    if (!samples.length) return false;
    const centre = Math.round(at * scale);
    const inReach = (across) => across >= least * scale && across <= most * scale;
    const wide = Math.round(slack * scale);
    for (let offset = 0; offset <= wide * 2; offset += 1) {
      const across = centre + (offset % 2 ? -1 : 1) * Math.ceil(offset / 2);
      if (!inReach(across)) continue;
      let dark = 0;
      let bright = 0;
      samples.forEach((along) => {
        const here = vertical ? value(across, along) : value(along, across);
        const before = vertical ? value(across - REACH, along) : value(along, across - REACH);
        const after = vertical ? value(across + REACH, along) : value(along, across + REACH);
        if (before - here > CONTRAST && after - here > CONTRAST) dark += 1;
        else if (here - before > CONTRAST && here - after > CONTRAST) bright += 1;
      });
      if (Math.max(dark, bright) >= samples.length * 0.85) return true;
    }
    return false;
  };
}
