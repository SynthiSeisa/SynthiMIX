<script>
  // Umschalter im rechten Feld: Warteschlange | Musikwünsche.
  // Sind die Wünsche ausgeschaltet, bleibt nur die Überschrift.
  import { queue, wishes, wishesOpen, wishesOn } from '../stores/ws.js'
</script>

{#if $wishesOn}
<div class="tabs" role="tablist" aria-label="Rechtes Feld">
  <button role="tab" aria-selected={!$wishesOpen} class:on={!$wishesOpen} onclick={() => wishesOpen.set(false)}>
    Warteschlange <span class="n">{$queue.length}</span>
  </button>
  <button role="tab" aria-selected={$wishesOpen} class:on={$wishesOpen} onclick={() => wishesOpen.set(true)}>
    Wünsche {#if $wishes.length}<span class="n hot">{$wishes.length}</span>{/if}
  </button>
</div>
{:else}
<div class="solo">Warteschlange <span class="n">{$queue.length}</span></div>
{/if}

<style>
  .tabs { display: flex; align-self: stretch; gap: var(--sp-3); }
  button, .solo {
    display: inline-flex; align-items: center; gap: 6px; padding: 0 2px;
    background: none; border: 0; border-bottom: 2px solid transparent; border-top: 2px solid transparent;
    color: var(--c-tx4); white-space: nowrap;
    font: 700 var(--fs-cap)/1 'Segoe UI', system-ui, sans-serif; letter-spacing: .06em; text-transform: uppercase;
  }
  button { cursor: pointer; }
  .solo { color: var(--c-tx1); }
  button:hover { color: var(--c-tx1); }
  button.on { color: var(--c-tx1); border-bottom-color: var(--c-accent); }
  .n {
    font-size: var(--fs-cap); letter-spacing: 0; color: var(--c-tx2); font-variant-numeric: tabular-nums;
    background: var(--c-bg5); border: 1px solid var(--c-br2); border-radius: 10px; padding: 2px 7px;
  }
  .n.hot { background: var(--c-accent); border-color: var(--c-accent); color: var(--c-on-accent); }
</style>
