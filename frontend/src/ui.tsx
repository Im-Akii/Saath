import { useState, type FormEvent, type ReactNode } from "react";
import { ApiError } from "./api";

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {hint && <span className="field-hint">{hint}</span>}
      {children}
    </label>
  );
}

export function Status({
  kind,
  children,
}: {
  kind: "on" | "off" | "soon" | "alert" | "unsure";
  children: ReactNode;
}) {
  return <span className={`status status-${kind}`}>{children}</span>;
}

export function ErrorNote({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return (
    <div className="note note-error" role="alert">
      <p>{children}</p>
      {retry && (
        <button type="button" className="button-quiet" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

/** Runs one request at a time and keeps the reason if it fails. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export const Loading = () => (
  <p className="muted" role="status">
    Loading…
  </p>
);

/** Submits text fields once, clears them on success, and shows the server's reason on failure. */
export function Form({
  onSubmit,
  submitLabel,
  children,
}: {
  onSubmit: (values: Record<string, string>) => Promise<void>;
  submitLabel: string;
  children: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(
      [...new FormData(form)].map(([name, value]) => [name, String(value)]),
    );
    setBusy(true);
    setError(undefined);
    try {
      await onSubmit(values);
      form.reset();
    } catch (reason) {
      setError(
        reason instanceof ApiError ? reason.message : "Something went wrong. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card form" onSubmit={(event) => void submit(event)}>
      {children}
      {error && <ErrorNote>{error}</ErrorNote>}
      <button type="submit" disabled={busy}>
        {busy ? "Please wait…" : submitLabel}
      </button>
    </form>
  );
}
