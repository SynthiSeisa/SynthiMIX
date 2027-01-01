import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pickShuffle, advanceShuffle } from '../src/lib/shuffle.js'

const Q = (...names) => names.map(n => ({ path: n.replace('*', ''), played: n.endsWith('*') }))
const leer = { cur: null, next: '', then: '' }

test('zieht nie den laufenden, einen kaputten oder den uebersprungenen Titel', () => {
  for (let k = 0; k < 20; k++) assert.equal(pickShuffle(Q('a', 'b', 'c', 'd'), 0, new Set(['b']), 'c', () => k / 20), 'd')
  assert.equal(pickShuffle(Q('a'), 0), '')
})

test('noch nicht gespielte zuerst, sind alle gespielt von vorn', () => {
  for (let k = 0; k < 20; k++) assert.equal(pickShuffle(Q('a', 'b*', 'c', 'd*'), 0, new Set(), '', () => k / 20), 'c')
  assert.notEqual(pickShuffle(Q('a', 'b*', 'c*'), 0), '')
})

test('der angekuendigte Titel danach rueckt wirklich nach', () => {
  const q = Q('a', 'b', 'c', 'd', 'e')
  let s = advanceShuffle(leer, q, 0)
  for (let k = 0; k < 4; k++) {
    const { next, then } = s
    assert.notEqual(next, then)
    q.find(t => t.path === s.cur).played = true
    s = advanceShuffle(s, q, q.findIndex(t => t.path === next))
    assert.equal(s.cur, next)
    if (then) assert.equal(s.next, then)
  }
})

test('bleibt stehen, solange sich nichts aendert, und zieht neu, wenn ein Titel fehlt', () => {
  const q = Q('a', 'b', 'c', 'd', 'e')
  const s = advanceShuffle(leer, q, 0)
  assert.deepEqual(advanceShuffle(s, q, 0), s)
  const ohne = q.filter(t => t.path !== s.then)
  const n = advanceShuffle(s, ohne, 0)
  assert.equal(n.next, s.next)
  assert.ok(n.then && n.then !== s.then && n.then !== n.next)
  const ohneNext = advanceShuffle(s, q.filter(t => t.path !== s.next), 0)
  assert.equal(ohneNext.next, s.then)
})

test('letzter und einziger Titel', () => {
  assert.deepEqual(advanceShuffle(leer, Q('a', 'b'), 0), { cur: 'a', next: 'b', then: '' })
  assert.deepEqual(advanceShuffle(leer, Q('a'), 0), { cur: 'a', next: '', then: '' })
  assert.deepEqual(advanceShuffle(leer, [], -1), { cur: '', next: '', then: '' })
})
