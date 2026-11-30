// Gedruckter Musikwunsch-Code mit fester Adresse: passt sie zur aktuellen IP?
const IPV4 = /^\d{1,3}(\.\d{1,3}){3}$/

/** Inhalt eines WLAN-Codes (Handy-Kamera verbindet sich damit). Format wie bei
 *  Android/iOS "WLAN teilen"; \ ; , : " werden mit \ geschuetzt. */
export function wifiQrText(ssid, pass) {
  const esc = (s) => String(s ?? '').replace(/([\\;,:"])/g, '\\$1')
  if (!String(ssid ?? '').trim()) return ''
  return pass ? `WIFI:T:WPA;S:${esc(ssid)};P:${esc(pass)};;` : `WIFI:T:nopass;S:${esc(ssid)};;`
}

/** true, wenn der Code auf eine andere IP zeigt als die, die der Laptop gerade hat.
 *  Bei einem Rechnernamen laesst sich das nicht pruefen → false. */
export function wishHostMismatch(st) {
  if (!st?.running || st?.services?.wishes === false) return false
  const h = st?.wish_host || ''
  return IPV4.test(h) && !!st.ip && h !== st.ip
}
