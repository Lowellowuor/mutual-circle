/** Mirrors the server's main rules so people see them while typing. The server decides. */
export const passwordRules = (password: string) => [
  { label: '12 characters or more', ok: password.length >= 12 },
  { label: 'Upper and lower case letters', ok: /[a-z]/.test(password) && /[A-Z]/.test(password) },
  { label: 'A number', ok: /\d/.test(password) },
];

export const passwordLooksStrong = (password: string) => passwordRules(password).every((r) => r.ok);
