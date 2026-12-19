export const LANGUAGES: Record<string, string> = {
  hi: "Hindi",
  en: "English",
  bn: "Bengali",
  gu: "Gujarati",
  kn: "Kannada",
  ml: "Malayalam",
  mr: "Marathi",
  pa: "Punjabi",
  ta: "Tamil",
  te: "Telugu",
};

export const TIMEZONES: Record<string, string> = {
  "Asia/Kolkata": "India (Kolkata)",
  "Asia/Dubai": "Gulf (Dubai)",
  "Asia/Singapore": "Singapore",
  "Europe/London": "United Kingdom (London)",
  "America/New_York": "US Eastern (New York)",
  "America/Chicago": "US Central (Chicago)",
  "America/Los_Angeles": "US Pacific (Los Angeles)",
};

export const zoneLabel = (zone: string) => TIMEZONES[zone] ?? zone;

/** An instant, shown as clock time in the older adult's timezone. */
export const timeIn = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat("en-IN", { timeZone, hour: "numeric", minute: "2-digit" }).format(
    new Date(iso),
  );

export const dayIn = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat("en-IN", {
    timeZone,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date(iso));

/** A calendar date (YYYY-MM-DD) that belongs to no timezone. */
export const plainDate = (value: string, style: "long" | "short" = "short") =>
  new Intl.DateTimeFormat("en-IN", {
    timeZone: "UTC",
    day: "numeric",
    month: style,
    year: "numeric",
    ...(style === "long" ? { weekday: "long" } : {}),
  }).format(new Date(`${value}T00:00:00Z`));

/** A wall-clock time (HH:MM:SS) that belongs to no timezone. */
export const plainTime = (value: string) => timeIn(`1970-01-01T${value}Z`, "UTC");

/** The calendar date (YYYY-MM-DD) of an instant in a timezone. */
export const isoDateIn = (timeZone: string, at = new Date()) => {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(at);
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
};
