<script>
  // Musikwünsche neben der Warteschlange (früher ein Fenster über der Musik)
  import { onMount } from 'svelte'
  import { slide } from 'svelte/transition'
  import { wishes, wishesDone, wishCovers, library, queue, playerState, send, notify, openSettings } from '../stores/ws.js'
  import { dur } from '../lib/motion.js'
  import { groupWishes, fitsNow, ago, doneText } from '../lib/wishlist.js'
  import PaneTabs from './PaneTabs.svelte'
  import KeyChip from './KeyChip.svelte'

  const groups = $derived(groupWishes($wishes))
  // Nur die Titel der Wünsche nachschlagen, nicht die ganze Bibliothek umbauen
  const info = $derived.by(() => {
    const want = new Set($wishes.map(w => w.path).filter(Boolean))
    const cur = $queue[$playerState.current_idx]?.path
    if (cur) want.add(cur)
    const m = new Map()
    if (want.size) for (const t of $library) if (want.has(t.path)) m.set(t.path, t)
    return m
  })
  const playing = $derived(info.get($queue[$playerState.current_idx]?.path) ?? null)

  let now = $state(Date.now())
  let showDone = $state(false)
  const askDone = () => send({ type: 'get_wishes_done' })
  onMount(() => {
    const t = setInterval(() => { now = Date.now(); askDone() }, 15000)
    return () => clearInterval(t)
  })
  // Stand der erledigten Wünsche: neu fragen, sobald sich etwas bewegt
  $effect(() => { $wishes; $queue; $playerState.current_idx; askDone() })

  // Cover einmal je fertigem Wunsch holen
  const asked = new Set()
  $effect(() => {
    for (const w of groups.ready) {
      if (asked.has(w.id) || $wishCovers[w.id] !== undefined) continue
      asked.add(w.id)
      send({ type: 'get_wish_cover', id: w.id })
    }
  })

  function reject(w) {
    send({ type: 'wish_reject', id: w.id, undo: true })
    notify(`Wunsch abgelehnt: ${w.title}`, { undo: () => send({ type: 'wish_undo', id: w.id }) })
  }
  function fmt(sec) {
    const s = Math.round(sec || 0)
    return s ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` : ''
  }
  // Ueberschrift und Zeilen stehen getrennt: waere beides in einem {#if}, risse das
  // Ende der Gruppe die letzte Zeile ohne Bewegung mit
  const glide = (node) => slide(node, { duration: dur(150) })
  const LOAD = { neu: 'wartet', laedt: 'lädt…', analysiert: 'wird analysiert…' }
</script>

{#snippet who(w)}
  <div class="who">
    {#if w.names?.length}<i class="ti ti-user"></i><b>{w.names.join(', ')}</b>{/if}
    {#if w.note}<span class="note" title={w.note}>„{w.note}“</span>{/if}
    <span class="ago">{ago(w.created_at, now)}</span>
  </div>
{/snippet}

{#snippet no(w)}
  <button class="btn btn-icon btn-sm btn-ghost" onclick={() => reject(w)} title="Ablehnen" aria-label="Wunsch ablehnen: {w.title}"><i class="ti ti-x"></i></button>
{/snippet}

<section class="wishes" aria-label="Musikwünsche">
  <div class="hdr">
    <PaneTabs />
    {#if groups.ready.length > 1}
      <button class="btn btn-sm all" onclick={() => send({ type: 'wish_accept_all' })}
              title="Alle fertig geladenen Wünsche der Reihe nach ans Ende der Warteschlange">
        <i class="ti ti-playlist-add"></i> Bereite einreihen</button>
    {/if}
  </div>

  <div class="body">
    {#if !$wishes.length}
      <div class="empty">
        <i class="ti ti-music"></i>
        <b>Keine offenen Wünsche</b>
        <span>Gäste wünschen sich Titel über den QR-Code.</span>
        <button class="btn btn-sm" onclick={() => openSettings('wishes')}>QR-Code zeigen</button>
      </div>
    {/if}

    {#if groups.ready.length}
      <h3 class="grp ok" transition:glide><i class="ti ti-check"></i> Bereit <span>{groups.ready.length}</span></h3>
    {/if}
    {#each groups.ready as w (w.id)}
      {@const t = info.get(w.path)}
      <div class="w" transition:glide>
        <div class="cv">{#if $wishCovers[w.id]}<img src={$wishCovers[w.id]} alt="" />{:else}<i class="ti ti-music"></i>{/if}</div>
        <div class="i">
          <div class="tl">
            <span class="t" title={t?.title || w.title}>{t?.title || w.title}</span>
            {#if (w.count ?? 1) > 1}<span class="chip hot" title="{w.count}× gewünscht">{w.count}×</span>{/if}
            {#if fitsNow(playing, t)}<span class="chip fit" title="Tonart und Tempo passen zum laufenden Titel"><i class="ti ti-check"></i> passt jetzt</span>{/if}
          </div>
          {#if t}
            <div class="a">
              {#if t.artist}<span class="an" title={t.artist}>{t.artist}</span>{/if}
              <span class="nums">{[fmt(t.duration_sec), t.bpm ? Math.round(t.bpm) + ' BPM' : ''].filter(Boolean).join(' · ')}</span>
              {#if t.key}<KeyChip key={t.key} src={t.key_src} />{/if}
            </div>
          {/if}
          {@render who(w)}
        </div>
        <div class="b">
          <button class="btn btn-sm" onclick={() => send({ type: 'wish_accept', id: w.id, as_next: true })}
                  title="Als Nächstes spielen, nach den schon angenommenen Wünschen"><i class="ti ti-player-track-next"></i> Als Nächster</button>
          <button class="btn btn-icon btn-sm" onclick={() => send({ type: 'wish_accept', id: w.id })}
                  title="Ans Ende der Warteschlange" aria-label="Ans Ende einreihen: {w.title}"><i class="ti ti-playlist-add"></i></button>
          {@render no(w)}
        </div>
      </div>
    {/each}

    {#if groups.loading.length}
      <h3 class="grp" transition:glide><i class="ti ti-download"></i> Wird geladen <span>{groups.loading.length}</span></h3>
    {/if}
    {#each groups.loading as w (w.id)}
      <div class="w small" transition:glide>
        <div class="i">
          <div class="t" title={w.title}>{w.title}{#if (w.count ?? 1) > 1}&nbsp;<span class="chip hot">{w.count}×</span>{/if}</div>
          {@render who(w)}
        </div>
        <span class="st">{LOAD[w.status] ?? ''}</span>
        <div class="b">{@render no(w)}</div>
      </div>
    {/each}

    {#if groups.failed.length}
      <h3 class="grp bad" transition:glide><i class="ti ti-alert-triangle"></i> Problem <span>{groups.failed.length}</span></h3>
    {/if}
    {#each groups.failed as w (w.id)}
      <div class="w small" transition:glide>
        <div class="i">
          <div class="t" title={w.title}>{w.title}</div>
          {#if w.error}<div class="err" title={w.error}>{w.error}</div>{/if}
          {@render who(w)}
        </div>
        <div class="b">
          <button class="btn btn-sm" onclick={() => send({ type: 'wish_retry', id: w.id })}><i class="ti ti-refresh"></i> Nochmal</button>
          {@render no(w)}
        </div>
      </div>
    {/each}

    {#if $wishesDone.length}
      <button class="grp done-h" aria-expanded={showDone} onclick={() => showDone = !showDone}>
        <i class="ti ti-history"></i> Erledigt <span>{$wishesDone.length}</span>
        <i class="ti {showDone ? 'ti-chevron-up' : 'ti-chevron-down'} chev"></i>
      </button>
      {#if showDone}
        {#each $wishesDone as d (d.id)}
          <div class="d" transition:glide>
            <span class="dt" title={d.title}>{d.title}{#if d.names?.length}<em>&nbsp;· {d.names.join(', ')}</em>{/if}</span>
            <span class="ds s-{d.state}">{doneText(d)}</span>
          </div>
        {/each}
      {/if}
    {/if}
  </div>
</section>

<style>
  .wishes { position: absolute; inset: 0; z-index: 5; display: flex; flex-direction: column; background: var(--c-bg); container-type: inline-size; }
  .hdr {
    display: flex; align-items: center; gap: var(--sp-2); height: 40px; flex-shrink: 0;
    padding: 0 var(--sp-2) 0 var(--sp-3); background: var(--c-bg2); border-bottom: 1px solid var(--c-br1);
  }
  .all { margin-left: auto; }
  .body { flex: 1; min-height: 0; overflow-y: auto; }

  .empty { display: flex; flex-direction: column; align-items: center; gap: var(--sp-2); padding: 40px var(--sp-4); text-align: center; color: var(--c-tx3); font-size: var(--fs-body); }
  .empty > i { font-size: 30px; color: var(--c-tx5); }
  .empty b { color: var(--c-tx1); font-size: var(--fs-lg); }
  .empty button { margin-top: var(--sp-1); }

  .grp {
    display: flex; align-items: center; gap: 6px; margin: 0; padding: var(--sp-3) var(--sp-3) 6px;
    font: 600 var(--fs-sm)/1.2 'Segoe UI', system-ui, sans-serif; color: var(--c-tx3);
  }
  .grp span { color: var(--c-tx4); font-weight: 400; font-variant-numeric: tabular-nums; }
  .grp.ok  { color: var(--c-green-tx); }
  .grp.bad { color: var(--c-red-tx); }

  .w { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; gap: var(--sp-3); align-items: center; padding: 10px var(--sp-2) 10px var(--sp-3); border-bottom: 1px solid var(--c-br1); }
  .w:hover { background: var(--c-hover); }
  .w.small { grid-template-columns: minmax(0, 1fr) auto auto; padding-block: 8px; }
  .w.small .t { font-size: var(--fs-body); }
  .cv { width: 48px; height: 48px; border-radius: var(--r-s); overflow: hidden; background: var(--c-bg5); display: flex; align-items: center; justify-content: center; color: var(--c-tx5); font-size: 20px; align-self: start; }
  .cv img { width: 100%; height: 100%; object-fit: cover; }
  .i { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .t { font-size: var(--fs-lg); font-weight: 600; color: var(--c-tx1); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tl { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .a { display: flex; align-items: center; gap: 8px; min-width: 0; font-size: var(--fs-body); color: var(--c-tx3); white-space: nowrap; }
  .an { overflow: hidden; text-overflow: ellipsis; }
  .nums { flex-shrink: 0; color: var(--c-tx4); font-size: var(--fs-sm); font-variant-numeric: tabular-nums; }
  .who { display: flex; align-items: center; gap: 5px; font-size: var(--fs-sm); color: var(--c-tx4); min-width: 0; white-space: nowrap; }
  .who b { color: var(--c-tx2); font-weight: 600; overflow: hidden; text-overflow: ellipsis; }
  .who i, .ago { flex-shrink: 0; }
  .note { overflow: hidden; text-overflow: ellipsis; color: var(--c-tx3); }
  .chip { flex-shrink: 0; white-space: nowrap; display: inline-flex; align-items: center; gap: 3px; font-size: var(--fs-sm); font-weight: 600; padding: 1px 7px; border-radius: 10px; border: 1px solid; }
  .chip.hot { color: var(--c-act-tx); background: var(--c-act-bg); border-color: var(--c-accent); }
  .chip.fit { color: var(--c-green-tx); background: var(--c-green-bg); border-color: var(--c-green-br); }
  .st  { font-size: var(--fs-sm); color: var(--c-tx4); }
  .err { font-size: var(--fs-sm); color: var(--c-red-tx); line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .b { display: flex; align-items: center; gap: var(--sp-1); }

  .done-h { width: 100%; background: none; border: 0; cursor: pointer; padding-bottom: var(--sp-3); }
  .done-h:hover { color: var(--c-tx1); }
  .chev { margin-left: auto; }
  .d { display: flex; gap: var(--sp-3); padding: 5px var(--sp-3); font-size: var(--fs-sm); }
  .dt { flex: 1; min-width: 0; color: var(--c-tx2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dt em { font-style: normal; color: var(--c-tx4); }
  .ds { color: var(--c-tx4); white-space: nowrap; }
  .s-playing, .s-queued { color: var(--c-accent-tx); }
  .s-played { color: var(--c-green-tx); }

  /* Schmales Feld: Knöpfe unter die Angaben */
  @container (max-width: 470px) {
    .w:not(.small) { grid-template-columns: 48px minmax(0, 1fr); }
    .w:not(.small) .b { grid-column: 2; }
  }
</style>
