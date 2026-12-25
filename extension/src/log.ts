/** Prefixed console logging. Filter DevTools console by "RJ-spice". */

const PREFIX = "%c[RJ-spice]";
const STYLE = "color:#1db954;font-weight:bold";

export const log = {
  info: (...args: unknown[]) => console.log(PREFIX, STYLE, ...args),
  warn: (...args: unknown[]) => console.warn(PREFIX, STYLE, ...args),
  error: (...args: unknown[]) => console.error(PREFIX, STYLE, ...args),
};
