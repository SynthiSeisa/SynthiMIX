import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { SETTINGS_INDEX, searchSettings } from '../src/lib/settingsIndex.js'

// Die Seite in ihre Bereiche zerlegen: { tab: Quelltext }
const src = fs.readFileSync(new URL('../src/components/Settings.svelte', import.meta.url), 'utf8')
const parts = src.split(/\{(?:#if|:else if) tab === '(\w+)'\}\r?\n/)
const tabs = {}
for (let i = 1; i < parts.length; i += 2) tabs[parts[i]] = parts[i + 1].split('<style>')[0]
const texts = (html, re) => [...html.matchAll(re)].map(m => m[1].trim()).filter(Boolean)

test('jede Einstellung ist ueber die Suche zu finden', () => {
  assert.equal(Object.keys(tabs).length, 9)
  const missing = []
  for (const [tab, html] of Object.entries(tabs)) {
    const known = new Set(SETTINGS_INDEX.filter(e => e.tab === tab).flatMap(e => [e.label, e.group]))
    for (const t of [...texts(html, /class="lbl"[^>]*>([^<{]+)<\/span>/g), ...texts(html, /class="group-title">([^<{]+)</g)])
      if (!known.has(t)) missing.push(`${tab}: ${t}`)
  }
  // Felder in den Karten unter "Dienste" findet man ueber die Karte selbst
  const inCards = ['Version', 'Client-ID', 'Client-Secret', 'API-Key', 'Programm fpcalc', 'Application-Key']
  // Was in "Funktionen" steht, ist eine Aufzaehlung, keine Einstellung
  assert.deepEqual(missing.filter(m => !inCards.some(c => m.startsWith('services: ' + c)) && m !== 'remote: Funktionen'), [])
})

test('jede Beschriftung im Verzeichnis steht noch auf der Seite', () => {
  for (const e of SETTINGS_INDEX) assert.ok(tabs[e.tab]?.includes(e.label), `${e.tab}: ${e.label}`)
})

test('beste Treffer zuerst, alle Woerter muessen vorkommen', () => {
  assert.equal(searchSettings('lautstärke')[0].label, 'Lautstärke')
  assert.equal(searchSettings('LAUTSTARKE')[0].label, 'Lautstärke')     // ohne Umlaut getippt
  assert.equal(searchSettings('dunkel')[0].label, 'Farben')
  assert.equal(searchSettings('wünsche person')[0].label, 'Offene Wünsche pro Person')
  assert.equal(searchSettings('qr', { remote: 'Remote' }).length, 3)
  assert.deepEqual(searchSettings('gibtesnicht'), [])
  assert.deepEqual(searchSettings('   '), [])
})
