import { ArrowLeft, Check, Download, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, apiBlob, messageOf, saveFile } from '../lib/api';
import { category, method, money, shortenIds, shortId, status, when, words } from '../lib/format';
import type { RequestDetailData } from '../lib/requests';
import { hasRole } from '../lib/roles';
import { Link } from '../lib/router';
import { useAccount } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, Fact, Loaded, PageTitle, Problem, Skeleton, TextArea } from '../ui/kit';
import { ActionModal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

export function RequestDetail({ id }: { id: string }) {
  const load = useLoad<RequestDetailData>(`/console/requests/${encodeURIComponent(id)}`);
  const account = useAccount();
  const toast = useToast();
  const [asking, setAsking] = useState<'approve' | 'reject' | null>(null);
  const [reason, setReason] = useState('');

  const decide = async () => {
    await api(`/console/requests/${id}/${asking}`, {
      method: 'POST',
      body: asking === 'reject' ? { reason: reason.trim() } : undefined,
    });
    toast(asking === 'approve' ? 'Request verified' : 'Request rejected');
    setAsking(null);
    await load.reload();
  };

  return (
    <>
      <Link href="/requests" className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-text">
        <ArrowLeft size={15} aria-hidden /> Requests
      </Link>
      <Loaded load={load}>
        {(r) => (
          <>
            <PageTitle title={`${category(r.category)} · ${money(r.amount_pence)}`} note={`Request ${shortId(r.id)}`}>
              <Badge of={r.status}>{status(r.status)}</Badge>
              {r.can_review && (
                <>
                  <Button tone="danger" icon={X} onClick={() => setAsking('reject')}>
                    Reject
                  </Button>
                  <Button icon={Check} onClick={() => setAsking('approve')}>
                    Approve
                  </Button>
                </>
              )}
            </PageTitle>
            <div className="grid items-start gap-5 xl:grid-cols-[1.2fr_1fr]">
              <div className="space-y-5">
                {hasRole(account.roles, ['audit']) && r.has_evidence && <Evidence id={r.id} />}
                <Card>
                  <dl className="grid grid-cols-2 gap-5 sm:grid-cols-3">
                    <Fact label="Reference">{r.reference ?? '–'}</Fact>
                    <Fact label="Tier">{r.tier}</Fact>
                    <Fact label="Received">{when(r.created_at)}</Fact>
                    <Fact label="Photo">{r.has_evidence ? `Sent ${when(r.evidence_submitted_at)}` : 'None'}</Fact>
                    <Fact label="Large payout">{r.needs_second_approver ? 'Yes, finance or admin approves' : 'No'}</Fact>
                    <Fact label="Last change">{when(r.updated_at)}</Fact>
                  </dl>
                </Card>
                {(r.approval || r.payment) && (
                  <Card>
                    <h2 className="mb-4 font-semibold">Payout</h2>
                    <dl className="grid grid-cols-2 gap-5 sm:grid-cols-3">
                      {r.approval && (
                        <>
                          <Fact label="Approval">
                            <Badge of={r.approval.status}>{words(r.approval.status)}</Badge>
                          </Fact>
                          <Fact label="How">{method(r.approval.method)}</Fact>
                          <Fact label="Pay to">{r.approval.recipient?.name ?? 'Not recorded'}</Fact>
                          {r.approval.recipient?.paybill_number && <Fact label="Paybill">{r.approval.recipient.paybill_number}</Fact>}
                          {r.approval.recipient?.account_number && <Fact label="Account">{r.approval.recipient.account_number}</Fact>}
                          <Fact label="Asked by">{r.approval.requested_by_name}</Fact>
                          {r.approval.decided_by_name && <Fact label="Decided by">{r.approval.decided_by_name}</Fact>}
                          {r.approval.status === 'rejected' && <Fact label="Reason">{r.approval.rejection_reason}</Fact>}
                          {r.approval.status === 'cancelled' && <Fact label="Reason">{r.approval.cancel_reason}</Fact>}
                        </>
                      )}
                      {r.payment && (
                        <>
                          <Fact label="Payment">
                            <Badge of={r.payment.status}>{words(r.payment.status)}</Badge>
                          </Fact>
                          <Fact label="Institution">{r.payment.institution ?? '–'}</Fact>
                          <Fact label="Bank reference">{r.payment.bank_transaction_ref ?? '–'}</Fact>
                        </>
                      )}
                    </dl>
                  </Card>
                )}
              </div>
              <Card>
                <h2 className="mb-4 font-semibold">History</h2>
                <ol className="space-y-5 border-l-2 border-leaf pl-5">
                  {r.history.toReversed().map((h) => (
                    <HistoryItem key={h.created_at + h.action} title={shortenIds(h.action)} at={h.created_at} by={h.actor_name ?? 'System'} />
                  ))}
                  <HistoryItem title="Request received" at={r.created_at} />
                </ol>
              </Card>
            </div>
          </>
        )}
      </Loaded>

      {asking === 'approve' && (
        <ActionModal title="Approve this request?" action="Approve" onSubmit={decide} onClose={() => setAsking(null)}>
          <p className="text-muted">It moves to fulfilment for payment, and the requester is told it is verified.</p>
        </ActionModal>
      )}
      {asking === 'reject' && (
        <ActionModal title="Reject this request?" action="Reject" danger disabled={reason.trim().length < 3} onSubmit={decide} onClose={() => setAsking(null)}>
          <TextArea label="Reason" hint="The requester sees this, so keep it kind and clear." value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} required />
        </ActionModal>
      )}
    </>
  );
}

function HistoryItem({ title, at, by }: { title: string; at: string; by?: string }) {
  return (
    <li className="relative">
      <span className="absolute top-1.5 -left-[27px] size-3 rounded-full border-2 border-page bg-vivid" aria-hidden />
      <p className="break-words">{title}</p>
      <p className="text-xs text-muted">
        {when(at)}
        {by && ` · ${by}`}
      </p>
    </li>
  );
}

/** Evidence is fetched with the session and held in memory, never as a public link. */
function Evidence({ id }: { id: string }) {
  const [file, setFile] = useState<{ url: string; blob: Blob } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let gone = false;
    apiBlob(`/audit/evidence/${id}/photo`).then(
      (blob) => {
        if (gone) return;
        url = URL.createObjectURL(blob);
        setFile({ url, blob });
      },
      (problem) => !gone && setError(messageOf(problem)),
    );
    return () => {
      gone = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id]);

  return (
    <Card>
      <h2 className="mb-4 font-semibold">Evidence</h2>
      {error && <Problem>{error}</Problem>}
      {!file && !error && <Skeleton rows={3} />}
      {file &&
        (file.blob.type !== 'application/pdf' ? (
          <img src={file.url} alt="Bill sent by the requester" className="max-h-[60vh] w-full rounded-2xl object-contain" />
        ) : navigator.pdfViewerEnabled === false ? (
          // Chrome on Android tablets, for one, has no viewer: a frame would stay empty.
          <div className="flex flex-col items-start gap-3">
            <p className="text-muted">This is a PDF, and this browser cannot show it here.</p>
            <Button icon={Download} onClick={() => saveFile(file.blob, `bill-${shortId(id)}.pdf`)}>
              Open PDF
            </Button>
          </div>
        ) : (
          // Not sandboxed: browsers refuse to show a PDF there. Only application/pdf reaches this.
          // oxlint-disable-next-line react/iframe-missing-sandbox
          <iframe src={file.url} title="Bill sent by the requester" className="h-[60vh] w-full rounded-2xl border border-line" />
        ))}
    </Card>
  );
}
