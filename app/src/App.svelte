<script>
  import { get }    from 'svelte/store'
  import { onMount } from 'svelte'
  import { connected, playerState, send, playerCmd, settingsOpen, setupOpen, appSettings, library, watchedFolders, wishesOpen, wishesOn, undoLast } from './stores/ws.js'
  import SetupWizard from './components/SetupWizard.svelte'
  import BackendNotice from './components/BackendNotice.svelte'
  import WishToast from './components/WishToast.svelte'
  import WishPanel from './components/WishPanel.svelte'
  import QualityBatchDialog from './components/QualityBatchDialog.svelte'
  import RelocateDialog from './components/RelocateDialog.svelte'
  import LeftoversDialog from './components/LeftoversDialog.svelte'
  import ConfirmDialog from './components/ConfirmDialog.svelte'

  // Einrichtung beim ersten Start: nach dem Verbinden kurz warten, bis
  // Bibliothek und Ordner da sind — wer schon Musik hat, sieht ihn nicht
  // automatisch (Einstellungen → Info → „Einrichtung starten“).
  let _setupChecked = false
  $effect(() => {
    if (!$connected || _setupChecked || $appSettings.setupDone) return
    _setupChecked = true
    setTimeout(() => {
      if (!get(library).length && !get(watchedFolders).length && !get(appSettings).setupDone) setupOpen.set(true)
    }, 2500)
  })
  import TitleBar  from './components/TitleBar.svelte'
  import Player    from './components/Player.svelte'
  import Queue     from './components/Queue.svelte'
  import Library   from './components/Library.svelte'
  import Downloads from './components/Downloads.svelte'
  import Settings  from './components/Settings.svelte'
  import PlaylistChoiceDialog from './components/PlaylistChoiceDialog.svelte'
  import PlaylistPlanDialog from './components/PlaylistPlanDialog.svelte'
  import SetLoudnessDialog from './components/SetLoudnessDialog.svelte'
  import ChannelPlanDialog from './components/ChannelPlanDialog.svelte'
  import VideoChoiceDialog from './components/VideoChoiceDialog.svelte'
  import DupeChoiceDialog from './components/DupeChoiceDialog.svelte'
  // Theme und Dichte (Kompakt / Komfortabel) setzen beim Import ihre
  // Attribute am <html> — siehe lib/prefs.js
  import './lib/prefs.js'


  // Pause/Play-Knopf im Vorschaubild der Taskleiste nachfuehren
  $effect(() => { window.electron?.setPlaying?.(!!$playerState.playing) })

  onMount(() => {
    window.electron?.onMediaKey?.((key) => {
      switch (key) {
        case 'play_pause':
          send({ type: get(playerState).playing ? 'pause' : 'resume' })
          break
        case 'next':
          playerCmd('next')
          break
        case 'prev':
          playerCmd('restart_or_prev')
          break
        case 'stop':
          send({ type: 'pause' })
          break
      }
    })
  })

  // Musikwuensche ausgeschaltet: zurueck zur Warteschlange
  $effect(() => { if ($wishesOpen && !$wishesOn) wishesOpen.set(false) })

  function handleKey(e) {
    const tag = e.target?.tagName ?? ''
    if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return

    switch (e.code) {
      case 'Space':
        e.preventDefault()
        send({ type: get(playerState).playing ? 'pause' : 'resume' })
        break
      case 'ArrowLeft':
        e.preventDefault()
        if (e.ctrlKey || e.metaKey) {
          playerCmd('restart_or_prev')
        } else {
          send({ type: 'seek_relative', delta_ms: -5000 })
        }
        break
      case 'ArrowRight':
        e.preventDefault()
        if (e.ctrlKey || e.metaKey) {
          playerCmd('next')
        } else {
          send({ type: 'seek_relative', delta_ms: 5000 })
        }
        break
      case 'KeyN':
        if (!e.ctrlKey && !e.metaKey && !e.altKey) {
          e.preventDefault()
          playerCmd('next')
        }
        break
      case 'KeyP':
        if (!e.ctrlKey && !e.metaKey && !e.altKey) {
          e.preventDefault()
          playerCmd('prev')
        }
        break
      // Nach dem Zeichen, nicht der Taste: auf deutschen Tastaturen liegt Z auf KeyY
      case 'KeyY':
      case 'KeyZ':
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z' && !get(settingsOpen)) {
          e.preventDefault()
          undoLast()
        }
        break
      case 'F11':
        e.preventDefault()
        window.electron?.toggleFullscreen?.()
        break
    }
  }

  // ── Horizontal splitter (Library | Right panel) ──────────────────────────
  let leftPct = $state(58)
  function startHResize(e) {
    const root = e.currentTarget.parentElement
    const rect = root.getBoundingClientRect()
    function onMove(me) {
      leftPct = Math.max(25, Math.min(75, (me.clientX - rect.left) / rect.width * 100))
    }
    function onUp() {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  // ── Vertical splitter in right panel (Queue | Downloads) ─────────────────
  let dlCollapsed = $state(false)
  let dlEmpty     = $state(true)  // nichts zu zeigen: nur die Suchzeile, der Platz gehoert der Warteschlange
  let queuePct    = $state(62)   // % of right panel height for queue
  function startVResize(e) {
    const root = e.currentTarget.parentElement
    const rect = root.getBoundingClientRect()
    function onMove(me) {
      queuePct = Math.max(30, Math.min(85, (me.clientY - rect.top) / rect.height * 100))
    }
    function onUp() {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }
</script>

<svelte:window onkeydown={handleKey} />

<div class="app">
  <TitleBar />

  <div class="player-bar">
    <Player />
  </div>

  <!-- Main content: horizontal split -->
  <div class="main">

    <!-- LEFT: Library -->
    <div class="pane-left" style="width: {leftPct}%">
      <Library />
    </div>

    <!-- Horizontal drag handle -->
    <div class="h-handle" onmousedown={startHResize} role="separator" aria-orientation="vertical"></div>

    <!-- RIGHT: Queue + Downloads -->
    <div class="pane-right">

      <!-- Queue -->
      <div class="queue-pane" class:fill={dlEmpty && !dlCollapsed} style="height: {dlCollapsed ? '100%' : queuePct + '%'}">
        <!-- Die Warteschlange bleibt darunter bestehen (Zufall, Rollstand); die Wünsche liegen darüber -->
        <div class="queue-hold" inert={$wishesOpen}><Queue /></div>
        {#if $wishesOpen}<WishPanel />{/if}
      </div>

      {#if !dlCollapsed}
        <!-- Vertical drag handle -->
        <div class="v-handle" class:fixed={dlEmpty} onmousedown={(e) => { if (!dlEmpty) startVResize(e) }} role="separator" aria-orientation="horizontal">
          <span class="eyebrow dl-label"><i class="ti ti-download"></i> Downloads</span>
          <button class="btn btn-icon btn-sm" onclick={() => dlCollapsed = true} title="Zuklappen" aria-label="Downloads zuklappen"><i class="ti ti-chevron-down"></i></button>
        </div>

        <!-- Downloads -->
        <div class="dl-pane" style="height: {dlEmpty ? 'auto' : (100 - queuePct) + '%'}">
          <Downloads bind:empty={dlEmpty} />
        </div>
      {:else}
        <!-- Collapsed: just show header to re-expand -->
        <div class="dl-collapsed" onclick={() => dlCollapsed = false}
             role="button" tabindex="0"
             onkeydown={(e) => e.key === 'Enter' && (dlCollapsed = false)}>
          <span class="eyebrow dl-label"><i class="ti ti-download"></i> Downloads</span>
          <i class="ti ti-chevron-up collapse-ico" aria-hidden="true"></i>
        </div>
      {/if}

    </div>
  </div>

  <!-- Status dot -->
  <span class="conn-dot {$connected ? 'on' : 'off'}"
        title={$connected ? 'Verbunden' : 'Verbindet…'}></span>

  {#if $settingsOpen}<Settings />{/if}

  <PlaylistChoiceDialog />
  <PlaylistPlanDialog />
  <SetLoudnessDialog />
  <ChannelPlanDialog />
  <VideoChoiceDialog />
  <DupeChoiceDialog />
  {#if $setupOpen}<SetupWizard onclose={() => setupOpen.set(false)} />{/if}
  <WishToast />
  <BackendNotice />
  <QualityBatchDialog />
  <RelocateDialog />
  <LeftoversDialog />
  <ConfirmDialog />
</div>

<style>
  /* ── CSS Custom Properties ────────────────────────────────────────────── */
  :global(:root) {
    /* Flaechen */
    --c-bg:     #0a0e18;
    --c-bg2:    #080c16;
    --c-bg3:    #090e1c;
    --c-bg4:    #080d20;
    --c-bg5:    #0e1624;
    --c-br1:    #121e30;
    --c-br2:    #1e2e44;
    --c-br3:    #2a3e5c;
    /* Schrift — jede Stufe >= 4,5 : 1 auf Grund, Karte, Hover und Auswahl.
       Rangfolge ueber Groesse und Gewicht, nicht ueber immer blasseres Grau:
       tx1 Titel · tx2 Text · tx3 sekundaer · tx4–tx7 Metadaten und Hinweise */
    --c-tx1:    #ecf2ff;
    --c-tx2:    #d4e0f2;
    --c-tx3:    #b0c6dc;
    --c-tx4:    #9ab2cc;
    --c-tx5:    #8ba6c4;
    --c-tx6:    #809cbc;
    --c-tx7:    #7894b4;
    --c-act-bg: #1a1206;
    --c-act-tx: #f0a040;
    --c-sel:    #0e1c38;
    --c-hover:  #101828;
    /* Orange: accent fuer Flaechen und Kanten, accent-tx fuer Schrift,
       on-accent fuer Schrift auf orangem Grund (6,3 : 1) */
    --c-accent: #e07800;
    --c-accent2:#ff9020;
    --c-accent-tx: #ff9a33;
    --c-on-accent: #0a0e18;
    --c-focus:  #ff9a33;
    --c-blue:   #3b82f6;
    --c-green:  #2a8a4a;
    --c-red:    #c04040;
    --c-red-bg: #1a0808;
    /* Waveform wird auf Canvas gezeichnet und liest diese Werte zur Laufzeit */
    --c-wf-head:       rgba(255,255,255,0.90);
    --c-wf-intro:      #4f8fe8;
    --c-wf-outro:      #4f8fe8;
    --c-wf-mix:        #ff9a33;
    /* Farbige Flaechen: Grund / Rahmen / Schrift je Bedeutung. Im dunklen
       Theme dunkle Kacheln mit heller Schrift, im hellen genau andersherum. */
    --c-green-br: #2a6a30;  --c-green-tx: #4a9a50;  --c-green-bg: #0e1a10;
    --c-red-br:   #8a3030;  --c-red-tx:   #e06060;
    --c-blue-br:  #2a5888;  --c-blue-tx:  #6aa0e0;  --c-blue-bg:  #0e1a2c;
    --c-warn-br:  #604020;  --c-warn-tx:  #e08040;  --c-warn-bg:  #1a1008;
    /* Tonart-Farben je Camelot-Nummer (siehe .kc in lib/ui.css) */
    --cam-1: #8beeee;  --cam-1-bg: hsla(180, 70%, 50%, .18);
    --cam-2: #8bbdee;  --cam-2-bg: hsla(210, 70%, 50%, .18);
    --cam-3: #8b8bee;  --cam-3-bg: hsla(240, 70%, 50%, .18);
    --cam-4: #bd8bee;  --cam-4-bg: hsla(270, 70%, 50%, .18);
    --cam-5: #ee8bee;  --cam-5-bg: hsla(300, 70%, 50%, .18);
    --cam-6: #ee8bbd;  --cam-6-bg: hsla(330, 70%, 50%, .18);
    --cam-7: #ee8b8b;  --cam-7-bg: hsla(0, 70%, 50%, .18);
    --cam-8: #eebd8b;  --cam-8-bg: hsla(30, 70%, 50%, .18);
    --cam-9: #eeee8b;  --cam-9-bg: hsla(60, 70%, 50%, .18);
    --cam-10: #bdee8b; --cam-10-bg: hsla(90, 70%, 50%, .18);
    --cam-11: #8bee8b; --cam-11-bg: hsla(120, 70%, 50%, .18);
    --cam-12: #8beebd; --cam-12-bg: hsla(150, 70%, 50%, .18);
  }
  :global(:root[data-theme="light"]) {
    --c-bg:     #f4f0eb;
    --c-bg2:    #ebe7e1;
    --c-bg3:    #e5e1db;
    --c-bg4:    #edeae5;
    --c-bg5:    #ffffff;
    --c-br1:    #d6d0c8;
    --c-br2:    #bdb6ad;
    --c-br3:    #a39b91;
    --c-tx1:    #0a0806;
    --c-tx2:    #1e1a14;
    --c-tx3:    #3a342a;
    --c-tx4:    #4a443c;
    --c-tx5:    #554e47;
    --c-tx6:    #5c554e;
    --c-tx7:    #625a52;
    --c-act-bg: #fff1dc;
    --c-act-tx: #8a4800;
    --c-sel:    #ddeeff;
    --c-hover:  #e0dcd6;
    /* Dunkleres Orange: das alte #c86000 erreichte als Schrift nur 3,0 : 1 */
    --c-accent: #b35400;
    --c-accent2:#c86000;
    --c-accent-tx: #9a4700;
    --c-on-accent: #ffffff;
    --c-focus:  #9a4700;
    --c-blue:   #1a5cb0;
    --c-green:  #1a7030;
    --c-red:    #b82020;
    --c-red-bg: #fff0f0;
    --c-wf-head:       rgba(20,16,12,0.88);
    --c-wf-intro:      #1a5cb0;
    --c-wf-outro:      #1a5cb0;
    --c-wf-mix:        #b35400;
    --c-green-br: #8ac098;  --c-green-tx: #1a7030;  --c-green-bg: #eaf6ec;
    --c-red-br:   #d89a9a;  --c-red-tx:   #b82020;
    --c-blue-br:  #93b6e0;  --c-blue-tx:  #1a5cb0;  --c-blue-bg:  #e8f0fb;
    --c-warn-br:  #e0b483;  --c-warn-tx:  #9a5000;  --c-warn-bg:  #fdf1e3;
    --cam-1: #096d6d;  --cam-1-bg: hsla(180, 70%, 50%, .14);
    --cam-2: #0e5caa;  --cam-2-bg: hsla(210, 70%, 50%, .14);
    --cam-3: #0f0fbd;  --cam-3-bg: hsla(240, 70%, 50%, .14);
    --cam-4: #660fbd;  --cam-4-bg: hsla(270, 70%, 50%, .14);
    --cam-5: #a00da0;  --cam-5-bg: hsla(300, 70%, 50%, .14);
    --cam-6: #af0e5e;  --cam-6-bg: hsla(330, 70%, 50%, .14);
    --cam-7: #b30f0f;  --cam-7-bg: hsla(0, 70%, 50%, .14);
    --cam-8: #8e4c0b;  --cam-8-bg: hsla(30, 70%, 50%, .14);
    --cam-9: #686808;  --cam-9-bg: hsla(60, 70%, 50%, .14);
    --cam-10: #3b6d09; --cam-10-bg: hsla(90, 70%, 50%, .14);
    --cam-11: #097109; --cam-11-bg: hsla(120, 70%, 50%, .14);
    --cam-12: #09713d; --cam-12-bg: hsla(150, 70%, 50%, .14);
  }
  :global(*, *::before, *::after) { box-sizing: border-box; margin: 0; padding: 0; }
  :global(body) {
    background: var(--c-bg);
    color: var(--c-tx2);
    font-family: 'Segoe UI', system-ui, sans-serif;
    font-size: var(--fs-body);
    overflow: hidden;
    user-select: none;
  }

  .app {
    display: flex;
    flex-direction: column;
    height: 100vh;
    background: var(--c-bg);
    position: relative;
  }

  .player-bar {
    flex-shrink: 0;
    border-bottom: 1px solid var(--c-br2);
  }

  /* ── Main content area ─────────────────────────────────────────────────── */
  .main {
    flex: 1;
    display: flex;
    overflow: hidden;
    min-height: 0;
  }

  /* ── Left / Right panes ────────────────────────────────────────────────── */
  .pane-left {
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-width: 0;
    border-right: 1px solid var(--c-br1);
  }

  .pane-right {
    flex: 1;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-width: 0;
  }

  /* ── Horizontal splitter handle ────────────────────────────────────────── */
  .h-handle {
    width: 4px;
    flex-shrink: 0;
    background: var(--c-bg);
    cursor: col-resize;
    transition: background 0.15s;
    z-index: 10;
  }
  .h-handle:hover { background: color-mix(in srgb, var(--c-accent) 27%, transparent); }

  /* ── Queue pane ────────────────────────────────────────────────────────── */
  .queue-hold { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .queue-pane {
    position: relative;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-height: 0;
  }
  .queue-pane.fill { flex: 1; }

  /* ── Vertical resize handle (also the download header) ────────────────── */
  .v-handle {
    height: 36px; flex-shrink: 0;
    display: flex; align-items: center; gap: var(--sp-2);
    padding: 0 var(--sp-2) 0 var(--sp-3);
    background: var(--c-bg2); border-top: 1px solid var(--c-br2);
    cursor: row-resize; user-select: none;
  }
  .v-handle:hover { background: var(--c-hover); }
  .v-handle.fixed { cursor: default; }
  .v-handle.fixed:hover { background: var(--c-bg2); }
  .dl-label { flex: 1; display: inline-flex; align-items: center; gap: 6px; pointer-events: none; }
  .collapse-ico { font-size: 15px; color: var(--c-tx3); }

  /* ── Downloads pane ─────────────────────────────────────────────────────── */
  .dl-pane {
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-height: 0;
    border-top: 1px solid var(--c-br1);
  }

  /* ── Collapsed downloads strip ──────────────────────────────────────────── */
  .dl-collapsed {
    height: 36px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    padding: 0 var(--sp-3);
    background: var(--c-bg2);
    border-top: 1px solid var(--c-br2);
    cursor: pointer;
    gap: 8px;
    transition: background 0.15s;
  }
  .dl-collapsed:hover { background: var(--c-hover); }

  /* ── Connection dot ─────────────────────────────────────────────────────── */
  .conn-dot {
    position: fixed;
    bottom: 6px;
    right: 8px;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    transition: background 0.3s;
    z-index: 100;
  }
  .conn-dot.on  { background: var(--c-green-tx); }
  .conn-dot.off { background: var(--c-red-tx); }
</style>
