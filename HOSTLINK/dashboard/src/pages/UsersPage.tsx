import { useEffect, useState, type FormEvent } from "react";
import { api } from "../services/api";
import type { User } from "../services/types";

export default function UsersPage() {
  const [users, setUsers] = useState<(User & { active: boolean })[]>([]);
  const [form, setForm] = useState({ username: "", password: "", role: "operator" });
  const [error, setError] = useState<string | null>(null);
  const load = () => api.users().then(setUsers).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  async function create(e: FormEvent) {
    e.preventDefault(); setError(null);
    try { await api.createUser(form.username, form.password, form.role); setForm({ username: "", password: "", role: "operator" }); load(); }
    catch (err: any) { setError(err.message); }
  }

  return (
    <>
      <h1>Users</h1>
      <div className="card">
        <p className="muted small">admin: everything · operator: run sessions, commands, files · viewer: read-only</p>
        <table className="table">
          <thead><tr><th>User</th><th>Role</th><th>Active</th><th /></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.username}</td>
                <td>
                  <select value={u.role} onChange={(e) => api.updateUser(u.id, { role: e.target.value }).then(load)}>
                    <option>admin</option><option>operator</option><option>viewer</option>
                  </select>
                </td>
                <td>{u.active ? "yes" : "no"}</td>
                <td><button onClick={() => api.updateUser(u.id, { active: !u.active }).then(load)}>{u.active ? "Disable" : "Enable"}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form className="card narrow" onSubmit={create}>
        <h2>Add user</h2>
        <div className="row">
          <input placeholder="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          <input placeholder="password (min 10)" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            <option>operator</option><option>viewer</option><option>admin</option>
          </select>
          <button className="primary">Create</button>
        </div>
        {error && <div className="error">{error}</div>}
      </form>
    </>
  );
}
