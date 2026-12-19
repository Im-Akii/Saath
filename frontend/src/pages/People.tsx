import { Link } from "react-router-dom";
import { useResource, type OverviewItem } from "../api";
import { dayIn, timeIn } from "../format";
import { ErrorNote, Loading, Status } from "../ui";

function Person({ item }: { item: OverviewItem }) {
  const { recipient, next_medicine, next_appointment } = item;
  const zone = recipient.timezone;
  const nothingToCheck = 
    !item.not_confirmed && !item.reported_not_taken && !item.uncertain && !item.followups;

  return (
    <li className="card person">
      <h2>
        <Link to={`/people/${recipient.id}/today`}>{recipient.name}</Link>
      </h2>
      <div className="actions">
        {item.followups > 0 && (
          <Status kind={item.urgent_followups > 0 ? "alert" : "unsure"}>
            {item.urgent_followups > 0 ? "Urgent: asked for your help" : "Asked for your help"}
          </Status>
        )}
        {item.reported_not_taken > 0 && (
          <Status kind="alert">{item.reported_not_taken} reported not taken</Status>
        )}
        {item.uncertain > 0 && <Status kind="unsure">{item.uncertain} not sure</Status>}
        {item.not_confirmed > 0 && <Status kind="off">{item.not_confirmed} not confirmed</Status>}
        {nothingToCheck && <Status kind="on">Nothing to check so far today</Status>}
      </div>
      <p>
        {next_medicine
          ? `Next medicine: ${next_medicine.medicine_name}, ${timeIn(next_medicine.scheduled_at, zone)}`
          : "No more medicines scheduled today"}
      </p>
      {next_appointment && (
        <p>
          Next appointment: {next_appointment.title}, {dayIn(next_appointment.scheduled_at, zone)},{" "}
          {timeIn(next_appointment.scheduled_at, zone)}
        </p>
      )}
    </li>
  );
}

export function People() {
  const { data, error, reload } = useResource<OverviewItem[]>("overview", 60_000);

  return (
    <>
      <div className="title-row">
        <h1>People you care for</h1>
        <Link className="button-link" to="/people/new">
          Add a person
        </Link>
      </div>
      {error && <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>}
      {!data && !error && <Loading />}
      {data && (
        <>
          <ul className="people">
            {data.map((item) => (
              <Person key={item.recipient.id} item={item} />
            ))}
          </ul>
          <p className="muted small">
            “Not confirmed” means nobody has said either way. It does not mean a missed dose.
          </p>
        </>
      )}
    </>
  );
}
