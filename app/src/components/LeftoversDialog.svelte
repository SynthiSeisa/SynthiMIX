<script>
  // Reste alter Downloads: erst suchen und zeigen, dann nur das Ausgewaehlte entfernen
  import { leftovers, send } from '../stores/ws.js'

  const INFO = {
    unfinished:   ['Abgebrochene Downloads', 'Halbe Downloads und Zwischendateien.', true],
    covers:       ['Titelbilder neben dem Titel', 'Der Titel hat sein Cover schon eingebettet.', true],
    covers_embed: ['Titelbilder, die im Titel fehlen', 'Das Bild wird zuerst in den Titel eingebettet, dann entfernt.', true],
    raw:          ['Rohdateien (.webm)', 'Den fertigen Titel gibt es schon.', true],
    images:       ['Bilder ohne passenden Titel', 'Bitte vorher ansehen, das können auch eigene Bilder sein.', false],
    raw_single:   ['Rohdateien ohne fertigen Titel', 'Vorsicht: könnte die einzige Kopie eines Titels sein.', false],
  }

  let checked = $state({})
  let openId = $state('')
  const st = $derived($leftovers)
  $effect(() => {
    if (st?.step === 'found') checked = Object.fromEntries(st.groups.map(g => [g.id, INFO[g.id]?.[2] ?? false]))
  })
  const chosen = $derived((st?.groups ?? []).filter(g => checked[g.id]))
  const count  = $derived(chosen.reduce((n, g) => n + g.count, 0))
  const bytes  = $derived(chosen.reduce((n, g) => n + g.bytes, 0))

  function size(b) {
    return b >= 1e9 ? (b / 1e9).toFixed(1).replace('.', ',') + ' GB' : b >= 1e6 ? Math.round(b / 1e6) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB'
  }
  const files = (n) => n === 1 ? '1 Datei' : `${n} Dateien`
  function close() { if (st?.step !== 'cleaning') leftovers.set(null) }
  function clean() {
    const groups = chosen.map(g => g.id)
    leftovers.set({ step: 'cleaning' })
    send({ type: 'leftovers_clean', groups })
  }
  function onkey(e) { if (st && e.key === 'Escape') { e.stopImmediatePropagation(); close() } }
</script>

<svelte:window onkeydowncapture={onkey} />

{#if st}
  <div class="dlg-overlay over" onclick={close} role="presentation">
    <div class="dlg panel" onclick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Download-Reste aufräumen">
      <div class="dlg-title">Download-Reste aufräumen</div>

      {#if st.step === 'scanning' || st.step === 'cleaning'}
        <div class="busy"><i class="ti ti-refresh spin" aria-hidden="true"></i> {st.step === 'scanning' ? 'Download-Ordner wird durchsucht…' : 'Wird aufgeräumt…'}</div>
      {:else if st.step === 'error'}
        <div class="notice error">{st.error}</div>
        <div class="dlg-actions"><button class="btn" onclick={close}>Schließen</button></div>
      {:else if st.step === 'done'}
        <div class="busy"><i class="ti ti-circle-check ok" aria-hidden="true"></i>
          {files(st.removed)} entfernt{st.embedded ? `, ${st.embedded}× Cover eingebettet` : ''}{st.kept ? `. ${files(st.kept)} blieben liegen (in Benutzung oder nicht lesbar).` : '.'}</div>
        <div class="dlg-actions"><button class="btn btn-primary" onclick={close}>Fertig</button></div>
      {:else if !st.groups.length}
        <div class="busy"><i class="ti ti-circle-check ok" aria-hidden="true"></i> Alles sauber, keine Reste gefunden.</div>
        <div class="dlg-hint">{st.folder}</div>
        <div class="dlg-actions"><button class="btn btn-primary" onclick={close}>Fertig</button></div>
      {:else}
        <div class="dlg-hint">{st.folder}. Titel, Playlists und andere Dateien werden nicht angefasst.</div>
        <div class="groups">
          {#each st.groups as g (g.id)}
            <div class="g">
              <label class="g-head">
                <input type="checkbox" bind:checked={checked[g.id]} />
                <span class="g-name">{INFO[g.id]?.[0] ?? g.id}<span class="g-sub">{INFO[g.id]?.[1] ?? ''}</span></span>
                <span class="g-n">{files(g.count)} · {size(g.bytes)}</span>
              </label>
              <button class="btn btn-ghost btn-sm" aria-expanded={openId === g.id} onclick={() => openId = openId === g.id ? '' : g.id}>
                {openId === g.id ? 'Ausblenden' : 'Ansehen'}</button>
              {#if openId === g.id}
                <div class="dlg-list names">{#each g.names as n}<span title={n}>{n}</span>{/each}{#if g.count > g.names.length}<span>… und {g.count - g.names.length} weitere</span>{/if}</div>
              {/if}
            </div>
          {/each}
        </div>
        {#if !st.recycle_bin}
          <div class="notice error">Dieses Laufwerk hat keinen Papierkorb. Die Dateien werden <b>endgültig</b> gelöscht.</div>
        {/if}
        <div class="dlg-actions">
          <button class="btn" onclick={close}>Abbrechen</button>
          <button class="btn btn-danger" disabled={!count} onclick={clean}>
            {files(count)} ({size(bytes)}) {st.recycle_bin ? 'in den Papierkorb' : 'endgültig löschen'}</button>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .over { z-index: 2500; }                        /* ueber den Einstellungen */
  .panel { width: 560px; max-height: 82vh; }
  .busy { display: flex; align-items: center; gap: var(--sp-2); font-size: var(--fs-body); color: var(--c-tx1); line-height: 1.5; }
  .ok { color: var(--c-green-tx); font-size: 18px; }
  .groups { display: flex; flex-direction: column; gap: var(--sp-2); overflow-y: auto; min-height: 0; }
  .g { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: var(--sp-1) var(--sp-2);
       padding: 8px 10px; border: 1px solid var(--c-br1); border-radius: var(--r-m); background: var(--c-bg2); }
  .g-head { display: flex; align-items: center; gap: var(--sp-3); cursor: pointer; min-width: 0; }
  .g-name { flex: 1; min-width: 0; display: flex; flex-direction: column; font-size: var(--fs-body); font-weight: 600; color: var(--c-tx1); }
  .g-sub { font-size: var(--fs-sm); font-weight: 400; color: var(--c-tx3); line-height: 1.4; }
  .g-n { font-size: var(--fs-sm); color: var(--c-tx2); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .names { grid-column: 1 / -1; max-height: 160px; }
  .names span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
