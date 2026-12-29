<script>
  // Umschalter im rechten Feld: Warteschlange | Musikwünsche
  import { queue, wishes, wishesOpen } from '../stores/ws.js'
</script>

<div class="tabs" role="tablist" aria-label="Rechtes Feld">
  <button role="tab" aria-selected={!$wishesOpen} class:on={!$wishesOpen} onclick={() => wishesOpen.set(false)}>
    Warteschlange <span class="n">{$queue.length}</span>
  </button>
  <button role="tab" aria-selected={$wishesOpen} class:on={$wishesOpen} onclick={() => wishesOpen.set(true)}>
    Wünsche {#if $wishes.length}<span class="n hot">{$wishes.length}</span>{/if}
  </button>
</div>

<style>
  .tabs { display: flex; align-self: stretch; gap: var(--sp-3); }
  button {
    display: inline-flex; align-items: center; gap: 6px; padding: 0 2px;
    background: none; border: 0; border-bottom: 2px solid transparent; border-top: 2px solid transparent;
    color: var(--c-tx4); cursor: pointer; white-space: nowrap;
    font: 700 var(--fs-cap)/1 'Segoe UI', system-ui, sans-serif; letter-spacing: .06em; text-transform: uppercase;
  }
  button:hover { color: var(--c-tx1); }
  button.on { color: var(--c-tx1); border-bottom-color: var(--c-accent); }
  .n {
    font-size: var(--fs-cap); letter-spacing: 0; color: var(--c-tx2); font-variant-numeric: tabular-nums;
    background: var(--c-bg5); border: 1px solid var(--c-br2); border-radius: 10px; padding: 2px 7px;
  }
  .n.hot { background: var(--c-accent); border-color: var(--c-accent); color: var(--c-on-accent); }
</style>
