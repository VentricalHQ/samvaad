import { req, send } from "./api";
import { mockVariantWanted } from "./objectionsApi";
import { createGoldMock } from "./goldMock";
import type { GoldApi, GoldList, GoldProgress } from "./gold";

const real: GoldApi = {
  isMock: false,
  list: () => req<GoldList>("/gold/candidates?limit=500"),
  progress: () => req<GoldProgress>("/gold/progress"),
  confirm: (id, label) => send("POST", `/gold/${encodeURIComponent(id)}`, { label }) as Promise<GoldProgress>,
};

let mock: GoldApi | null = null;
let mockVariant = "";

// Same switch as the other pages: ?mock=1 for the fake (it never writes anywhere), ?mock=0 for the server.
export function getGoldApi(): GoldApi {
  const variant = mockVariantWanted();
  if (!variant) return real;
  if (!mock || variant !== mockVariant) { mockVariant = variant; mock = createGoldMock(variant === "slow" ? 3000 : 150); }
  return mock;
}
