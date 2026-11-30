// True when a scroll container is at (or within `slack` px of) its bottom, i.e. the operator is
// following the newest message rather than reading older ones.
export function isNearBottom(el: { scrollHeight: number; scrollTop: number; clientHeight: number }, slack = 40): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= slack;
}
