// Zufallswiedergabe: der naechste Titel und der danach stehen vorab fest. So kann
// beim Uebergang auch die Zeile "Naechster" schon nachruecken.

/** Zufaelliger Titel (Pfad), zuerst aus den noch nicht gespielten; '' = keiner. */
export function pickShuffle(q, ci, bad = new Set(), skip = '', rnd = Math.random) {
  const cand  = [...q.keys()].filter(i => i !== ci && q[i]?.path && q[i].path !== skip && !bad.has(q[i].path))
  const fresh = cand.filter(i => !q[i].played)
  const pool  = fresh.length ? fresh : cand
  return pool.length ? q[pool[Math.floor(rnd() * pool.length)]].path : ''
}

// Gilt der vorab gezogene uebernaechste Titel noch?
function thenOk(q, ci, bad, skip, path) {
  if (!path || path === skip || bad.has(path)) return false
  const t = q.find((x, i) => i !== ci && x.path === path)
  if (!t) return false
  return !t.played || !q.some((x, i) => i !== ci && !x.played && x.path !== skip && !bad.has(x.path))
}

/**
 * Stand fortschreiben. st: { cur, next, then } (Pfade) vom letzten Mal.
 * Laeuft jetzt der vorhergesagte Titel, rueckt "then" zu "next" auf.
 */
export function advanceShuffle(st, q, ci, bad = new Set(), rnd = Math.random) {
  const cur = q[ci]?.path ?? ''
  let { next, then } = st
  const nextOk = next && !bad.has(next) && q.some((t, i) => i !== ci && t.path === next)
  if (cur !== st.cur || !nextOk) {
    next = thenOk(q, ci, bad, '', then) ? then : pickShuffle(q, ci, bad, '', rnd)
    then = ''
  }
  if (!thenOk(q, ci, bad, next, then)) then = pickShuffle(q, ci, bad, next, rnd)
  return { cur, next, then }
}
