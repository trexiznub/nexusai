import {
  BookOpen, CheckSquare, Database, Home, MessageSquare, Music, Search, Settings, SquarePen, StickyNote,
} from "lucide-react";
import { Orb } from "./ui";

export const NAV = [
  { id: "home", label: "Home", icon: Home },
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "notes", label: "Notes", icon: StickyNote },
  { id: "tasks", label: "Tasks", icon: CheckSquare },
  { id: "documents", label: "Documents", icon: BookOpen },
  { id: "memory", label: "Memory", icon: Database },
  { id: "media", label: "Music", icon: Music },
];

export default function Sidebar({ view, onNavigate, onNewChat, onSearch, conversations, activeConversation, onOpenConversation, profile, counts }) {
  const name = profile?.preferred_name || profile?.name || "";
  const full = profile?.name || name;
  const initials = full ? full.split(/\s+/).map(p => p[0]).slice(0, 2).join("").toUpperCase() : "N";
  return (
    <aside className="sidebar" aria-label="Navigation">
      <div className="brand">
        <Orb size={22} />
        <div>
          <div className="brand-name">Nexus</div>
          <div className="brand-sub">Private, on this Mac</div>
        </div>
      </div>

      <button className="search-trigger" onClick={onSearch}>
        <Search size={14} /> Search <kbd>⌘K</kbd>
      </button>

      <nav className="nav-group">
        {NAV.map(item => (
          <button key={item.id} className={`nav-item ${view === item.id ? "active" : ""}`}
            onClick={() => onNavigate(item.id)} aria-current={view === item.id ? "page" : undefined}>
            <item.icon />
            {item.label}
            {item.id === "tasks" && counts?.open_tasks > 0 && <span className="count">{counts.open_tasks}</span>}
          </button>
        ))}
      </nav>

      <div className="nav-heading" style={{ display: "flex", alignItems: "center" }}>
        Recent chats
        <button className="icon-btn" style={{ marginLeft: "auto", width: 22, height: 22 }} onClick={onNewChat} title="New chat (⌘N)" aria-label="New chat">
          <SquarePen size={14} />
        </button>
      </div>
      <div className="recent-list">
        {conversations.length === 0 && <div className="recent-item" style={{ color: "var(--text-3)" }}>No conversations yet</div>}
        {conversations.slice(0, 30).map(c => (
          <button key={c.id} className={`recent-item ${activeConversation === c.id && view === "chat" ? "active" : ""}`}
            onClick={() => onOpenConversation(c.id)} title={c.title}>
            {c.pinned ? "• " : ""}{c.title}
          </button>
        ))}
      </div>

      <div className="sidebar-foot">
        <span className="avatar">{initials}</span>
        <div className="who">
          <strong>{name || "Set up your profile"}</strong>
          <span>MacBook Air</span>
        </div>
        <button className={`icon-btn ${view === "settings" ? "on" : ""}`} onClick={() => onNavigate("settings")} aria-label="Settings" title="Settings (⌘,)">
          <Settings />
        </button>
      </div>
    </aside>
  );
}
