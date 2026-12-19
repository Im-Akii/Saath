import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useResource, type Recipient } from "./api";
import { Appointments } from "./pages/Appointments";
import { Medicines } from "./pages/Medicines";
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
  const { data, error, reload } = useResource<Recipient>("recipient");
  const [saved, setSaved] = useState<Recipient>();
  const recipient = saved ?? data;
  const needsProfile = !recipient && error?.status === 404;

  return (
    <>
      <header className="topbar">
        <span className="wordmark">Saath</span>
        {recipient && (
          <nav aria-label="Main">
            <NavLink to="/today">Today</NavLink>
            <NavLink to="/medicines">Medicines</NavLink>
            <NavLink to="/appointments">Appointments</NavLink>
            <NavLink to="/profile">Profile</NavLink>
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
      <main>
        {needsProfile && <Profile recipient={null} onSaved={setSaved} />}
        {!recipient && error && !needsProfile && (
          <ErrorNote retry={() => void reload()}>{error.message}</ErrorNote>
        )}
        {!recipient && !error && <Loading />}
        {recipient && (
          <Routes>
            <Route path="/today" element={<Today />} />
            <Route path="/medicines" element={<Medicines recipient={recipient} />} />
            <Route path="/appointments" element={<Appointments recipient={recipient} />} />
            <Route
              path="/profile"
              element={<Profile recipient={recipient} onSaved={setSaved} />}
            />
            <Route path="*" element={<Navigate to="/today" replace />} />
          </Routes>
        )}
      </main>
    </>
  );
}
