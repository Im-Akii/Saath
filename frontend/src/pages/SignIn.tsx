import type { SupabaseClient } from "@supabase/supabase-js";
import { ApiError } from "../api";
import { Field, Form } from "../ui";

export function SignIn({ client }: { client: SupabaseClient }) {
  async function signIn(values: Record<string, string>) {
    const { error } = await client.auth.signInWithPassword({
      email: values.email ?? "",
      password: values.password ?? "",
    });
    if (error) {
      throw new ApiError(
        error.status ?? 0,
        error.code === "invalid_credentials"
          ? "That email and password don't match. Please check both and try again."
          : `Sign-in didn't work: ${error.message}`,
      );
    }
  }

  return (
    <main className="narrow">
      <p className="wordmark">Saath</p>
      <h1>Caregiver sign-in</h1>
      <p className="muted">Manage medicine and appointment reminders for the person you care for.</p>
      <Form onSubmit={signIn} submitLabel="Sign in">
        <Field label="Email">
          <input name="email" type="email" autoComplete="username" required />
        </Field>
        <Field label="Password">
          <input name="password" type="password" autoComplete="current-password" required />
        </Field>
      </Form>
    </main>
  );
}
