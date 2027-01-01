// Spalten der Titelliste an die Breite anpassen: passt nicht alles hin,
// verschwinden zuerst die unwichtigsten, statt dass die letzte abgeschnitten
// wird. Reicht das nicht, werden Titel und Kuenstler schmaler, erst ganz zum
// Schluss geht auch die Dauer. Titel, Kuenstler, BPM und Tonart bleiben immer.
export const HIDE_ORDER = ['comment', 'mtime', 'album_artist', 'ext', 'folder', 'bitrate', 'lufs', 'album', 'genre', 'energy']

/**
 * @param {string[]} keys    sichtbar geschaltete Spalten
 * @param {object} widths    Breite je Spalte
 * @param {number} avail     Platz in px (0 = noch unbekannt)
 * @param {number} fixed     feste Breite daneben (Rand, Zusatzspalten)
 * @param {number} perCol    Zusatz je Spalte (Griff zum Verbreitern)
 * @param {string} keep      nie ausblenden (Spalte, nach der sortiert wird)
 * @returns {string[]} Spalten, die gerade keinen Platz haben
 */
export function columnsToHide(keys, widths, avail, fixed = 0, perCol = 0, keep = '') {
  if (!(avail > 0)) return []
  let need = fixed + keys.reduce((n, k) => n + (widths[k] ?? 0) + perCol, 0)
  const hidden = []
  for (const k of HIDE_ORDER) {
    if (need <= avail) break
    if (!keys.includes(k) || k === keep) continue
    hidden.push(k)
    need -= (widths[k] ?? 0) + perCol
  }
  if (need - reserve(keys, widths) > avail && keys.includes('duration') && keep !== 'duration') hidden.push('duration')
  return hidden
}

// So schmal duerfen sie werden: der Reihe nach, bis es passt
const SQUEEZE = [['title', 150], ['artist', 96], ['title', 120], ['artist', 76]]

function reserve(keys, widths) {
  const s = squeeze(keys, widths, Infinity)
  return -(s.title + s.artist)
}

/**
 * Fehlenden Platz auf Titel und Kuenstler verteilen.
 * @returns {{title: number, artist: number}} Aenderung der Breite (0 oder negativ)
 */
export function squeeze(keys, widths, missing) {
  const out = { title: 0, artist: 0 }
  for (const [k, min] of SQUEEZE) {
    if (!(missing > 0)) break
    if (!keys.includes(k)) continue
    const give = Math.min(missing, Math.max(0, (widths[k] ?? 0) + out[k] - min))
    out[k] -= give
    missing -= give
  }
  return out
}
