import { z } from "zod";

/** URL search schemas shared by the router and the pages that read them. */

export const loginSearchSchema = (search: Record<string, unknown>) =>
  z
    .object({
      redirect: z.string().optional(),
    })
    .parse(search);

export const tokenSearchSchema = (search: Record<string, unknown>) =>
  z
    .object({
      token: z.string().optional(),
    })
    .parse(search);

export const decisionSearchSchema = (search: Record<string, unknown>) =>
  z
    .object({
      risk: z.string().optional(),
      status: z.string().optional(),
      type: z.string().optional(),
      trace: z.string().optional(),
    })
    .parse(search);

export const searchPageSchema = (search: Record<string, unknown>) =>
  z
    .object({
      q: z.string().optional(),
      focus: z.union([z.boolean(), z.string()]).optional(),
    })
    .parse(search);

export const detailSearchSchema = (search: Record<string, unknown>) =>
  z
    .object({
      tab: z
        .enum(["overview", "reasoning", "human-review", "integrity", "raw"])
        .default("overview"),
    })
    .parse(search);
