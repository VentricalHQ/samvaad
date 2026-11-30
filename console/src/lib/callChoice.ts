// The script and Samvaad version the call in progress was started with, so the header shows those (not the defaults, which may differ
// when the operator picked another one). Set when a call starts; read while a call is on.
export type CallChoice = { script: string | null; scriptStatus: string | null; scriptFamily?: string | null; samvad: string | null; samvadStatus: string | null };
let choice: CallChoice | null = null;
export const setCallChoice = (c: CallChoice | null) => { choice = c; };
export const getCallChoice = () => choice;
