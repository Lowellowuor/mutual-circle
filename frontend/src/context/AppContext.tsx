import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import * as api from '../lib/apiClient';
import { setSessionExpiredHandler, setDonorSessionExpiredHandler } from '../lib/apiClient';
import {
  PoolRequest, SwapRequest, Campaign, Pledge, DonorContribution, Voucher,
} from '../types';

interface AppContextType {
  tokenHash: string | null;
  initializeSession: (phone: string, code?: string) => Promise<string>;
  logout: () => void;

  swapRequests: SwapRequest[];
  poolRequests: PoolRequest[];
  campaigns: Campaign[];
  pledges: Pledge[];
  donorContributions: DonorContribution[];
  donorSession: string | null;
  setDonorSession: (session: string | null) => void;
  logoutDonor: () => Promise<void>;
  vouchers: Voucher[];

  executeSwap: (category: string, location: string, tokenOverride?: string) => Promise<SwapRequest | null>;
  executePool: (category: PoolRequest['category'], objectId: string, amount: number, tokenOverride?: string) => Promise<PoolRequest | null>;
  withdrawRequest: (id: string, type: 'swap' | 'pool') => void;
  collectRequest: (id: string, pin: string) => Promise<boolean>;
  expressInterest: (opportunityId: string, title: string) => void;
  addDonorContribution: (amount: number, isAnonymous: boolean, optInLedger: boolean) => Promise<any>;
  addPledge: (type: 'goods' | 'service_credit', description: string, locality: string, maxValue?: number) => Promise<any>;

  refetchAll: () => Promise<void>;
}

const AppContext = createContext<AppContextType | undefined>(undefined);

function parseMeta(v: unknown): Record<string, unknown> {
  if (typeof v === 'string') { try { return JSON.parse(v) as Record<string, unknown>; } catch { return {}; } }
  return (v as Record<string, unknown>) || {};
}
function mapSwapFromBackend(r: unknown, tokenHash: string): SwapRequest {
  const o = (r || {}) as Record<string, unknown>;
  const meta = parseMeta(o.metadata);
  return {
    id: String(o.id ??  ''),
    tokenHash,
    bundleCategory: (meta.bundle as string) || (o.category as string) || 'Standard Pantry',
    lockerLocation: (meta.location as string) || '',
    status: ((o.status === 'verified' ? 'reserved' : o.status) as SwapRequest['status']),
    pin: (meta.pin as string) || (o.pin as string) || '----',
    qrPayload: (meta.qr as string) || (o.qr_payload as string) || '',
    timestamp: (o.created_at as string) || new Date().toISOString(),
  };
}

function mapPoolFromBackend(r: unknown, tokenHash: string): PoolRequest {
  const o = (r || {}) as Record<string, unknown>;
  const meta = parseMeta(o.metadata);
  return {
    id: String(o.id ??  ''),
    tokenHash,
    category: (o.category as PoolRequest['category']) || 'utility',
    hashedObjectId: (o.object_id_display as string) || (o.hashed_object_id as string) || (meta.object_hash as string) || '',
    amount: Number(o.amount_pence ??  0) / 100,
    tier: Number(o.tier ??  1) as PoolRequest['tier'],
    status: (o.status as PoolRequest['status']) || 'pending_check',
    timestamp: (o.created_at as string) || new Date().toISOString(),
  };
}

function mapCampaigns(r: unknown): Campaign[] {
  const obj = (r || {}) as { campaigns?: Array<Record<string, unknown>> };
  return (obj.campaigns || []).map((c) => ({
    id: String(c.id ??  ''),
    title: String(c.title ??  ''),
    cohortGoalText: String(c.cohortGoalText ??  ''),
    targetAmount: Number(c.targetAmount ??  0),
    pooledAmount: Number(c.pooledAmount ??  0),
    targetCount: Number(c.targetCount ??  0),
    coveredCount: Number(c.coveredCount ??  0),
    daysRemaining: Number(c.daysRemaining ??  0),
    isClosed: Boolean(c.isClosed),
  }));
}

function mapPledges(r: unknown): Pledge[] {
  const obj = (r || {}) as { pledges?: Array<Record<string, unknown>> };
  return (obj.pledges || []).map((p) => ({
    id: String(p.id ??  ''),
    donorHash: (p.donorHash as string) || (p.donor_hash as string) || '',
    type: (p.type as Pledge['type']) || 'goods',
    description: String(p.description ??  ''),
    locality: String(p.locality ??  ''),
    maxValue: p.maxValue !== undefined ? Number(p.maxValue) : (p.max_value_pence ? Number(p.max_value_pence) / 100 : undefined),
    status: (p.status as Pledge['status']) || 'awaiting_match',
    linkedRequestId: (p.linked_request_id as string) || (p.linkedRequestId as string) || null,
    timestamp: (p.timestamp as string) || (p.created_at as string) || '',
  }));
}

function mapDonations(r: unknown): DonorContribution[] {
  const obj = (r || {}) as { donations?: Array<Record<string, unknown>> };
  return (obj.donations || []).map((d) => ({
    id: String(d.id ??  ''),
    amount: Number(d.amount_pence ??  0) / 100,
    isAnonymous: Boolean(d.is_anonymous),
    optInLedger: Boolean(d.opt_in_ledger),
    timestamp: String(d.created_at ??  ''),
  }));
}

function mapVouchers(r: unknown): Voucher[] {
  const obj = (r || {}) as { vouchers?: Array<Record<string, unknown>> };
  return (obj.vouchers || []).map((v) => {
    const last4 = String(v.pin_last4 ??  '');
    return {
      id: String(v.voucher_id || v.id || ''),
      partnerName: String(v.partner_name ??  ''),
      partnerType: (v.partner_type as Voucher['partnerType']) || 'retailer',
      description: String(v.description ??  ''),
      maxValue: Number(v.max_value_pence ??  0) / 100,
      status: (v.status as Voucher['status']) || 'active',
      pin: last4 ? `•• ${last4}` : '••••',
      expiresAt: String(v.expires_at ??  ''),
    };
  });
}

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [tokenHash, setTokenHash] = useState<string | null>(() => {
    try { return localStorage.getItem('mtc-token'); } catch { return null; }
  });
  const [donorSession, setDonorSessionState] = useState<string | null>(() => { try { return localStorage.getItem('mtc-donor-session'); } catch { return null; } });
  const setDonorSession = useCallback((session: string | null) => { setDonorSessionState(session); try { if (session) localStorage.setItem('mtc-donor-session', session); else localStorage.removeItem('mtc-donor-session'); } catch { /* storage may be unavailable */ } }, []);

  const [poolRequests, setPoolRequests] = useState<PoolRequest[]>([]);
  const [swapRequests, setSwapRequests] = useState<SwapRequest[]>([]);
  const [vouchers, setVouchers] = useState<Voucher[]>([]);
  const [donorContributions, setDonorContributions] = useState<DonorContribution[]>([]);
  const [pledges, setPledges] = useState<Pledge[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);

  const refetchAll = useCallback(async () => {
    const c = await api.listCampaigns();
    if (c) setCampaigns(mapCampaigns(c));

    if (tokenHash) {
      const [reqs, vouchers] = await Promise.all([
        api.listMyRequests(tokenHash),
        api.listMyVouchers(tokenHash),
      ]);
      if (reqs) {
        const mapped = (reqs.requests || []).map((x: Record<string, unknown>) =>
          (x.type as string) === 'swap' ? null : mapPoolFromBackend(x, tokenHash)
        ).filter(Boolean) as PoolRequest[];
        setPoolRequests(mapped);
        const swaps = (reqs.requests || []).filter((x: Record<string, unknown>) => (x.type as string) === 'swap')
          .map((x: Record<string, unknown>) => mapSwapFromBackend(x, tokenHash));
        setSwapRequests(swaps);
      }
      if (vouchers) setVouchers(mapVouchers(vouchers));

    } else {
      setPoolRequests([]);
      setSwapRequests([]);
      setVouchers([]);

    }

    if (donorSession) {
      const [donations, donorPledges] = await Promise.all([api.listMyDonations(donorSession), api.listMyPledges(donorSession)]);
      if (donations) setDonorContributions(mapDonations(donations));
      if (donorPledges) setPledges(mapPledges(donorPledges));
    } else {
      setDonorContributions([]);
      setPledges([]);
    }
  }, [tokenHash, donorSession]);

  useEffect(() => {
    refetchAll();
  }, [refetchAll]);

  useEffect(() => {
    setSessionExpiredHandler(() => setTokenHash(null));
    setDonorSessionExpiredHandler(() => setDonorSession(null));
    return () => {
      setSessionExpiredHandler(null);
      setDonorSessionExpiredHandler(null);
    };
  }, [setDonorSession]);

  const initializeSession = async (phone: string, code?: string): Promise<string> => {
    const r = await api.signInRequester(phone, code);
    setTokenHash(r.token);
    try { localStorage.setItem('mtc-token', r.token); } catch (e) { console.error('[auth] token persist failed', e); }
    return r.token;
  };

  const logout = () => {
    setTokenHash(null);
    try { localStorage.removeItem('mtc-token'); } catch {   }
  };

  const executeSwap = async (category: string, location: string, tokenOverride?: string): Promise<SwapRequest | null> => {
    const t = tokenOverride || tokenHash;
    if (!t) return null;
    const r = await api.createSwapRequest(t, category, location);
    if (!r) return null;
    await refetchAll();
    return {
      id: r.id,
      tokenHash: t,
      bundleCategory: r.bundle_category || category,
      lockerLocation: r.locker_location || location,
      status: 'reserved',
      pin: ((r as Record<string, unknown>).pin as string) || '----',
      qrPayload: ((r as Record<string, unknown>).qr_payload as string) || '',
      timestamp: r.created_at,
    };
  };

  const executePool = async (category: PoolRequest['category'], objectId: string, amount: number, tokenOverride?: string): Promise<PoolRequest | null> => {
    const t = tokenOverride || tokenHash;
    if (!t) return null;
    // R.U.T.H 4.7: server hashes the raw object ID (pool.py:_hash_object_id).
    const pence = Math.round(amount * 100);
    const r = await api.createPoolRequest(t, category, objectId, pence);
    if (!r) return null;
    await refetchAll();
    return mapPoolFromBackend(r, t);
  };

  const withdrawRequest = (id: string, type: 'swap' | 'pool') => {
    if (!tokenHash) return;
    (async () => {
      await api.withdrawRequest(tokenHash, id);
      await refetchAll();
    })().catch((e) => { console.error('[withdraw-request]', e); });
  };

  const collectRequest = async (id: string, pin: string): Promise<boolean> => {
    if (!tokenHash) return false;
    const r = await api.collectSwap(tokenHash, id, pin);
    await refetchAll();
    return !!(r && r.status === 'collected');
  };

  const expressInterest = (opportunityId: string, title: string) => {
    if (!tokenHash) return;
    (async () => { await api.expressMatchInterest(tokenHash, 'self', opportunityId, title); await refetchAll(); })().catch((e) => { console.error('[express-interest]', e); });
  };

  const logoutDonor = async () => { if (donorSession) await api.logoutDonor(donorSession); setDonorSession(null); };

  const addDonorContribution = async (amount: number, isAnonymous: boolean, optInLedger: boolean) => {
    try {
      const res = await api.createDonation(donorSession || '', Math.round(amount * 100), isAnonymous, optInLedger);
      await refetchAll();
      return res; // MUST return the newly created donation
    } catch (e) {
      console.error('[create-donation]', e);
      return null;
    }
  };

  const addPledge = async (type: 'goods' | 'service_credit', description: string, locality: string, maxValue?: number) => {
    try {
      const res = await api.createPledge(donorSession || '', type, description, locality, maxValue ? Math.round(maxValue * 100) : undefined);
      await refetchAll();
      return res;
    } catch (e) {
      console.error('[add-pledge]', e);
      return null;
    }
  };

  return (
    <AppContext.Provider value={{
      tokenHash, initializeSession, logout,
      swapRequests, poolRequests, campaigns, pledges, donorContributions, vouchers,
      donorSession, setDonorSession, logoutDonor,
      executeSwap, executePool, withdrawRequest, collectRequest, expressInterest,
      addDonorContribution, addPledge,
      refetchAll,
    }}>
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used within AppProvider');
  return ctx;
};
