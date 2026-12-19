import { useCallback, useEffect, useState } from "react";
import { supabase } from "./supabase";

const API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

export type Recipient = {
  id: string;
  name: string;
  phone: string;
  language: string;
  timezone: string;
  caregiver_name: string | null;
  birth_year: number | null;
};

export type Medicine = {
  id: string;
  medicine_name: string;
  medicine_cue: string | null;
  instructions: string;
  reminder_time: string;
  start_date: string;
  end_date: string | null;
  is_active: boolean;
};

export type Appointment = {
  id: string;
  title: string;
  scheduled_at: string;
  location: string;
  preparation_instructions: string | null;
};

export type Outcome =
  | "reported_taken"
  | "reported_not_taken"
  | "snoozed"
  | "uncertain"
  | "unconfirmed"
  | "stopped"
  | "acknowledged";

/** What Bolna last reported about a call. It says nothing about whether a medicine was taken. */
export type CallState = {
  callback_at: string | null;
  last_call_at: string | null;
  last_call_status: string | null;
};

export type TodayMedicine = CallState & {
  reminder_id: string;
  medicine_name: string;
  instructions: string;
  scheduled_at: string;
  status: "upcoming" | "time_passed";
  outcome: Outcome;
};

export type TodayAppointment = Appointment & CallState & { outcome: Outcome };

export type Followup = {
  id: string;
  reason: string;
  urgency: "normal" | "urgent";
  created_at: string;
};

export type Today = {
  calls_enabled: boolean;
  followups: Followup[];
  recipient: Recipient;
  today: string;
  medicines: TodayMedicine[];
  appointments: TodayAppointment[];
};

export type OverviewItem = {
  recipient: Recipient;
  not_confirmed: number;
  reported_not_taken: number;
  uncertain: number;
  followups: number;
  urgent_followups: number;
  next_medicine: TodayMedicine | null;
  next_appointment: Appointment | null;
};

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type ValidationIssue = { loc: (string | number)[]; msg: string };

function errorMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationIssue[])
      .map(({ loc, msg }) => {
        if (msg.startsWith("Value error, ")) return msg.slice("Value error, ".length);
        const field = String(loc.at(-1) ?? "").replaceAll("_", " ");
        return `${field.charAt(0).toUpperCase()}${field.slice(1)}: ${msg}`;
      })
      .join(". ");
  }
  return "Something went wrong. Please try again.";
}

export async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const token = (await supabase?.auth.getSession())?.data.session?.access_token;
  if (!token) throw new ApiError(401, "Please sign in again.");

  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Saath's server can't be reached. Check your connection and try again.");
  }
  const result: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage((result as { detail?: unknown })?.detail));
  }
  return result as T;
}

/**
 * Loads a resource, and again every `refreshMs` if given. `reload` keeps showing the current data
 * until the new data arrives.
 */
export function useResource<T>(path: string, refreshMs?: number) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();

  const reload = useCallback(async () => {
    try {
      setData(await request<T>(path));
      setError(undefined);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    }
  }, [path]);

  useEffect(() => {
    void reload();
    if (!refreshMs) return;
    const timer = setInterval(() => void reload(), refreshMs);
    return () => clearInterval(timer);
  }, [reload, refreshMs]);
  return { data, error, reload };
}
