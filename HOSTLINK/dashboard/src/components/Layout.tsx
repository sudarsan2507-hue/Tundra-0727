import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useAuth } from "../App";
import { inApp } from "../services/app";
import { live } from "../services/live";

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const [online, setOnline] = useState(live.connected);
  useEffect(() => {
    const a = live.on("hello", () => setOnline(true));
    const b = live.on("connection", (e) => setOnline(e.connected));
    return () => { a(); b(); };
  }, []);
  if (inApp) return ( // the phone app: a slim bar, no side menu
    <div className="app-shell">
      <header className="app-top">
        <NavLink to="/" className="brand">HOST<span>LINK</span></NavLink>
        <span className="grow" />
        <div className={online ? "dot on" : "dot"} title={online ? "connected" : "reconnecting"} />
        <span className="muted small">{user?.username}</span>
        <button className="link" onClick={logout}>Sign out</button>
      </header>
      <main className="app-main">{children}</main>
    </div>
  );
  return (
    <div className="shell">
      <aside className="nav">
        <div className="brand">HOST<span>LINK</span></div>
        <NavLink to="/" end>Dashboard</NavLink>
        <NavLink to="/devices">Devices</NavLink>
        {user?.role === "admin" && <NavLink to="/pair">Pair device</NavLink>}
        <NavLink to="/audit">Audit log</NavLink>
        {user?.role === "admin" && <NavLink to="/users">Users</NavLink>}
        <div className="nav-foot">
          <div className={online ? "dot on" : "dot"} title={online ? "live channel connected" : "reconnecting"} />
          <span>{user?.username} · {user?.role}</span>
          <button className="link" onClick={logout}>Sign out</button>
        </div>
      </aside>
      <main className="content">{children}</main>
    </div>
  );
}
