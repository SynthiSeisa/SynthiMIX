// Spalten der Titelliste an die Breite anpassen: passt nicht alles hin,
// verschwinden zuerst die unwichtigsten, statt dass die letzte abgeschnitten
// wird. Titel, Kuenstler, Dauer, BPM und Tonart bleiben immer.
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
  return hidden
}
