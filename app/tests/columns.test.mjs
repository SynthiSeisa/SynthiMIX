import { test } from 'node:test'
import assert from 'node:assert/strict'
import { columnsToHide } from '../src/lib/columns.js'

const W = { title: 220, artist: 140, duration: 64, lufs: 60, bpm: 56, key: 64, bitrate: 60 }
const K = Object.keys(W)          // zusammen 664

test('genug Platz oder Breite noch unbekannt: nichts ausblenden', () => {
  assert.deepEqual(columnsToHide(K, W, 664), [])
  assert.deepEqual(columnsToHide(K, W, 0), [])
})

test('die unwichtigsten zuerst und nur so viele wie noetig', () => {
  assert.deepEqual(columnsToHide(K, W, 663), ['bitrate'])
  assert.deepEqual(columnsToHide(K, W, 600), ['bitrate', 'lufs'])
})

test('Rand und Griffe zaehlen mit', () => {
  assert.deepEqual(columnsToHide(K, W, 664, 16), ['bitrate'])
  assert.deepEqual(columnsToHide(K, W, 690, 0, 4), ['bitrate'])
})

test('Titel, Kuenstler, Dauer, BPM, Tonart und die Sortierspalte bleiben', () => {
  assert.deepEqual(columnsToHide(K, W, 100), ['bitrate', 'lufs'])
  assert.deepEqual(columnsToHide(K, W, 100, 0, 0, 'lufs'), ['bitrate'])
})
