/** Who a payout goes to, as agreed by the approver. */
export interface Recipient {
  type: 'utility' | 'school' | 'hospital' | 'retailer';
  name: string;
  institution_id: string | null;
  paybill_number: string | null;
  account_number: string | null;
}

export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'cancelled';

export interface RequestRow {
  id: string;
  type: 'pool' | 'swap';
  category: string;
  amount_pence: number | null;
  tier: number;
  status: string;
  created_at: string;
  reference: string | null;
  has_evidence: boolean;
  approval_status: ApprovalStatus | null;
  approval_method: string | null;
  approval_recipient: Recipient | null;
  cancel_reason: string | null;
  approval_is_mine: boolean;
}

export interface Approval {
  status: ApprovalStatus;
  method: string | null;
  recipient: Recipient | null;
  requested_by_name: string;
  requested_at: string;
  decided_by_name: string | null;
  rejection_reason: string | null;
  cancel_reason: string | null;
}

export interface RequestDetailData extends Omit<RequestRow, 'approval_status' | 'approval_method' | 'approval_recipient' | 'approval_is_mine' | 'cancel_reason'> {
  updated_at: string;
  evidence_submitted_at: string | null;
  can_review: boolean;
  needs_second_approver: boolean;
  approval: Approval | null;
  payment: { status: string; bank_transaction_ref: string | null; paid_at: string | null; institution: string | null } | null;
  history: { created_at: string; actor_role: string; actor_name: string | null; action: string }[];
}
