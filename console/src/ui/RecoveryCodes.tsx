import { Check, Copy, Download } from 'lucide-react';
import { useState } from 'react';
import { saveFile } from '../lib/api';
import { Button } from './kit';

/** Ten one-time codes. The server keeps only hashes, so this is the only showing. */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);
  const text = codes.join('\n');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  const save = () =>
    saveFile(
      new Blob([`Mutual Circle console recovery codes\nEach code works once.\n\n${text}\n`], { type: 'text/plain' }),
      'mutual-circle-recovery-codes.txt',
    );
  return (
    <div className="space-y-4">
      <ul aria-label="Recovery codes" className="grid gap-x-6 gap-y-2 rounded-3xl border border-line bg-fill p-4 font-mono text-[13px] select-all sm:grid-cols-2">
        {codes.map((code) => (
          <li key={code} className="text-center whitespace-nowrap">
            {code}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button tone="quiet" small icon={copied ? Check : Copy} onClick={copy}>
          {copied ? 'Copied' : 'Copy'}
        </Button>
        <Button tone="quiet" small icon={Download} onClick={save}>
          Download
        </Button>
      </div>
      <label className="flex items-center gap-3 font-medium">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="size-5 accent-vivid" />
        I have saved these codes
      </label>
      <Button className="w-full" disabled={!saved} onClick={onDone}>
        Done
      </Button>
    </div>
  );
}
