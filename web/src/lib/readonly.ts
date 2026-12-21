/**
 * `?readonly` in the page's URL: this tab looks but never writes. It saves no reading
 * position and starts no document memory, so a tab opened to look at the app (a test,
 * a screenshot, a second window) leaves the reader's place as it was.
 */
export const READONLY = new URLSearchParams(window.location.search).has("readonly");
