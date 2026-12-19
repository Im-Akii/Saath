import { useState } from "react";
import { ApiError, request, useResource, type Medicine, type Recipient } from "../api";
import { isoDateIn, plainDate, plainTime } from "../format";
import { ErrorNote, Field, Form, Loading, Status } from "../ui";

const hasEnded = (medicine: Medicine, today: string) =>
  medicine.end_date !== null && medicine.end_date < today;

function MedicineStatus({ medicine, today }: { medicine: Medicine; today: string }) {
  if (hasEnded(medicine, today)) return <Status kind="off">Ended</Status>;
  if (!medicine.is_active) return <Status kind="off">Paused</Status>;
  if (medicine.start_date > today) return <Status kind="soon">Not started</Status>;
  return <Status kind="on">Active</Status>;
}

export function Medicines({ recipient }: { recipient: Recipient }) {
  const path = `recipients/${recipient.id}/medicines`;
  const { data, error, reload } = useResource<Medicine[]>(path);
  const [changing, setChanging] = useState<string>();
  const [changeError, setChangeError] = useState<string>();
  const today = isoDateIn(recipient.timezone);

  async function add(values: Record<string, string>) {
    await request(path, "POST", { ...values, end_date: values.end_date || null });
    await reload();
  }

  async function toggle(medicine: Medicine) {
    setChanging(medicine.id);
    setChangeError(undefined);
    try {
      await request(`${path}/${medicine.id}`, "PATCH", { is_active: !medicine.is_active });
      await reload();
    } catch (reason) {
      setChangeError(reason instanceof ApiError ? reason.message : "That change was not saved.");
    } finally {
      setChanging(undefined);
    }
  }

  return (
    <>
      <h1>Medicines for {recipient.name}</h1>
      <div className="columns">
        <section aria-label="Medicine schedules">
          {error && <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>}
          {changeError && <ErrorNote>{changeError}</ErrorNote>}
          {!data && !error && <Loading />}
          {data?.length === 0 && (
            <p className="card">No medicines yet. Add the first one from the prescription.</p>
          )}
          {data && data.length > 0 && (
            <>
              <ul className="card rows">
                {data.map((medicine) => (
                  <li key={medicine.id} className="row">
                    <span className="row-time">{plainTime(medicine.reminder_time)}</span>
                    <div className="row-main">
                      <h3>{medicine.medicine_name}</h3>
                      {medicine.medicine_cue && <p>Looks like: {medicine.medicine_cue}</p>}
                      <p>{medicine.instructions}</p>
                      <p className="muted small">
                        Daily from {plainDate(medicine.start_date)}
                        {medicine.end_date ? ` to ${plainDate(medicine.end_date)}` : ", no end date"}
                      </p>
                    </div>
                    <div className="row-side">
                      <MedicineStatus medicine={medicine} today={today} />
                      {!hasEnded(medicine, today) && (
                        <button
                          type="button"
                          className="button-quiet"
                          disabled={changing === medicine.id}
                          onClick={() => void toggle(medicine)}
                        >
                          {medicine.is_active ? "Pause" : "Resume"}
                          <span className="visually-hidden">
                            {" "}
                            reminders for {medicine.medicine_name}
                          </span>
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
              <p className="muted small">
                Pausing stops reminders only. It is not advice to stop a medicine.
              </p>
            </>
          )}
        </section>

        <section aria-labelledby="add-medicine">
          <h2 id="add-medicine">Add a medicine</h2>
          <Form onSubmit={add} submitLabel="Add medicine">
            <Field label="Medicine name">
              <input name="medicine_name" maxLength={200} required />
            </Field>
            <Field
              label="What it looks like (optional)"
              hint="Said in reminder calls, for example “small white tablet”"
            >
              <input name="medicine_cue" maxLength={200} />
            </Field>
            <Field
              label="Prescribed instructions"
              hint="Copy these exactly from the doctor's prescription"
            >
              <textarea name="instructions" rows={3} maxLength={1000} required />
            </Field>
            <Field
              label="Daily reminder time"
              hint="For a medicine taken more than once a day, add it again for each time"
            >
              <input name="reminder_time" type="time" required />
            </Field>
            <div className="pair">
              <Field label="Start date">
                <input name="start_date" type="date" defaultValue={today} required />
              </Field>
              <Field label="End date (optional)">
                <input name="end_date" type="date" />
              </Field>
            </div>
          </Form>
        </section>
      </div>
    </>
  );
}
