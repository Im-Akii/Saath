import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { useEffect, useState } from "react";
import {
  Link,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import { useResource, type Recipient } from "./api";
import { Appointments } from "./pages/Appointments";
import { Medicines } from "./pages/Medicines";
import { People } from "./pages/People";
import { Profile } from "./pages/Profile";
import { SignIn } from "./pages/SignIn";
import { Today } from "./pages/Today";
import { supabase } from "./supabase";
import { ErrorNote, Loading } from "./ui";

export function App() {
  if (!supabase) {
    return (
      <main className="narrow">
        <p className="wordmark">Saath</p>
        <h1>Setup needed</h1>
        <p>
          Copy <code>frontend/.env.example</code> to <code>frontend/.env.local</code>, fill in the
          Supabase URL and publishable key, then restart the dev server.
        </p>
      </main>
    );
  }
  return <SessionGate client={supabase} />;
}

function SessionGate({ client }: { client: SupabaseClient }) {
  const [session, setSession] = useState<Session | null>();

  useEffect(() => {
    const { data } = client.auth.onAuthStateChange((_event, next) => setSession(next));
    return () => data.subscription.unsubscribe();
  }, [client]);

  if (session === undefined) return <Loading />;
  if (session === null) return <SignIn client={client} />;
  // Keyed by user, so one caregiver's data never stays on screen for the next.
  return <Workspace key={session.user.id} client={client} email={session.user.email} />;
}

function Workspace({ client, email }: { client: SupabaseClient; email: string | undefined }) {
  const { data: people, error, reload } = useResource<Recipient[]>("recipients");
  const navigate = useNavigate();

  async function added(person: Recipient) {
    await reload();
    void navigate(`/people/${person.id}/today`);
  }

  return (
    <>
      <header className="topbar">
        <Link to="/" className="wordmark">
          Saath
        </Link>
        {people && people.length > 0 && (
          <nav aria-label="Main">
            <NavLink to="/people" end>
              People
            </NavLink>
          </nav>
        )}
        <div className="account">
          <span className="account-email">{email}</span>
          <button
            type="button"
            className="button-quiet"
            onClick={() => void client.auth.signOut({ scope: "local" })}
          >
            Sign out
          </button>
        </div>
      </header>
      {!people && (
        <main>
          {error ? (
            <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>
          ) : (
            <Loading />
          )}
        </main>
      )}
      {people && (
        <Routes>
          <Route
            path="/people/new"
            element={
              <main>
                <Profile recipient={null} isFirst={people.length === 0} onSaved={added} />
              </main>
            }
          />
          {people.length > 0 && (
            <>
              <Route
                path="/people"
                element={
                  <main>
                    <People />
                  </main>
                }
              />
              <Route
                path="/people/:personId/*"
                element={<PersonPages people={people} onChanged={reload} />}
              />
            </>
          )}
          <Route path="*" element={<Navigate to={homeFor(people)} replace />} />
        </Routes>
      )}
    </>
  );
}

function homeFor(people: Recipient[]) {
  if (people.length === 0) return "/people/new";
  return people.length === 1 ? `/people/${people[0]!.id}/today` : "/people";
}

function PersonPages({
  people,
  onChanged,
}: {
  people: Recipient[];
  onChanged: () => Promise<void>;
}) {
  const { personId } = useParams();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const person = people.find(({ id }) => id === personId);
  if (!person) return <Navigate to="/people" replace />;

  const base = `/people/${person.id}`;
  const page = pathname.split("/")[3] ?? "today";

  return (
    <>
      <div className="personbar">
        {people.length > 1 ? (
          <select
            aria-label="Person you are viewing"
            value={person.id}
            onChange={(event) => void navigate(`/people/${event.target.value}/${page}`)}
          >
            {people.map(({ id, name }) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        ) : (
          <strong>{person.name}</strong>
        )}
        <nav aria-label={`Pages for ${person.name}`}>
          <NavLink to={`${base}/today`}>Today</NavLink>
          <NavLink to={`${base}/medicines`}>Medicines</NavLink>
          <NavLink to={`${base}/appointments`}>Appointments</NavLink>
          <NavLink to={`${base}/profile`}>Profile</NavLink>
        </nav>
      </div>
      {/* Keyed by person, so nothing typed or loaded for one person carries over to another. */}
      <main key={person.id}>
        <Routes>
          <Route path="today" element={<Today recipient={person} />} />
          <Route path="medicines" element={<Medicines recipient={person} />} />
          <Route path="appointments" element={<Appointments recipient={person} />} />
          <Route
            path="profile"
            element={<Profile recipient={person} isFirst={false} onSaved={onChanged} />}
          />
          <Route path="*" element={<Navigate to={`${base}/today`} replace />} />
        </Routes>
      </main>
    </>
  );
}
