/** `url` without its trailing slashes. A loop rather than /\/+$/, which
 * rescans the run of slashes from each one (quadratic on "http://x//////…"). */
export function trimTrailingSlashes(url: string): string {
  let end = url.length;
  while (end > 0 && url.charCodeAt(end - 1) === 47 /* "/" */) end--;
  return url.slice(0, end);
}
