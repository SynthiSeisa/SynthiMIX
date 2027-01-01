import { test } from 'node:test'
import assert from 'node:assert/strict'
import { columnsToHide, squeeze } from '../src/lib/columns.js'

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

test('Titel, Kuenstler, BPM, Tonart und die Sortierspalte bleiben, Dauer geht zuletzt', () => {
  assert.deepEqual(columnsToHide(K, W, 400), ['bitrate', 'lufs'])   // 544, 164 davon sparen Titel und Kuenstler
  assert.deepEqual(columnsToHide(K, W, 370), ['bitrate', 'lufs', 'duration'])
  assert.deepEqual(columnsToHide(K, W, 100, 0, 0, 'lufs'), ['bitrate', 'duration'])
  assert.deepEqual(columnsToHide(K, W, 100, 0, 0, 'duration'), ['bitrate', 'lufs'])
})

test('fehlender Platz: erst der Titel, dann der Kuenstler, nie unter die Mindestbreite', () => {
  assert.deepEqual(squeeze(K, W, 0), { title: 0, artist: 0 })
  assert.deepEqual(squeeze(K, W, 50), { title: -50, artist: 0 })
  assert.deepEqual(squeeze(K, W, 100), { title: -70, artist: -30 })
  assert.deepEqual(squeeze(K, W, 999), { title: -100, artist: -64 })
  assert.deepEqual(squeeze(['title'], { title: 100 }, 50), { title: 0, artist: 0 })   // selbst schon schmaler gestellt
})
