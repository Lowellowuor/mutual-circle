
export type IntakeChannel = 'web' | 'sms' | 'ussd';
export type VerificationTier = 1 | 2 | 3 | 4;

export interface RequesterToken {
  id: string;
  hashedToken: string;
  channel: IntakeChannel;
  createdAt: string;
}

export interface SwapRequest {
  id: string;
  tokenHash: string;
  bundleCategory: string;
  lockerLocation: string;
  status: 'reserved' | 'collected' | 'withdrawn';
  pin: string;
  qrPayload: string;
  timestamp: string;
}

export interface PoolRequest {
  id: string;
  tokenHash: string;
  category: 'utility' | 'school_fee' | 'hospital_invoice';
  hashedObjectId: string;
  amount: number;
  tier: VerificationTier;
  status: 'pending_check' | 'verified' | 'submitted_to_partner' | 'voucher_issued' | 'fulfilled' | 'withdrawn' | 'pending_evidence';
  paymentStatus?: 'n/a' | 'pending_payment' | 'paid' | 'payment_failed';
  mpesaReceipt?: string;
  timestamp: string;
}

export interface Pledge {
  id: string;
  donorHash: string;
  type: 'goods' | 'service_credit';
  description: string;
  maxValue?: number;
  locality: string;
  status: 'awaiting_match' | 'matched' | 'settled';
  timestamp: string;
  linkedRequestId?: string | null;
}

export interface Campaign {
  id: string;
  title: string;
  cohortGoalText: string;
  targetAmount: number;
  pooledAmount: number;
  targetCount: number;
  coveredCount: number;
  daysRemaining: number;
  isClosed?: boolean;
}

export interface DonorContribution {
  id: string;
  amount: number;
  status?: 'pending' | 'paid' | 'failed';
  mpesaReceipt?: string;
  isAnonymous: boolean;
  optInLedger: boolean;
  timestamp: string;
}

export interface Voucher {
  id: string;
  partnerName: string;
  partnerType: 'retailer' | 'hospital';
  description: string;
  maxValue: number;
  status: 'active' | 'redeemed' | 'expired';
  pin: string;
  expiresAt: string;
}
