// Windows-Einstellung "Animationseffekte aus". Die CSS-Regel in ui.css erreicht
// nur CSS — Svelte-Uebergaenge und weiches Scrollen muessen selbst nachfragen.
const mq = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null

export const reducedMotion = () => !!mq?.matches
/** Dauer eines Uebergangs in ms; 0, wenn Animationen aus sind. */
export const dur = (ms) => reducedMotion() ? 0 : ms
/** behavior fuer scrollTo / scrollIntoView. */
export const scrollBehavior = () => reducedMotion() ? 'auto' : 'smooth'
