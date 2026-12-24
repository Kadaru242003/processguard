// The page of the public demo can be shown inside the page of the site that hosts it. The browser does not send this demo's session cookie
// there (SameSite=Lax, on purpose), so an analysis started in the frame belongs to nobody and could never be opened again.
export function inForeignFrame(): boolean {
  if (window.self === window.top) return false
  try {
    return window.top!.location.origin !== window.location.origin
  } catch {
    return true     // another site's page may not be read: that is the case meant here
  }
}

export const FRAMED = inForeignFrame()
