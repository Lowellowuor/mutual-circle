const configured = (import.meta.env.VITE_CONSOLE_URL || (import.meta.env.DEV ? 'http://localhost:5180' : '')).trim();

/** The staff console, or null when this build was not told where it is. */
export const CONSOLE_URL: string | null = /^https?:\/\//.test(configured) ? configured : null;
