<script>
  // Rueckfrage im Stil der App statt des Windows-Fensters von confirm().
  // Aufruf: if (!await askConfirm({ title, text, ok, danger })) return
  // info: true = nur ein Hinweis mit einem Knopf
  import { tick } from 'svelte'
  import { confirmState } from '../stores/ws.js'

  let cancelBtn = $state(null), okBtn = $state(null)
  const q = $derived($confirmState)

  // Bei Gefaehrlichem liegt der Fokus auf „Abbrechen“: Enter loescht nichts aus Versehen
  $effect(() => { if (q) tick().then(() => (q.danger ? cancelBtn : okBtn)?.focus()) })

  function answer(ok) {
    const r = q?.resolve
    confirmState.set(null)
    r?.(ok)
  }
  // Vor allen anderen Tasten-Handlern: Esc schliesst nur die Rueckfrage, die
  // Leertaste drueckt den Knopf (und startet nicht die Wiedergabe)
  function onkey(e) {
    if (!q) return
    e.stopImmediatePropagation()
    if (e.key === 'Escape') { e.preventDefault(); answer(false) }
    else if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === okBtn && cancelBtn ? cancelBtn : okBtn)?.focus() }
  }
</script>

<svelte:window onkeydowncapture={onkey} />

{#if q}
  <div class="dlg-overlay ask" onclick={(e) => { e.stopPropagation(); answer(false) }} role="presentation">
    <div class="dlg" onclick={(e) => e.stopPropagation()} role="alertdialog" aria-modal="true" aria-labelledby="ask-title" tabindex="-1">
      <div class="dlg-title" id="ask-title">{q.title}</div>
      {#if q.text}<div class="dlg-hint">{q.text}</div>{/if}
      <div class="dlg-actions">
        {#if !q.info}<button class="btn" bind:this={cancelBtn} onclick={() => answer(false)}>Abbrechen</button>{/if}
        <button class="btn {q.danger ? 'btn-danger' : 'btn-primary'}" bind:this={okBtn} onclick={() => answer(true)}>{q.ok ?? 'OK'}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .ask { z-index: 10000; }                       /* ueber allen anderen Dialogen */
  .dlg-hint { white-space: pre-line; font-size: var(--fs-body); color: var(--c-tx2); }
</style>
