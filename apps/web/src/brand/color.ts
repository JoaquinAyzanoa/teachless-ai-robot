export function brandColor(token: `--${string}`) {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}
