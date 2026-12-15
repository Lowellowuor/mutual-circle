import React, { useEffect } from 'react';
import { ShieldCheck } from 'lucide-react';
import { CONSOLE_URL } from '../../lib/consoleUrl';

/** The old console kept voucher PINs and a sign-in in the browser. Clear both. */
function forgetOldConsole() {
  try {
    sessionStorage.removeItem('mtc-session-token');
    Object.keys(localStorage)
      .filter((key) => key.startsWith('mtc-voucher-pin-'))
      .forEach((key) => localStorage.removeItem(key));
  } catch { /* storage may be unavailable */ }
}

export const StaffMoved: React.FC = () => {
  useEffect(forgetOldConsole, []);
  return (
    <div className="flex-1 flex flex-col items-center justify-center text-center p-8 gap-4">
      <div className="w-12 h-12 rounded-2xl bg-tint flex items-center justify-center text-pine">
        <ShieldCheck className="w-6 h-6" aria-hidden="true" />
      </div>
      <h1 className="text-xl font-semibold text-ink">The staff console has moved</h1>
      <p className="text-sm text-muted max-w-xs">
        {CONSOLE_URL ? 'Sign in there with your own staff account.' : 'Ask an administrator for the new address.'}
      </p>
      {CONSOLE_URL && (
        <a href={CONSOLE_URL} className="btn btn-primary">
          Open the staff console
        </a>
      )}
    </div>
  );
};
