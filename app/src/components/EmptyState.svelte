<script>
  // Leere Ansicht: Symbol, kurzer Satz und (wenn es hilft) ein Knopf
  let { icon, title, text = '', action = '', actionIcon = '', onaction = null } = $props()
</script>

<div class="es">
  <i class="ti {icon} es-ico" aria-hidden="true"></i>
  <div class="es-title">{title}</div>
  {#if text}<div class="es-text">{text}</div>{/if}
  {#if action}
    <button class="btn btn-sm btn-primary" onclick={(e) => { e.stopPropagation(); onaction?.() }}>
      {#if actionIcon}<i class="ti {actionIcon}" aria-hidden="true"></i>{/if} {action}
    </button>
  {/if}
</div>

<style>
  .es { display: flex; flex-direction: column; align-items: center; gap: var(--sp-2); padding: var(--sp-5) var(--sp-4); text-align: center; }
  .es-ico { font-size: 30px; color: var(--c-tx4); }
  .es-title { font-size: var(--fs-lg); font-weight: 600; color: var(--c-tx2); }
  .es-text { font-size: var(--fs-sm); line-height: 1.5; color: var(--c-tx3); max-width: 38ch; }
  .es .btn { margin-top: var(--sp-1); }
</style>
