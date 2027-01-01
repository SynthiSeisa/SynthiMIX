// Verzeichnis fuer die Suche in den Einstellungen. Jeder Eintrag nennt Bereich
// (tab), Gruppe und Beschriftung, wie sie in Settings.svelte stehen, dazu
// Woerter, nach denen man sonst sucht. tests/settingsIndex.test.mjs prueft,
// dass keine Einstellung fehlt und jede Beschriftung noch stimmt.
//   fine: liegt unter "Feineinstellungen"   svc: Karte unter "Dienste"
const T = (tab, group, items, extra = {}) => items.map(([label, words = '']) => ({ tab, group, label, words, ...extra }))

export const SETTINGS_INDEX = [
  ...T('playback', 'Ausgabe', [
    ['Ausgabegerät', 'audio soundkarte interface kopfhörer box lautsprecher ton'],
    ['Lautstärke', 'volume laut leise'],
  ]),
  ...T('playback', 'Sanft bedienen', [
    ['Pause ausblenden', 'fade stopp'],
    ['Lautstärke glätten', 'sprung gleiten'],
  ]),
  ...T('playback', 'Normalisierung', [
    ['Lautstärke angleichen', 'lufs gleich laut pegel normalisieren'],
    ['Ziel-Lautstärke', 'lufs pegel'],
    ['Beim Übergang angleichen', 'lautstärke pegel'],
  ]),
  ...T('playback', 'BPM-Schätzung', [['BPM beim Abspielen analysieren', 'tempo takt messen']]),
  ...T('playback', 'Queue-Ende', [['Wenn die Warteschlange leer ist', 'radio wiederholen auto-mix automatisch weiter stopp']]),

  ...T('fade', 'Übergänge', [
    ['Länge in Takten', 'crossfade überblenden mischen dauer'],
    ['Dauer', 'crossfade überblenden sekunden'],
    ['Intelligenter Fade', 'crossfade smart stille überspringen'],
    ['Auf den Takt mischen', 'beat sync beatmatching'],
    ['DJ-Modus', 'drop mix automatisch'],
  ]),
  ...T('fade', 'Länge und Kurve', [
    ['Messen in', 'takte sekunden einheit'],
    ['Lautstärkeverlauf', 'kurve crossfade'],
  ], { fine: true }),
  ...T('fade', 'Intro und Outro', [
    ['Intro überspringen', 'anfang'],
    ['Outro-Start', 'ende früher'],
  ], { fine: true }),
  ...T('fade', 'Takt und Tempo', [
    ['Tempo angleichen', 'bpm geschwindigkeit pitch'],
    ['Tempo angleichen bis', 'bpm prozent'],
    ['Auf Phrasen einrasten', 'takte drop'],
    ['Bass tauschen (EQ)', 'equalizer tiefen'],
  ], { fine: true }),
  ...T('fade', 'DJ-Effekte', [['Wie oft', 'double drop cut effekt häufigkeit']], { fine: true }),

  ...T('download', 'Speicherort', [['Speicherort', 'download ordner ziel wählen']]),
  ...T('download', 'Aufräumen', [['Download-Reste (Titelbilder, abgebrochene Downloads, Rohdateien)', 'müll löschen cover']]),
  ...T('download', 'Dateiname', [['Dateiname', 'format benennen künstler titel']]),
  ...T('download', 'Playlist-Download', [
    ['In eigenem Ordner speichern', 'playlist unterordner'],
    ['Gleichzeitige Downloads', 'parallel anzahl schneller'],
  ]),
  ...T('download', 'Lautstärke beim Download', [
    ['Schon beim Laden angleichen', 'lautstärke lufs normalisieren rekordbox'],
    ['Ziel-Lautstärke', 'lufs pegel'],
    ['Höchste Spitze (True Peak)', 'übersteuern clipping dbtp'],
  ]),
  ...T('download', 'Verfolgte Playlists und Kanäle', [['Verfolgte Playlists und Kanäle', 'abo youtube spotify neue titel automatisch laden']]),

  ...T('services', 'Dienste', [['yt-dlp', 'youtube soundcloud version update']], { svc: 'ytdlp' }),
  ...T('services', 'Dienste', [['ffmpeg', 'umwandeln mp3 version update']], { svc: 'ffmpeg' }),
  ...T('services', 'Dienste', [['Spotify', 'client-id client-secret schlüssel zugang']], { svc: 'spotify' }),
  ...T('services', 'Dienste', [['Last.fm', 'api-key schlüssel genre radio']], { svc: 'lastfm' }),
  ...T('services', 'Dienste', [['AcoustID', 'application-key fpcalc titel erkennen fingerabdruck schlüssel']], { svc: 'acoustid' }),
  ...T('services', 'Dienste', [
    ['yt-dlp und ffmpeg automatisch aktuell halten', 'update'],
    ['Jetzt nach neuen Versionen suchen', 'update yt-dlp ffmpeg'],
  ]),

  ...T('look', 'Theme', [['Farben', 'dunkel hell dark light design aussehen']]),
  ...T('look', 'Dichte', [['Bibliothek und Warteschlange', 'kompakt komfortabel zeilenhöhe größe schrift']]),
  ...T('look', 'Player', [['Lautheit (LUFS) anzeigen', 'lautstärke pegel']]),
  ...T('look', 'Tonart', [
    ['Schreibweise', 'camelot key musikalisch'],
    ['Vorschau', 'camelot key'],
  ]),

  ...T('system', 'Daten', [['Speicherort', 'daten ordner portabel usb umziehen']]),
  ...T('system', 'Sicherung', [['Alles in eine Datei sichern', 'backup wiederherstellen exportieren umzug']]),
  ...T('system', 'Diagnose', [['Geht etwas nicht (Waveform, Einlesen, Sortieren)?', 'fehler prüfen bericht hilfe problem']]),
  ...T('system', 'Updates', [['Updates', 'version neue synthimix aktualisieren']]),
  ...T('system', 'Bibliothek', [
    ['Bibliothek', 'musikordner hinzufügen entfernen ausschließen überwachen'],
    ['Auto-Scan', 'einlesen automatisch neue dateien intervall'],
    ['Unterordner beim Scannen einschließen', 'einlesen'],
    ['Laufwerk gewechselt?', 'festplatte buchstabe umstellen pfad fehlende titel'],
  ]),
  ...T('system', 'Konfiguration', [['Einstellungen', 'exportieren importieren json']]),

  ...T('remote', 'Handy-Dienste', [['Beim Start die zuletzt eingeschalteten wieder starten', 'autostart server']]),
  ...T('remote', 'Fernbedienung', [['Fernbedienung', 'handy qr code wlan steuern link remote']]),

  ...T('wishes', 'Musikwünsche', [['Musikwünsche', 'gäste handy qr code wunschliste starten']]),
  ...T('wishes', 'Regeln für Gäste', [['Offene Wünsche pro Person', 'limit anzahl begrenzen musikwünsche']]),
  ...T('wishes', 'Zettel zum Ausdrucken', [['Zettel zum Ausdrucken', 'qr code drucken wlan adresse musikwünsche']]),

  ...T('info', 'Was ist neu', [['Was ist neu', 'änderungen changelog version']]),
  ...T('info', 'Einrichtung', [['Assistent', 'einrichtung starten erster start']]),
  ...T('info', 'Tastenkürzel', [['Tastenkürzel', 'tastatur shortcut strg leertaste']]),
  ...T('info', 'Medientasten', [['Medientasten', 'tastatur play pause']]),
  ...T('info', 'Radio', [['Radio', 'automatisch nachfüllen auto-mix']]),
]

const norm = (s) => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ß/g, 'ss')

/**
 * @param {string} query
 * @param {Record<string,string>} tabLabels  Name je Bereich (zaehlt mit)
 * @returns Treffer, beste zuerst; jedes Wort der Suche muss vorkommen
 */
export function searchSettings(query, tabLabels = {}) {
  const words = norm(query).split(/\s+/).filter(Boolean)
  if (!words.length) return []
  const hits = []
  for (const e of SETTINGS_INDEX) {
    const label = norm(e.label), rest = norm(`${e.group} ${tabLabels[e.tab] ?? ''} ${e.words}`)
    let score = 0
    for (const w of words) {
      if (label.startsWith(w)) score += 4
      else if (label.split(/[\s(/-]+/).some(p => p.startsWith(w))) score += 3
      else if (label.includes(w)) score += 2
      else if (rest.includes(w)) score += 1
      else { score = -1; break }
    }
    if (score > 0) hits.push({ e, score })
  }
  return hits.sort((a, b) => b.score - a.score).map(h => h.e)   // gleich gut: Reihenfolge der Seite
}
