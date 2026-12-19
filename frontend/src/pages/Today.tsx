import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ApiError,
  request,
  useResource,
  type Outcome,
  type Recipient,
  type Today as TodayData,
  type TodayMedicine,
} from "../api";
import { dayIn, isoDateIn, plainDate, timeIn, zoneLabel } from "../format";
import { ErrorNote, Loading, Status } from "../ui";

const OUTCOMES: Record<Outcome, { kind: "on" | "off" | "soon" | "alert" | "unsure"; label: string }> =
  {
    reported_taken: { kind: "on", label: "Reported taken" },
    reported_not_taken: { kind: "alert", label: "Reported not taken" },
    snoozed: { kind: "soon", label: "Asked for a callback" },
    uncertain: { kind: "unsure", label: "Not sure" },
    unconfirmed: { kind: "off", label: "Not confirmed" },
  };

const CHOICES: [Outcome, string][] = [
  ["reported_taken", "Taken"],
  ["reported_not_taken", "Not taken"],
  ["uncertain", "Not sure"],
];

function MedicineRow({
  medicine,
  recipient,
  onChanged,
}: {
  medicine: TodayMedicine;
  recipient: Recipient;
  onChanged: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const confirmed = medicine.outcome !== "unconfirmed";
  const upcoming = !confirmed && medicine.status === "upcoming";
  const { kind, label } = OUTCOMES[medicine.outcome];

  async function record(outcome: Outcome) {
    setBusy(true);
    setError(undefined);
    try {
      await request(
        `recipients/${recipient.id}/reminders/${medicine.reminder_id}/outcome`,
        "PUT",
        { outcome },
      );
      await onChanged();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "That was not saved. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="row">
      <span className="row-time">{timeIn(medicine.scheduled_at, recipient.timezone)}</span>
      <div className="row-main">
        <h3>{medicine.medicine_name}</h3>
        <p>{medicine.instructions}</p>
        {!upcoming && (
          <div className="actions" role="group" aria-label={`Outcome for ${medicine.medicine_name}`}>
            {confirmed ? (
              <button
                type="button"
                className="button-quiet"
                disabled={busy}
                onClick={() => void record("unconfirmed")}
              >
                Undo
              </button>
            ) : (
              CHOICES.map(([outcome, text]) => (
                <button
                  key={outcome}
                  type="button"
                  className="button-quiet"
                  disabled={busy}
                  onClick={() => void record(outcome)}
                >
                  {text}
                </button>
              ))
            )}
          </div>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
      <div className="row-side">
        {upcoming ? <Status kind="soon">Upcoming</Status> : <Status kind={kind}>{label}</Status>}
      </div>
    </li>
  );
}

export function Today({ recipient }: { recipient: Recipient }) {
  // Refreshing keeps the "Upcoming" labels honest while the page stays open.
  const { data, error, reload } = useResource<TodayData>(
    `recipients/${recipient.id}/today`,
    60_000,
  );

  if (!data) {
    return error ? (
      <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>
    ) : (
      <Loading />
    );
  }
  const { medicines, appointments } = data;
  const zone = recipient.timezone;

  return (
    <>
      <div>
        <h1>{plainDate(data.today, "long")}</h1>
        <p className="muted">
          {recipient.name}'s day. Times are for {zoneLabel(zone)}.
        </p>
      </div>
      {error && (
        <ErrorNote retry={() => void reload()}>
          This page may be out of date. {error.message}
        </ErrorNote>
      )}
      <p className="note">
        Reminder calls are not switched on yet. Saath is not phoning {recipient.name}.
      </p>

      <section aria-labelledby="medicines-today">
        <h2 id="medicines-today">Medicines today</h2>
        {medicines.length === 0 ? (
          <p className="card">
            No medicines are scheduled today. <Link to="../medicines">Go to medicines</Link>
          </p>
        ) : (
          <>
            <ul className="card rows">
              {medicines.map((medicine) => (
                <MedicineRow
                  key={medicine.reminder_id}
                  medicine={medicine}
                  recipient={recipient}
                  onChanged={reload}
                />
              ))}
            </ul>
            <p className="muted small">
              Record only what {recipient.name} or someone with them has told you. “Not confirmed” means
              nobody has said either way. It does not mean a missed dose.
            </p>
          </>
        )}
      </section>

      <section aria-labelledby="appointments-soon">
        <h2 id="appointments-soon">Appointments in the next 7 days</h2>
        {appointments.length === 0 ? (
          <p className="card">
            No appointments in the next 7 days. <Link to="../appointments">Go to appointments</Link>
          </p>
        ) : (
          <ul className="card rows">
            {appointments.map((appointment) => (
              <li key={appointment.id} className="row">
                <span className="row-time">{timeIn(appointment.scheduled_at, zone)}</span>
                <div className="row-main">
                  <h3>{appointment.title}</h3>
                  <p>{appointment.location}</p>
                  {appointment.preparation_instructions && (
                    <p>Clinic's preparation: {appointment.preparation_instructions}</p>
                  )}
                </div>
                <div className="row-side">
                  <Status kind="soon">
                    {isoDateIn(zone, new Date(appointment.scheduled_at)) === data.today
                      ? "Today"
                      : dayIn(appointment.scheduled_at, zone)}
                  </Status>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
