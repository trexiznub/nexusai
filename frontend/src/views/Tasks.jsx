import { useCallback, useEffect, useState } from "react";
import { Check, Pencil, Plus, Trash2 } from "lucide-react";
import { api, formatDue, WORKSPACES } from "../lib/api";
import { Dialog, Empty, Notice, useFeedback } from "../components/ui";

const BLANK = { title: "", description: "", priority: "medium", status: "todo", due_date: "", workspace: "productivity" };
const STATUS_LABEL = { todo: "To do", in_progress: "In progress", completed: "Done" };

export default function Tasks({ intent, clearIntent, onChanged }) {
  const { toast, confirm } = useFeedback();
  const [tasks, setTasks] = useState([]);
  const [summary, setSummary] = useState({});
  const [filter, setFilter] = useState("open");
  const [priority, setPriority] = useState("all");
  const [workspace, setWorkspace] = useState("");
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(BLANK);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [t, s] = await Promise.all([api.get("/api/tasks"), api.get("/api/tasks/summary")]);
      setTasks(t.tasks); setSummary(s.summary);
    } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const openEditor = task => {
    setEditing(task || "new");
    setForm(task ? { ...BLANK, ...task, due_date: task.due_date || "" } : BLANK);
    setError("");
  };
  useEffect(() => { if (intent === "new") { openEditor(null); clearIntent(); } }, [intent]); // eslint-disable-line

  const save = async e => {
    e.preventDefault();
    if (!form.title.trim()) return;
    setSaving(true);
    const payload = { title: form.title.trim(), description: form.description, priority: form.priority, status: form.status, due_date: form.due_date || null, workspace: form.workspace };
    try {
      if (editing === "new") await api.post("/api/tasks", payload);
      else await api.put(`/api/tasks/${editing.id}`, payload);
      setEditing(null); toast(editing === "new" ? "Task added" : "Task updated");
      load(); onChanged?.();
    } catch (err) { setError(err.message); } finally { setSaving(false); }
  };

  const toggle = async task => {
    const status = task.status === "completed" ? "todo" : "completed";
    setTasks(ts => ts.map(t => (t.id === task.id ? { ...t, status } : t))); // optimistic
    try { await api.put(`/api/tasks/${task.id}`, { status }); load(); onChanged?.(); }
    catch (e) { setError(e.message); load(); }
  };

  const remove = async task => {
    if (!(await confirm({ title: "Delete this task?", message: `“${task.title}” will be permanently removed.` }))) return;
    await api.del(`/api/tasks/${task.id}`);
    toast("Task deleted"); load(); onChanged?.();
  };

  const visible = tasks.filter(t =>
    (filter === "all" || (filter === "open" ? t.status !== "completed" : t.status === filter)) &&
    (priority === "all" || t.priority === priority) &&
    (!workspace || t.workspace === workspace));

  return (
    <div className="page"><div className="page-inner narrow view-enter">
      <div className="page-head">
        <div>
          <h2>Tasks</h2>
          <p>{summary.pending ?? 0} open{summary.due_today ? `, ${summary.due_today} due today` : ""}{summary.overdue ? `, ${summary.overdue} overdue` : ""}. {summary.completed ?? 0} completed.</p>
        </div>
        <div className="actions"><button className="btn btn-primary" onClick={() => openEditor(null)}><Plus /> Add task</button></div>
      </div>

      <Notice onClose={() => setError("")}>{!editing && error}</Notice>

      <div className="toolbar">
        <div className="segmented" role="tablist">
          {[["open", "Open"], ["in_progress", "In progress"], ["completed", "Done"], ["all", "All"]].map(([id, label]) => (
            <button key={id} className={filter === id ? "on" : ""} onClick={() => setFilter(id)} role="tab" aria-selected={filter === id}>{label}</button>
          ))}
        </div>
        <select className="mode-select" value={priority} onChange={e => setPriority(e.target.value)} aria-label="Priority">
          <option value="all">Any priority</option><option value="urgent">Urgent</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
        </select>
        <select className="mode-select" value={workspace} onChange={e => setWorkspace(e.target.value)} aria-label="Workspace">
          <option value="">All workspaces</option>
          {WORKSPACES.map(w => <option key={w.id} value={w.id}>{w.label}</option>)}
        </select>
      </div>

      <div className="panel task-list">
        {visible.length === 0 ? (
          <Empty title={tasks.length ? "Nothing matches these filters" : "Your task list is clear"}
            action={!tasks.length && <button className="btn btn-primary" onClick={() => openEditor(null)}><Plus /> Add your first task</button>}>
            {tasks.length ? "Try another filter." : "Tip: type “todo submit report tomorrow” in ⌘K to add one instantly."}
          </Empty>
        ) : visible.map(task => (
          <div key={task.id} className={`row ${task.status === "completed" ? "done" : ""}`}>
            <button className={`check pri-${task.priority} ${task.status === "completed" ? "done" : ""}`} onClick={() => toggle(task)}
              aria-label={task.status === "completed" ? "Mark as not done" : "Mark as done"}>
              {task.status === "completed" && <Check />}
            </button>
            <div className="grow">
              <div className="title">{task.title}</div>
              {task.description && <div className="task-desc">{task.description}</div>}
              <div className="task-meta">
                <span className={`chip ${task.is_overdue ? "bad" : ""}`}>{formatDue(task.due_date)}</span>
                {task.priority !== "medium" && <span className={`chip ${task.priority === "urgent" ? "bad" : task.priority === "high" ? "warn" : ""}`}>{task.priority}</span>}
                {task.status === "in_progress" && <span className="chip accent">In progress</span>}
                <span className="chip" style={{ textTransform: "capitalize" }}>{task.workspace || "productivity"}</span>
              </div>
            </div>
            <div className="row-actions">
              <button className="icon-btn" onClick={() => openEditor(task)} aria-label="Edit task"><Pencil /></button>
              <button className="icon-btn" onClick={() => remove(task)} aria-label="Delete task"><Trash2 /></button>
            </div>
          </div>
        ))}
      </div>

      <Dialog open={!!editing} onClose={() => !saving && setEditing(null)} labelledBy="task-title">
        <form onSubmit={save}>
          <h3 id="task-title">{editing === "new" ? "New task" : "Edit task"}</h3>
          <p className="lead">Stored locally in your Nexus database.</p>
          <Notice onClose={() => setError("")}>{error}</Notice>
          <div className="field"><label htmlFor="t-title">Title</label>
            <input id="t-title" className="input" value={form.title} maxLength={200} onChange={e => setForm({ ...form, title: e.target.value })} placeholder="What needs to get done?" required /></div>
          <div className="field"><label htmlFor="t-desc">Notes</label>
            <textarea id="t-desc" className="textarea" value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} placeholder="Optional details" rows={3} /></div>
          <div className="grid-2">
            <div className="field"><label htmlFor="t-pri">Priority</label>
              <select id="t-pri" className="select" value={form.priority} onChange={e => setForm({ ...form, priority: e.target.value })}>
                <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="urgent">Urgent</option></select></div>
            <div className="field"><label htmlFor="t-status">Status</label>
              <select id="t-status" className="select" value={form.status} onChange={e => setForm({ ...form, status: e.target.value })}>
                {Object.entries(STATUS_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
            <div className="field"><label htmlFor="t-due">Due date</label>
              <input id="t-due" type="date" className="input" value={form.due_date} onChange={e => setForm({ ...form, due_date: e.target.value })} /></div>
            <div className="field"><label htmlFor="t-ws">Workspace</label>
              <select id="t-ws" className="select" value={form.workspace} onChange={e => setForm({ ...form, workspace: e.target.value })}>
                {WORKSPACES.map(w => <option key={w.id} value={w.id}>{w.label}</option>)}</select></div>
          </div>
          <div className="actions">
            <button type="button" className="btn btn-secondary" onClick={() => setEditing(null)} disabled={saving}>Cancel</button>
            <button className="btn btn-primary" disabled={saving || !form.title.trim()}>{saving ? "Saving…" : editing === "new" ? "Add task" : "Save changes"}</button>
          </div>
        </form>
      </Dialog>
    </div></div>
  );
}
