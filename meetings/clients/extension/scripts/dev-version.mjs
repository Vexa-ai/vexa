// The manifest version of a dev build, from the time it was built: 0.<month><day>.<hour><minute>.<second>.
// Chrome refuses a version part with a leading zero, so each part is a plain number (00:05 is 5, 13:07 is 1307).
const pad = (n) => String(n).padStart(2, '0');

export function devVersion(now) {
  return `0.${now.getMonth() + 1}${pad(now.getDate())}.${now.getHours() * 100 + now.getMinutes()}.${now.getSeconds()}`;
}
