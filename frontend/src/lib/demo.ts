// Demo mode: the requester one-time code is made up in the browser, shown on
// screen and pre-filled, and no SMS is sent. Set VITE_DEMO_MODE=false at build
// time to text real codes, which the server checks. Production needs that: its
// backend refuses to sign anyone in without a checked code.
export const DEMO_MODE: boolean =
  String(import.meta.env.VITE_DEMO_MODE ??  'true').toLowerCase() !== 'false';

export const OTP_LENGTH = DEMO_MODE ? 4 : 6;
