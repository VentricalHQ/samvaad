// Version lists are newest first: by semver (a pre-release such as 2.0.0-exp.4 sits below 2.0.0), then by created_at.
// A name that is not semver (an old "v4") sorts after every semver one, by date.
type Parsed = { core: [number, number, number]; pre: string[] } | null;

function parse(v: string): Parsed {
  const m = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$/.exec(v.trim());
  return m ? { core: [Number(m[1]), Number(m[2]), Number(m[3])], pre: m[4] ? m[4].split(".") : [] } : null;
}

// Semver precedence: <0 when a is older than b.
export function compareSemver(a: string, b: string): number {
  const x = parse(a), y = parse(b);
  if (!x || !y) return x ? 1 : y ? -1 : 0; // semver beats a free-form name
  for (let i = 0; i < 3; i++) if (x.core[i] !== y.core[i]) return x.core[i] - y.core[i];
  if (!x.pre.length || !y.pre.length) return x.pre.length === y.pre.length ? 0 : x.pre.length ? -1 : 1; // a release is newer than its pre-releases
  for (let i = 0; i < Math.max(x.pre.length, y.pre.length); i++) {
    const p = x.pre[i], q = y.pre[i];
    if (p === undefined) return -1;
    if (q === undefined) return 1;
    const pn = /^\d+$/.test(p), qn = /^\d+$/.test(q);
    if (pn && qn) { if (Number(p) !== Number(q)) return Number(p) - Number(q); }
    else if (pn !== qn) return pn ? -1 : 1;
    else if (p !== q) return p < q ? -1 : 1;
  }
  return 0;
}

const time = (t: string | number | null | undefined) => {
  if (t == null) return 0;
  const n = typeof t === "number" ? t * 1000 : Date.parse(t);
  return Number.isNaN(n) ? 0 : n;
};

// A new array, newest first.
export function newestFirst<T>(items: readonly T[], version: (t: T) => string, created: (t: T) => string | number | null | undefined): T[] {
  return [...items].sort((a, b) => compareSemver(version(b), version(a)) || time(created(b)) - time(created(a)));
}
