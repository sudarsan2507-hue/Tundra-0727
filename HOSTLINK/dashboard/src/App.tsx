import { createContext, useContext, useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { api, auth } from "./services/api";
import { live } from "./services/live";
import type { User } from "./services/types";
import { inApp } from "./services/app";
import AppHome from "./pages/AppHome";
import AuditPage from "./pages/AuditPage";
import DeviceDetailPage from "./pages/DeviceDetailPage";
import DevicesPage from "./pages/DevicesPage";
import LoginPage from "./pages/LoginPage";
import OverviewPage from "./pages/OverviewPage";
import PairPage from "./pages/PairPage";
import SessionPage from "./pages/SessionPage";
import UsersPage from "./pages/UsersPage";

interface AuthCtx { user: User | null; setUser: (u: User | null) => void; logout: () => void }
const Ctx = createContext<AuthCtx>({ user: null, setUser: () => undefined, logout: () => undefined });
export const useAuth = () => useContext(Ctx);

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const logout = () => { auth.set(null); live.stop(); setUser(null); };

  useEffect(() => {
    const onLogout = () => { live.stop(); setUser(null); };
    window.addEventListener("hostlink:logout", onLogout);
    if (auth.token) api.me().then(setUser).catch(() => auth.set(null)).finally(() => setReady(true));
    else setReady(true);
    return () => window.removeEventListener("hostlink:logout", onLogout);
  }, []);

  useEffect(() => { if (user) live.start(); }, [user]);

  if (!ready) return <div className="center muted">Loading…</div>;
  if (!user) return <LoginPage onLogin={setUser} />;

  return (
    <Ctx.Provider value={{ user, setUser, logout }}>
      <Layout>
        <Routes>
          <Route path="/" element={inApp ? <AppHome /> : <OverviewPage />} />
          <Route path="/devices" element={<DevicesPage />} />
          <Route path="/devices/:id" element={<DeviceDetailPage />} />
          <Route path="/sessions/:id" element={<SessionPage />} />
          <Route path="/pair" element={<PairPage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="/users" element={<UsersPage />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout>
    </Ctx.Provider>
  );
}
