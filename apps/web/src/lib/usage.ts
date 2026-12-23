import { z } from "zod";

import { apiRequest } from "./api";

/** Usage meters and internal plan catalog. */

export const usageMetricSchema = z.object({
  metric: z.string(),
  label: z.string(),
  quantity: z.number(),
  limit: z.number().nullable(),
  soft_cap: z.number().nullable(),
  percent: z.number().nullable(),
  state: z.enum(["ok", "warning", "exceeded", "unlimited"]),
});

export type UsageMetric = z.infer<typeof usageMetricSchema>;

export const usageSchema = z.object({
  org_id: z.string(),
  plan: z.string(),
  plan_name: z.string(),
  period_start: z.string(),
  period_end: z.string(),
  metrics: z.array(usageMetricSchema),
  warnings: z.array(z.string()),
});

export type Usage = z.infer<typeof usageSchema>;

export const planSummarySchema = z.object({
  key: z.string(),
  name: z.string(),
  description: z.string(),
  current: z.boolean(),
  limits: z.record(z.string(), z.number().nullable()),
});

export type PlanSummary = z.infer<typeof planSummarySchema>;

export const planResponseSchema = z.object({
  plan: z.string(),
  plan_name: z.string(),
  soft_cap_ratio: z.number(),
  plans: z.array(planSummarySchema),
});

export type PlanResponse = z.infer<typeof planResponseSchema>;

export function fetchUsage(signal?: AbortSignal): Promise<Usage> {
  return apiRequest("/v1/usage", usageSchema, signal === undefined ? {} : { signal });
}

export function fetchPlan(signal?: AbortSignal): Promise<PlanResponse> {
  return apiRequest("/v1/plan", planResponseSchema, signal === undefined ? {} : { signal });
}
