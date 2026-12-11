/** Read the server-issued donor session for the web portal. */
export function readDonorSession(): string | null {
  try {
    return localStorage.getItem('mtc-donor-session');
  } catch {
    return null;
  }
}
