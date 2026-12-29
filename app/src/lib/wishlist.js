// Wunschliste: Gruppen und Angaben, die nur aus den Daten folgen (testbar).
import { keyCompat } from './keys.js'
import { tempoMatch } from './beatsync.js'

const LOADING = new Set(['neu', 'laedt', 'analysiert'])

/** Nach Zustand gruppiert; in jeder Gruppe der aelteste Wunsch zuerst. */
export function groupWishes(list) {
  const g = { ready: [], loading: [], failed: [] }
  for (const w of list ?? []) {
    if (w.status === 'bereit') g.ready.push(w)
    else if (LOADING.has(w.status)) g.loading.push(w)
    else g.failed.push(w)
  }
  return g
}

/** Passt der Titel nach dem laufenden? Nur wenn Tonart UND Tempo bekannt sind und passen. */
export function fitsNow(cur, t) {
  if (!cur?.key || !t?.key || !cur.bpm || !t.bpm) return false
  const lvl = keyCompat(cur.key, t.key).level
  return (lvl === 'same' || lvl === 'good') && !!tempoMatch(cur.bpm, t.bpm, 0.08)
}

/** Unix-Sekunden -> "gerade eben", "vor 12 min", "vor 2 h" */
export function ago(ts, nowMs = Date.now()) {
  if (!ts) return ''
  const min = Math.floor((nowMs / 1000 - ts) / 60)
  if (min < 1) return 'gerade eben'
  if (min < 60) return `vor ${min} min`
  if (min < 60 * 24) return `vor ${Math.floor(min / 60)} h`
  const d = Math.floor(min / 1440)
  return d === 1 ? 'gestern' : `vor ${d} Tagen`
}

/** Stand eines erledigten Wunsches in Worten */
export function doneText(d) {
  switch (d.state) {
    case 'playing':  return 'läuft gerade'
    case 'played':   return 'gespielt'
    case 'queued':   return d.in_sec >= 60 ? `kommt in etwa ${Math.round(d.in_sec / 60)} min` : 'kommt gleich'
    case 'rejected': return 'abgelehnt'
    case 'removed':  return 'wieder aus der Warteschlange genommen'
    default:         return 'angenommen'
  }
}
