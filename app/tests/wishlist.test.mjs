import { test } from 'node:test'
import assert from 'node:assert/strict'
import { groupWishes, fitsNow, ago, doneText } from '../src/lib/wishlist.js'

test('Gruppen behalten die Reihenfolge der Wuensche', () => {
  const g = groupWishes([{ id: 1, status: 'bereit' }, { id: 2, status: 'laedt' }, { id: 3, status: 'bereit' },
                         { id: 4, status: 'fehler' }, { id: 5, status: 'analysiert' }, { id: 6, status: 'neu' }])
  assert.deepEqual(g.ready.map(w => w.id), [1, 3])
  assert.deepEqual(g.loading.map(w => w.id), [2, 5, 6])
  assert.deepEqual(g.failed.map(w => w.id), [4])
})

test('passt jetzt nur bei passender Tonart und nahem Tempo', () => {
  const cur = { key: 'Am', bpm: 126 }
  assert.equal(fitsNow(cur, { key: 'Em', bpm: 128 }), true)
  assert.equal(fitsNow(cur, { key: 'C', bpm: 126 }), true)
  assert.equal(fitsNow(cur, { key: 'F♯m', bpm: 126 }), false)
  assert.equal(fitsNow(cur, { key: 'Am', bpm: 98 }), false)
  assert.equal(fitsNow(cur, { key: 'Am' }), false)
  assert.equal(fitsNow(null, { key: 'Am', bpm: 126 }), false)
})

test('Zeitangaben und Stand in Worten', () => {
  const now = 1_000_000_000_000, s = now / 1000
  assert.equal(ago(s - 20, now), 'gerade eben')
  assert.equal(ago(s - 720, now), 'vor 12 min')
  assert.equal(ago(s - 7300, now), 'vor 2 h')
  assert.equal(ago(s - 90000, now), 'gestern')
  assert.equal(doneText({ state: 'queued', in_sec: 480 }), 'kommt in etwa 8 min')
  assert.equal(doneText({ state: 'queued', in_sec: 20 }), 'kommt gleich')
  assert.equal(doneText({ state: 'removed' }), 'wieder aus der Warteschlange genommen')
})
