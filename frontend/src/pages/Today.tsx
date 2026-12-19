import { Link } from "react-router-dom";
import {
  request,
  useResource,
  type CallState,
  type Followup,
  type Outcome,
  type Recipient,
  type Today as TodayData,
  type TodayAppointment,
  type TodayMedicine,
} from "../api";
import { dayIn, isoDateIn, plainDate, timeIn, zoneLabel } from "../format";
import { ErrorNote, Loading, Status, useAction } from "../ui";

const OUTCOMES: Record<Outcome, { kind: "on" | "off" | "soon" | "alert" | "unsure"; label: string }> =
  {
    reported_taken: { kind: "on", label: "Reported taken" },
    reported_not_taken: { kind: "alert", label: "Reported not taken" },
    snoozed: { kind: "soon", label: "Asked for a callback" },
    uncertain: { kind: "unsure", label: "Not sure" },
    unconfirmed: { kind: "off", label: "Not confirmed" },
    stopped: { kind: "alert", label: "Asked for no more calls" },
    acknowledged: { kind: "on", label: "Heard the reminder" },
  };

const CHOICES: [Outcome, string][] = [
  ["reported_taken", "Taken"],
  ["reported_not_taken", "Not taken"],
  ["uncertain", "Not sure"],
];

const CALL_STATUS: Record<string, string> = {
  scheduled: "arranged",
  queued: "being placed",
  rescheduled: "being placed",
  initiated: "being placed",
  ringing: "ringing",
  "in-progress": "in progress",
  "call-disconnected": "ended",
  completed: "ended",
  "no-answer": "not answered",
  busy: "line was busy",
  stopped: "cancelled",
  canceled: "cancelled",
};

const isComing = (at: string | null): at is string => at !== null && new Date(at) > new Date();

const UNANSWERED = ["busy", "no-answer", "failed"];

function CallNote({ item, zone }: { item: CallState; zone: string }) {
  if (isComing(item.callback_at)) {
    return <p className="muted small">Callback at {timeIn(item.callback_at, zone)}</p>;
  }
  if (!item.last_call_at || !item.last_call_status) return null;
  if (isComing(item.last_call_at) && !["stopped", "canceled"].includes(item.last_call_status)) {
    return (
      <p className="muted small">
        Not answered. Trying again at {timeIn(item.last_call_at, zone)}
      </p>
    );
  }
  return (
    <p className="muted small">
      {UNANSWERED.includes(item.last_call_status) && "Could not reach them. "}
      Last call, {timeIn(item.last_call_at, zone)}:{" "}
      {CALL_STATUS[item.last_call_status] ?? "did not go through"}
    </p>
  );
}

const canCall = (item: CallState & { outcome: Outcome }) =>
  !isComing(item.callback_at) &&
  !["reported_taken", "acknowledged", "stopped"].includes(item.outcome);

type RowProps = { recipient: Recipient; callsEnabled: boolean; onChanged: () => Promise<void> };

function CallButton({
  path,
  about,
  recipient,
  action,
  onChanged,
}: {
  path: string;
  about: string;
  recipient: Recipient;
  action: ReturnType<typeof useAction>;
  onChanged: () => Promise<void>;
}) {
  function call() {
    const question = `Call ${recipient.name} now on ${recipient.phone} about ${about}? Their phone will ring.`;
    if (!window.confirm(question)) return;
    void action.run(async () => {
      await request(`recipients/${recipient.id}/${path}/call`, "POST");
      await onChanged();
    });
  }
  return (
    <button type="button" className="button-quiet" disabled={action.busy} onClick={call}>
      Call now<span className="visually-hidden"> about {about}</span>
    </button>
  );
}

function FollowupRow({
  followup,
  recipient,
  onChanged,
}: Omit<RowProps, "callsEnabled"> & { followup: Followup }) {
  const { busy, error, run } = useAction();
  const zone = recipient.timezone;

  return (
    <li className="row">
      <span className="row-time">{timeIn(followup.created_at, zone)}</span>
      <div className="row-main">
        <p>{followup.reason}</p>
        <p className="muted small">{dayIn(followup.created_at, zone)}</p>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
      <div className="row-side">
        <Status kind={followup.urgency === "urgent" ? "alert" : "unsure"}>
          {followup.urgency === "urgent" ? "Urgent" : "Not urgent"}
        </Status>
        <button
          type="button"
          className="button-quiet"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await request(`recipients/${recipient.id}/followups/${followup.id}/handled`, "POST");
              await onChanged();
            })
          }
        >
          Mark as handled
        </button>
      </div>
    </li>
  );
}

function MedicineRow({
  medicine,
  recipient,
  callsEnabled,
  onChanged,
}: RowProps & { medicine: TodayMedicine }) {
  const action = useAction();
  const { busy, error } = action;
  const confirmed = medicine.outcome !== "unconfirmed";
  const upcoming = !confirmed && medicine.status === "upcoming";
  const { kind, label } = OUTCOMES[medicine.outcome];

  const record = (outcome: Outcome) =>
    action.run(async () => {
      await request(
        `recipients/${recipient.id}/reminders/${medicine.reminder_id}/outcome`,
        "PUT",
        { outcome },
      );
      await onChanged();
    });

  return (
    <li className="row">
      <span className="row-time">{timeIn(medicine.scheduled_at, recipient.timezone)}</span>
      <div className="row-main">
        <h3>{medicine.medicine_name}</h3>
        <p>{medicine.instructions}</p>
        <CallNote item={medicine} zone={recipient.timezone} />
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
            {callsEnabled && canCall(medicine) && (
              <CallButton
                path={`reminders/${medicine.reminder_id}`}
                about={medicine.medicine_name}
                recipient={recipient}
                action={action}
                onChanged={onChanged}
              />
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

function AppointmentRow({
  appointment,
  today,
  recipient,
  callsEnabled,
  onChanged,
}: RowProps & { appointment: TodayAppointment; today: string }) {
  const action = useAction();
  const zone = recipient.timezone;
  const { kind, label } = OUTCOMES[appointment.outcome];

  return (
    <li className="row">
      <span className="row-time">{timeIn(appointment.scheduled_at, zone)}</span>
      <div className="row-main">
        <h3>{appointment.title}</h3>
        <p>{appointment.location}</p>
        {appointment.preparation_instructions && (
          <p>Clinic's preparation: {appointment.preparation_instructions}</p>
        )}
        <CallNote item={appointment} zone={zone} />
        {callsEnabled && canCall(appointment) && (
          <div className="actions">
            <CallButton
              path={`appointments/${appointment.id}`}
              about={appointment.title}
              recipient={recipient}
              action={action}
              onChanged={onChanged}
            />
          </div>
        )}
        {action.error && <ErrorNote>{action.error}</ErrorNote>}
      </div>
      <div className="row-side">
        <Status kind="soon">
          {isoDateIn(zone, new Date(appointment.scheduled_at)) === today
            ? "Today"
            : dayIn(appointment.scheduled_at, zone)}
        </Status>
        {appointment.outcome !== "unconfirmed" && <Status kind={kind}>{label}</Status>}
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
  const { medicines, appointments, followups, calls_enabled: callsEnabled } = data;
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
        {callsEnabled
          ? `Saath does not phone by itself yet. ${recipient.name} gets a call only when you choose “Call now” or they asked for a callback. If nobody answers, Saath tries up to twice more, 5 minutes apart.`
          : `Reminder calls are not switched on yet. Saath is not phoning ${recipient.name}.`}
      </p>

      {followups.length > 0 && (
        <section aria-labelledby="help-requests">
          <h2 id="help-requests">{recipient.name} asked for your help</h2>
          <ul className="card rows">
            {followups.map((followup) => (
              <FollowupRow
                key={followup.id}
                followup={followup}
                recipient={recipient}
                onChanged={reload}
              />
            ))}
          </ul>
        </section>
      )}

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
                  callsEnabled={callsEnabled}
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
              <AppointmentRow
                key={appointment.id}
                appointment={appointment}
                today={data.today}
                recipient={recipient}
                callsEnabled={callsEnabled}
                onChanged={reload}
              />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
