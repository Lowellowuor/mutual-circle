import { Check, Copy } from 'lucide-react';
import { useState } from 'react';
import { Modal } from './Modal';
import { Button } from './kit';
import { when } from '../lib/format';

/** Shows a one-time link. The server keeps only its hash, so it cannot be shown again. */
export function LinkModal({ name, link, expiresAt, onClose }: { name: string; link: string; expiresAt: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <Modal title={`Link for ${name}`} onClose={onClose}>
      <p className="mb-4 text-muted">
        Send this to {name} privately. It works once, until {when(expiresAt)}, and is shown only now.
      </p>
      <div className="flex items-center gap-2">
        <input
          readOnly
          aria-label="Invite link"
          value={link}
          onFocus={(e) => e.target.select()}
          className="h-11 min-w-0 grow rounded-2xl border border-line bg-fill px-4 font-mono text-xs"
        />
        <Button icon={copied ? Check : Copy} onClick={copy}>
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
    </Modal>
  );
}
