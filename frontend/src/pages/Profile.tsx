import { useState } from "react";
import { request, type Recipient } from "../api";
import { LANGUAGES, TIMEZONES, zoneLabel } from "../format";
import { Field, Form } from "../ui";

export function Profile({
  recipient,
  isFirst,
  onSaved,
}: {
  recipient: Recipient | null;
  isFirst: boolean;
  onSaved: (recipient: Recipient) => Promise<void>;
}) {
  const [saved, setSaved] = useState(false);
  const zones = new Set([...(recipient ? [recipient.timezone] : []), ...Object.keys(TIMEZONES)]);

  async function save(values: Record<string, string>) {
    setSaved(false);
    const result = recipient
      ? await request<Recipient>(`recipients/${recipient.id}`, "PUT", values)
      : await request<Recipient>("recipients", "POST", values);
    await onSaved(result);
    setSaved(true);
  }

  return (
    <div className="narrow">
      <h1>{recipient ? `Profile for ${recipient.name}` : isFirst ? "Who are you caring for?" : "Add a person"}</h1>
      {!recipient && (
        <p className="muted">Add their details first. You can then enter medicines and appointments.</p>
      )}
      <Form
        key={JSON.stringify(recipient)}
        onSubmit={save}
        submitLabel={recipient ? "Save changes" : "Save person"}
      >
        <Field label="Their name">
          <input name="name" defaultValue={recipient?.name} maxLength={120} required />
        </Field>
        <Field label="Their phone number" hint="Include the country code, for example +91 98765 43210">
          <input name="phone" type="tel" defaultValue={recipient?.phone ?? "+91 "} required />
        </Field>
        <Field label="Language they prefer to speak">
          <select name="language" defaultValue={recipient?.language ?? "hi"}>
            {Object.entries(LANGUAGES).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Where they live" hint="Reminder times follow the clock in this place">
          <select name="timezone" defaultValue={recipient?.timezone ?? "Asia/Kolkata"}>
            {[...zones].map((zone) => (
              <option key={zone} value={zone}>
                {zoneLabel(zone)}
              </option>
            ))}
          </select>
        </Field>
      </Form>
      {saved && (
        <p className="note note-ok" role="status">
          Profile saved.
        </p>
      )}
    </div>
  );
}
