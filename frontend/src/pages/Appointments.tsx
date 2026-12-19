import { request, useResource, type Appointment, type Recipient } from "../api";
import { dayIn, timeIn, zoneLabel } from "../format";
import { ErrorNote, Field, Form, Loading, Status } from "../ui";

const isPast = (appointment: Appointment) => new Date(appointment.scheduled_at) <= new Date();

export function Appointments({ recipient }: { recipient: Recipient }) {
  const path = `recipients/${recipient.id}/appointments`;
  const { data, error, reload } = useResource<Appointment[]>(path);
  const zone = recipient.timezone;

  // Soonest first, then past appointments with the most recent first.
  const ordered = data && [
    ...data.filter((appointment) => !isPast(appointment)),
    ...data.filter(isPast).reverse(),
  ];

  async function add(values: Record<string, string>) {
    await request(path, "POST", values);
    await reload();
  }

  return (
    <>
      <h1>Appointments for {recipient.name}</h1>
      <p className="note">
        Saath keeps a reminder only. To book, move or cancel an appointment, contact the clinic.
      </p>
      <div className="columns">
        <section aria-label="Appointment list">
          {error && <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>}
          {!ordered && !error && <Loading />}
          {ordered?.length === 0 && <p className="card">No appointments yet.</p>}
          {ordered && ordered.length > 0 && (
            <ul className="card rows">
              {ordered.map((appointment) => (
                <li key={appointment.id} className="row">
                  <span className="row-time">{timeIn(appointment.scheduled_at, zone)}</span>
                  <div className="row-main">
                    <h3>{appointment.title}</h3>
                    <p>{dayIn(appointment.scheduled_at, zone)}</p>
                    <p>{appointment.location}</p>
                    {appointment.preparation_instructions && (
                      <p>Clinic's preparation: {appointment.preparation_instructions}</p>
                    )}
                  </div>
                  <div className="row-side">
                    {isPast(appointment) ? (
                      <Status kind="off">Past</Status>
                    ) : (
                      <Status kind="soon">Upcoming</Status>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="add-appointment">
          <h2 id="add-appointment">Add an appointment</h2>
          <Form onSubmit={add} submitLabel="Add appointment">
            <Field label="What is it for?">
              <input name="title" maxLength={200} required />
            </Field>
            <Field label="Date and time" hint={`Clock time in ${zoneLabel(zone)}`}>
              <input name="scheduled_local" type="datetime-local" required />
            </Field>
            <Field label="Location">
              <input name="location" maxLength={300} required />
            </Field>
            <Field
              label="Preparation (optional)"
              hint="Only what the clinic told you, for example what to bring"
            >
              <textarea name="preparation_instructions" rows={3} maxLength={1000} />
            </Field>
          </Form>
        </section>
      </div>
    </>
  );
}
