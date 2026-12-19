import { createClient } from "@supabase/supabase-js";

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;

/** Used for sign-in only. All application data goes through the Saath API. */
export const supabase = url && key ? createClient(url, key) : null;
