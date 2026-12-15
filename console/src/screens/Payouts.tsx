import { Building2, CircleCheck, Wallet, Zap } from 'lucide-react';
import { useState } from 'react';
import { api } from '../lib/api';
import { ago, category, method as methodLabel, money, shortId, when } from '../lib/format';
import type { Recipient, RequestRow } from '../lib/requests';
import { hasRole } from '../lib/roles';
import { Link } from '../lib/router';
import { useAccount } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, Empty, Field, Loaded, PageTitle, Select, Table, Tabs, TextArea } from '../ui/kit';
import { ActionModal, Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

interface PendingApproval {
  id: string;
  request_id: string;
  requested_by_name: string;
  requested_at: string;
  method: string | null;
  note: string | null;
  recipient: Recipient | null;
  category: string;
  amount_pence: number;
  needs_senior_approver: boolean;
  can_approve: boolean;
  is_mine: boolean;
}
interface UnsentTransfer {
  request_id: string;
  recipient: Recipient | null;
  category: string;
  amount_pence: number;
}
interface Approvals {
  pending: PendingApproval[];
  unsent_transfers: UnsentTransfer[];
}
interface Institution {
  id: string;
  name: string;
  type: 'utility' | 'school' | 'hospital';
  paybill_number: string | null;
  account_number: string | null;
  active: boolean;
  can_transfer: boolean;
}

const TYPE_FOR: Record<string, Institution['type']> = { utility: 'utility', school_fee: 'school', hospital_invoice: 'hospital' };
const METHODS_FOR: Record<string, string[]> = {
  utility: ['kplc_token', 'transfer', 'settlement'],
  school_fee: ['transfer', 'settlement'],
  hospital_invoice: ['transfer', 'voucher', 'settlement'],
};
const METHOD_HELP: Record<string, string> = {
  kplc_token: 'After approval, pay KPLC and enter the token here. It is sent to the requester by SMS.',
  transfer: 'Sent by Paystack to the institution as soon as it is approved.',
  voucher: 'After approval, issue a voucher the requester uses at the counter.',
  settlement: 'You pay by bank or paybill yourself. Recorded in the ledger on approval.',
};

/** The exact payee, spelled out wherever someone is about to agree to it. */
function PayTo({ to }: { to: Recipient | null }) {
  if (!to) return <p className="text-danger">The recipient was not recorded.</p>;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-1.5">
      {(
        [
          ['Pay to', to.name],
          ['Paybill', to.paybill_number],
          ['Account', to.account_number],
        ] as const
      ).map(
        ([label, value]) =>
          value && (
            <div key={label} className="contents">
              <dt className="text-muted">{label}</dt>
              <dd className="font-medium break-words tabular-nums">{value}</dd>
            </div>
          ),
      )}
    </dl>
  );
}

const APPROVAL_LABEL = { pending: 'Waiting', approved: 'Approved', rejected: 'Rejected', cancelled: 'Cancelled' };

type Tab = 'kplc' | 'institutions' | 'approvals' | 'recent';

export function Payouts() {
  const account = useAccount();
  const pays = hasRole(account.roles, ['fulfilment']);
  const [tab, setTab] = useState<Tab>(pays ? 'kplc' : 'approvals');
  const ready = useLoad<{ requests: RequestRow[] }>(pays ? '/console/requests?status=verified&type=pool&limit=100' : null);
  const approvals = useLoad<Approvals>('/admin/payouts/pending');
  const refresh = async () => {
    await Promise.all([ready.reload(), approvals.reload()]);
  };

  const rows = ready.data?.requests ?? [];
  const kplc = rows.filter((r) => r.category === 'utility');
  const others = rows.filter((r) => r.category !== 'utility');
  const forMe = approvals.data?.pending.filter((p) => p.can_approve).length ?? 0;

  return (
    <>
      <PageTitle title="Payouts" note="One person asks, a different person approves." />
      {pays && (
        <Tabs
          label="Payouts"
          value={tab}
          onChange={setTab}
          tabs={[
            ['kplc', 'KPLC tokens', kplc.length],
            ['institutions', 'Institutions', others.length],
            ['approvals', 'Approvals', forMe],
            ['recent', 'Recent'],
          ]}
        />
      )}
      {tab === 'approvals' && <ApprovalQueue load={approvals} onDone={refresh} />}
      {tab === 'recent' && <Recent />}
      {(tab === 'kplc' || tab === 'institutions') && (
        <Card>
          <Loaded load={ready}>{() => <ToPay key={tab} rows={tab === 'kplc' ? kplc : others} kplc={tab === 'kplc'} onDone={refresh} />}</Loaded>
        </Card>
      )}
    </>
  );
}

// ── Requests ready to pay ──────────────────────────────────────────────────

function ToPay({ rows, kplc, onDone }: { rows: RequestRow[]; kplc: boolean; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState<RequestRow | null>(null);
  const [finishing, setFinishing] = useState<RequestRow | null>(null);
  const [voucher, setVoucher] = useState<Voucher | null>(null);
  if (rows.length === 0 && !voucher) {
    return <Empty icon={kplc ? Zap : Building2}>{kplc ? 'No electricity bills to pay.' : 'No school or hospital bills to pay.'}</Empty>;
  }
  const done = async () => {
    setAsking(null);
    setFinishing(null);
    await onDone();
  };
  return (
    <>
      <Table head={['Request', kplc ? 'Meter' : 'Reference', 'Amount', 'Received', 'Approval', '']}>
        {rows.map((r) => (
          <tr key={r.id}>
            <td>
              <Link href={`/requests/${r.id}`} className="font-semibold underline decoration-accent decoration-2 underline-offset-4">
                {shortId(r.id)}
              </Link>
              {!kplc && <span className="block text-xs text-muted">{category(r.category)}</span>}
            </td>
            <td>{r.reference ?? '–'}</td>
            <td className="font-medium whitespace-nowrap tabular-nums">{money(r.amount_pence)}</td>
            <td className="whitespace-nowrap text-muted">{ago(r.created_at)}</td>
            <td>
              {r.approval_status ? (
                <>
                  <Badge of={r.approval_status}>{APPROVAL_LABEL[r.approval_status]}</Badge>
                  <span className="mt-1 block text-xs text-muted">
                    {r.approval_status === 'cancelled' ? r.cancel_reason : `${methodLabel(r.approval_method)} to ${r.approval_recipient?.name ?? 'nobody recorded'}`}
                  </span>
                </>
              ) : (
                <span className="text-muted">Not asked</span>
              )}
            </td>
            <td className="text-right">
              <div className="flex flex-wrap justify-end gap-2">
                {(!r.approval_status || r.approval_status === 'cancelled') && (
                  <Button small onClick={() => setAsking(r)}>
                    {r.approval_status ? 'Ask again' : 'Ask for approval'}
                  </Button>
                )}
                {(r.approval_status === 'pending' || r.approval_status === 'approved') && (
                  <Button small tone="quiet" onClick={() => setAsking(r)}>
                    Change
                  </Button>
                )}
                {r.approval_status === 'approved' && r.approval_is_mine && r.approval_method === 'kplc_token' && (
                  <Button small onClick={() => setFinishing(r)}>
                    Enter token
                  </Button>
                )}
                {r.approval_status === 'approved' && r.approval_is_mine && r.approval_method === 'voucher' && (
                  <Button small onClick={() => setFinishing(r)}>
                    Issue voucher
                  </Button>
                )}
              </div>
            </td>
          </tr>
        ))}
      </Table>
      {asking && <AskModal request={asking} onClose={() => setAsking(null)} onDone={done} />}
      {finishing?.approval_method === 'kplc_token' && <TokenModal request={finishing} onClose={() => setFinishing(null)} onDone={done} />}
      {finishing?.approval_method === 'voucher' && (
        <VoucherModal
          request={finishing}
          onClose={() => setFinishing(null)}
          onDone={async (issued) => {
            setVoucher(issued);
            await done();
          }}
        />
      )}
      {voucher && (
        <Modal title="Voucher issued" onClose={() => setVoucher(null)}>
          <p className="text-muted">
            Give this PIN to the requester. It works at {voucher.partner_name} until {when(voucher.expires_at)} and is shown only now.
          </p>
          <p className="my-6 text-center text-4xl font-semibold tracking-[0.3em] tabular-nums select-all">{voucher.pin}</p>
          <Button className="w-full" onClick={() => setVoucher(null)}>
            Done
          </Button>
        </Modal>
      )}
    </>
  );
}

function AskModal({ request, onClose, onDone }: { request: RequestRow; onClose: () => void; onDone: () => Promise<void> }) {
  const toast = useToast();
  const methods = METHODS_FOR[request.category] ?? ['settlement'];
  const before = request.approval_recipient;
  const changing = request.approval_status === 'pending' || request.approval_status === 'approved';
  const [method, setMethod] = useState(request.approval_method && methods.includes(request.approval_method) ? request.approval_method : methods[0]!);
  const [institution, setInstitution] = useState(before?.institution_id ?? '');
  const [partner, setPartner] = useState(before && !before.institution_id ? before.name : '');
  const [partnerType, setPartnerType] = useState(before?.type === 'retailer' ? 'retailer' : 'hospital');
  const [note, setNote] = useState('');
  const [adding, setAdding] = useState(false);
  const load = useLoad<{ institutions: Institution[] }>('/admin/institutions');
  const type = TYPE_FOR[request.category];
  const known = load.data?.institutions.filter((i) => i.active && i.type === type) ?? [];
  const choices = method === 'transfer' ? known.filter((i) => i.can_transfer) : known;
  const chosen = choices.find((i) => i.id === institution);
  const voucher = method === 'voucher';

  if (adding && type) {
    return (
      <InstitutionModal
        type={type}
        onClose={() => setAdding(false)}
        onDone={async () => {
          await load.reload();
          setAdding(false);
        }}
      />
    );
  }
  return (
    <ActionModal
      title={`${changing ? 'Change the payout of' : 'Ask to pay'} ${money(request.amount_pence)}`}
      action="Ask for approval"
      disabled={voucher ? partner.trim().length === 0 : !chosen}
      onClose={onClose}
      onSubmit={async () => {
        await api(`/admin/payouts/${request.id}/request`, {
          method: 'POST',
          body: {
            method,
            note: note.trim(),
            ...(voucher ? { partner_name: partner.trim(), partner_type: partnerType } : { institution_id: institution }),
          },
        });
        toast('Sent for approval');
        await onDone();
      }}
    >
      {changing && (
        <p>
          Any change cancels the earlier approval. Someone else must approve it again.
          {request.approval_status === 'approved' && request.approval_method === 'kplc_token' && ' If KPLC has already been paid, enter the token instead.'}
        </p>
      )}
      <Select label="How will it be paid?" value={method} onChange={(e) => setMethod(e.target.value)} options={methods.map((m) => [m, methodLabel(m)] as const)} />
      <p className="text-[13px] text-muted">{METHOD_HELP[method]}</p>
      {voucher ? (
        <>
          <Select
            label="Voucher for"
            value={partnerType}
            onChange={(e) => setPartnerType(e.target.value)}
            options={[['hospital', 'A hospital'], ['retailer', 'A shop or pharmacy']]}
          />
          <Field label="Name" value={partner} onChange={(e) => setPartner(e.target.value)} maxLength={80} required />
        </>
      ) : (
        <>
          <Select
            label="Pay to"
            value={chosen ? institution : ''}
            onChange={(e) => setInstitution(e.target.value)}
            options={[
              ['', choices.length ? 'Choose who to pay' : method === 'transfer' ? 'None registered for transfers' : 'None registered yet'],
              ...choices.map((i) => [i.id, i.paybill_number ? `${i.name}, paybill ${i.paybill_number}` : i.name] as const),
            ]}
          />
          {chosen && (
            <p className="text-[13px] text-muted">
              Account {chosen.account_number ?? request.reference ?? 'missing'}
            </p>
          )}
          <Button tone="quiet" small onClick={() => setAdding(true)}>
            Register an institution
          </Button>
        </>
      )}
      <TextArea label="Note for the approver (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={2} />
    </ActionModal>
  );
}

function InstitutionModal({ type, onClose, onDone }: { type: Institution['type']; onClose: () => void; onDone: () => Promise<void> }) {
  const [name, setName] = useState(type === 'utility' ? 'KPLC Prepaid' : '');
  const [paybill, setPaybill] = useState('');
  const [fixedAccount, setFixedAccount] = useState('');
  return (
    <ActionModal
      title="Register an institution"
      action="Register"
      disabled={name.trim().length < 2}
      onClose={onClose}
      onSubmit={async () => {
        await api('/admin/institutions', { method: 'POST', body: { name: name.trim(), type, paybill_number: paybill.trim() || null, account_number: fixedAccount.trim() || null } });
        await onDone();
      }}
    >
      <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required />
      <Field label="Paybill number" value={paybill} onChange={(e) => setPaybill(e.target.value)} inputMode="numeric" maxLength={20} hint="Needed for Paystack transfers." />
      <Field
        label="Account number (optional)"
        value={fixedAccount}
        onChange={(e) => setFixedAccount(e.target.value)}
        maxLength={40}
        hint="Only if every payment goes to one account. Otherwise the number on each bill is used."
      />
    </ActionModal>
  );
}

function TokenModal({ request, onClose, onDone }: { request: RequestRow; onClose: () => void; onDone: () => Promise<void> }) {
  const toast = useToast();
  const [reference, setReference] = useState('');
  const [token, setToken] = useState('');
  return (
    <ActionModal
      title={`Record ${money(request.amount_pence)} to KPLC`}
      action="Record and send token"
      disabled={reference.trim().length < 3 || token.trim().length < 4}
      onClose={onClose}
      onSubmit={async () => {
        const reply = await api<{ sms_delivered: boolean }>(`/admin/institutional-payments/${request.id}/confirm`, {
          method: 'POST',
          body: {
            bank_transaction_ref: reference.trim(),
            kplc_token: token.trim(),
          },
        });
        toast(reply.sms_delivered ? 'Recorded, and the token was sent' : 'Recorded, but the SMS did not go out');
        await onDone();
      }}
    >
      <PayTo to={request.approval_recipient} />
      <Field label="Bank reference" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={64} autoComplete="off" required />
      <Field label="KPLC token" value={token} onChange={(e) => setToken(e.target.value)} maxLength={64} autoComplete="off" required />
    </ActionModal>
  );
}

interface Voucher {
  pin: string;
  partner_name: string;
  expires_at: string;
}

function VoucherModal({ request, onClose, onDone }: { request: RequestRow; onClose: () => void; onDone: (voucher: Voucher) => Promise<void> }) {
  return (
    <ActionModal
      title={`Voucher for ${money(request.amount_pence)}`}
      action="Issue voucher"
      onClose={onClose}
      onSubmit={async () => onDone(await api<Voucher>(`/fulfilment/requests/${request.id}/voucher`, { method: 'POST' }))}
    >
      <PayTo to={request.approval_recipient} />
    </ActionModal>
  );
}

// ── Approvals ──────────────────────────────────────────────────────────────

function ApprovalQueue({ load, onDone }: { load: ReturnType<typeof useLoad<Approvals>>; onDone: () => Promise<void> }) {
  const toast = useToast();
  const [deciding, setDeciding] = useState<{ item: PendingApproval; approve: boolean } | null>(null);
  const [retrying, setRetrying] = useState<UnsentTransfer | null>(null);
  const [reason, setReason] = useState('');
  const close = () => {
    setDeciding(null);
    setRetrying(null);
    setReason('');
  };

  return (
    <Loaded load={load}>
      {({ pending, unsent_transfers }) => (
        <div className="space-y-5">
          {unsent_transfers.length > 0 && (
            <Card>
              <h2 className="mb-1 font-semibold">Transfers to send again</h2>
              <p className="mb-3 text-[13px] text-muted">
                You approved these, but they failed, came back, or got no answer. Paystack is asked about the last attempt first, so nothing is paid twice.
              </p>
              <Table head={['Request', 'To', 'Amount', '']}>
                {unsent_transfers.map((t) => (
                  <tr key={t.request_id}>
                    <td className="font-semibold">{shortId(t.request_id)}</td>
                    <td>{t.recipient?.name ?? category(t.category)}</td>
                    <td className="tabular-nums">{money(t.amount_pence)}</td>
                    <td className="text-right">
                      <Button small onClick={() => setRetrying(t)}>
                        Send again
                      </Button>
                    </td>
                  </tr>
                ))}
              </Table>
            </Card>
          )}
          {pending.length === 0 ? (
            <Card>
              <Empty icon={CircleCheck}>No payouts are waiting for approval.</Empty>
            </Card>
          ) : (
            <div className="grid gap-5 lg:grid-cols-2">
              {pending.map((item) => (
                <Card key={item.request_id} className="flex flex-col">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums">{money(item.amount_pence)}</p>
                      <p className="text-muted">
                        {category(item.category)} · {methodLabel(item.method)}
                      </p>
                    </div>
                    {item.needs_senior_approver && <Badge tone="wait">Large</Badge>}
                  </div>
                  <div className="mt-4">
                    <PayTo to={item.recipient} />
                  </div>
                  <p className="mt-4 grow text-[13px] text-muted">
                    Request {shortId(item.request_id)}. Asked by {item.requested_by_name}, {ago(item.requested_at)}.
                    {item.note && <span className="mt-2 block text-text">“{item.note}”</span>}
                  </p>
                  <div className="mt-5 flex flex-wrap items-center gap-2">
                    {item.can_approve ? (
                      <>
                        <Button small onClick={() => setDeciding({ item, approve: true })}>
                          Approve
                        </Button>
                        <Button small tone="danger" onClick={() => setDeciding({ item, approve: false })}>
                          Reject
                        </Button>
                      </>
                    ) : (
                      <p className="text-[13px] text-muted">
                        {item.is_mine ? 'You asked for this, so someone else must approve it.' : 'Needs a finance or admin approver.'}
                      </p>
                    )}
                  </div>
                </Card>
              ))}
            </div>
          )}

          {deciding && (
            <ActionModal
              title={`${deciding.approve ? 'Approve' : 'Reject'} ${money(deciding.item.amount_pence)}?`}
              action={deciding.approve ? 'Approve' : 'Reject'}
              danger={!deciding.approve}
              disabled={!deciding.approve && reason.trim().length < 3}
              onClose={close}
              onSubmit={async () => {
                try {
                  await api(`/admin/payouts/${deciding.item.request_id}/${deciding.approve ? 'approve' : 'reject'}`, {
                    method: 'POST',
                    body: { approval_id: deciding.item.id, ...(!deciding.approve && { reason: reason.trim() }) },
                  });
                } catch (error) {
                  // The payout may have changed, or been approved before its transfer failed.
                  await onDone();
                  throw error;
                }
                toast(deciding.approve ? 'Payout approved' : 'Payout rejected');
                close();
                await onDone();
              }}
            >
              <PayTo to={deciding.item.recipient} />
              {deciding.approve ? (
                <p className="text-muted">{APPROVE_EFFECT[deciding.item.method ?? 'settlement']}</p>
              ) : (
                <TextArea label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} hint="This is final. A rejected payout cannot be asked for again." required />
              )}
            </ActionModal>
          )}
          {retrying && (
            <ActionModal
              title={`Send ${money(retrying.amount_pence)} again?`}
              action="Send transfer"
              onClose={close}
              onSubmit={async () => {
                const reply = await api<{ already_sent: boolean; status: string }>(
                  `/admin/institutional-payments/${retrying.request_id}/disburse`,
                  { method: 'POST' },
                );
                toast(
                  !reply.already_sent ? 'Transfer sent'
                  : reply.status === 'paid' ? 'The first transfer had gone through, so nothing was sent again'
                  : 'The first transfer is still on its way, so nothing was sent again',
                );
                close();
                await onDone();
              }}
            >
              <PayTo to={retrying.recipient} />
              <p className="text-muted">Paystack sends this now.</p>
            </ActionModal>
          )}
        </div>
      )}
    </Loaded>
  );
}

const APPROVE_EFFECT: Record<string, string> = {
  settlement: 'It is recorded in the ledger as paid, straight away.',
  transfer: 'Paystack sends the money to the institution straight away.',
  kplc_token: 'The person who asked can then pay KPLC and enter the token.',
  voucher: 'The person who asked can then issue the voucher.',
};

// ── Recent ─────────────────────────────────────────────────────────────────

interface Recent {
  in_progress: { payment_id: string; request_id: string; amount_pence: number; bank_transaction_ref: string | null }[];
  recent: { payment_id: string; request_id: string; amount_pence: number; bank_transaction_ref: string | null; paid_at: string | null }[];
}

function Recent() {
  const load = useLoad<Recent>('/admin/institutional-payments/queue');
  return (
    <Card>
      <Loaded load={load} empty={{ when: (d) => d.recent.length + d.in_progress.length === 0, icon: Wallet, text: 'No institution payments yet.' }}>
        {({ in_progress, recent }) => (
          <Table head={['Request', 'Amount', 'Bank reference', 'Paid']}>
            {[...in_progress.map((p) => ({ ...p, paid_at: null })), ...recent].map((p) => (
              <tr key={p.payment_id}>
                <td>
                  <Link href={`/requests/${p.request_id}`} className="font-semibold underline decoration-accent decoration-2 underline-offset-4">
                    {shortId(p.request_id)}
                  </Link>
                </td>
                <td className="font-medium tabular-nums">{money(p.amount_pence)}</td>
                <td>{p.bank_transaction_ref ?? '–'}</td>
                <td className="text-muted">{p.paid_at ? when(p.paid_at) : <Badge tone="wait">On its way</Badge>}</td>
              </tr>
            ))}
          </Table>
        )}
      </Loaded>
    </Card>
  );
}
