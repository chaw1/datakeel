import { post } from "../../api/client";

export const halfLifeDays = {
  ephemeral: 3,
  standard: 14,
  durable: 60,
} as const;
export type Tier = keyof typeof halfLifeDays;
export const tiers = ["ephemeral", "standard", "durable"] as const;
export const tierLabels = {
  ephemeral: "retTierEphemeral",
  standard: "retTierStandard",
  durable: "retTierDurable",
} as const;

interface Candidate {
  content: string;
}

export interface InspectRequest {
  left: Candidate;
  right: Candidate;
  initial_level: Tier;
  initial_strength: number;
  days: number;
  use_days: number[];
}

export interface RetentionPoint extends Record<Tier, number> {
  day: number;
  before_strength: number;
  strength: number;
  before_level: Tier;
  level: Tier;
}

export interface RetentionTransition {
  day: number;
  from_level: Tier;
  to_level: Tier;
  before_strength: number;
  strength: number;
  cause: "decay" | "use";
}

export interface Inspection {
  veto: boolean;
  reason: string | null;
  points: RetentionPoint[];
  transitions: RetentionTransition[];
}

export function inspectRetention(request: InspectRequest) {
  return post<Inspection>("/api/memory/retention/inspect", request);
}

export function parseUseDays(input: string, duration: number): number[] | null {
  if (!input.trim()) return [];
  const items = input.split(/[,，]/).map((value) => value.trim());
  if (
    items.length > 64 ||
    items.some((value) => !/^\d+$/.test(value) || Number(value) > duration)
  ) {
    return null;
  }
  return items.map(Number);
}
