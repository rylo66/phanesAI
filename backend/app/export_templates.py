from __future__ import annotations

import json
import re
from typing import Any


VITE_PKG = {
    "private": True,
    "version": "0.1.0",
    "type": "module",
    "scripts": {
        "dev": "vite",
        "build": "vite build",
        "preview": "vite preview",
    },
    "dependencies": {
        "react": "^18.3.1",
        "react-dom": "^18.3.1",
    },
    "devDependencies": {
        "vite": "^5.4.10",
    },
}

NEXT_PKG = {
    "private": True,
    "version": "0.1.0",
    "scripts": {
        "dev": "next dev",
        "build": "next build",
        "start": "next start",
    },
    "dependencies": {
        "next": "^14.2.30",
        "react": "^18.3.1",
        "react-dom": "^18.3.1",
    },
}


def _slugify(value: str, fallback: str = "phanes-starter") -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value or fallback


def _sentence_case(value: str, fallback: str) -> str:
    cleaned = re.sub(r"\s+", " ", (value or "").strip())
    if not cleaned:
        return fallback
    cleaned = re.sub(r"^(build|create|make|generate|design|scaffold)\s+", "", cleaned, flags=re.I)
    cleaned = cleaned[:72].strip(" .,:;-")
    return cleaned[:1].upper() + cleaned[1:] if cleaned else fallback


def _extract_focus_points(prompt: str, limit: int = 4) -> list[str]:
    lowered = (prompt or "").lower()
    chunks = re.split(r",|\n|\.| with | and | featuring | includes? ", lowered)
    seen: list[str] = []
    for chunk in chunks:
        item = re.sub(r"[^a-z0-9\s-]", "", chunk).strip(" -")
        if len(item) < 4:
            continue
        if item in {"build", "create", "make", "generate", "design", "website", "web app", "game"}:
            continue
        if item not in seen:
            seen.append(item)
        if len(seen) >= limit:
            break

    if seen:
        return [item.title() for item in seen[:limit]]

    if any(word in lowered for word in ["game", "enemy", "player", "boss"]):
        return ["Player Controls", "Enemy Waves", "Score Loop", "Restart Flow"]
    if any(word in lowered for word in ["api", "backend", "service", "fastapi"]):
        return ["Health Check", "CRUD Routes", "Typed Models", "Docs Endpoint"]
    if any(word in lowered for word in ["landing", "website", "portfolio", "docs", "marketing"]):
        return ["Hero Section", "Feature Grid", "Workflow", "Call To Action"]
    return ["Capture Inputs", "Manage Items", "Track Progress", "Save Locally"]


def infer_template_family(prompt: str) -> str:
    lowered = (prompt or "").lower()

    if "next.js" in lowered or "nextjs" in lowered:
        return "nextjs_site"
    if any(word in lowered for word in ["website", "landing page", "portfolio", "docs site", "documentation site", "marketing site", "multi-page"]):
        return "nextjs_site"
    if any(word in lowered for word in ["fastapi", "backend", "rest api", "api server", "service", "endpoint"]):
        return "fastapi_api"
    if any(word in lowered for word in ["python script", "automation", "cli", "command line", "terminal tool", "batch script"]):
        return "python_script"
    if any(word in lowered for word in ["game", "canvas", "wave", "enemy", "boss", "platformer", "shooter", "survival", "arcade"]):
        return "react_game"
    return "react_app"


def build_template_manifest(prompt: str) -> dict[str, Any]:
    family = infer_template_family(prompt)
    if family == "react_game":
        return _build_react_game_manifest(prompt)
    if family == "nextjs_site":
        return _build_nextjs_site_manifest(prompt)
    if family == "fastapi_api":
        return _build_fastapi_manifest(prompt)
    if family == "python_script":
        return _build_python_script_manifest(prompt)
    return _build_react_app_manifest(prompt)


def _with_common_readme(title: str, summary: str, prompt: str, steps: list[str], extra: list[str] | None = None) -> str:
    lines = [
        f"# {title}",
        "",
        summary,
        "",
        "## Original request",
        "",
        prompt.strip() or "No prompt provided.",
        "",
        "## Run",
        "",
    ]
    lines.extend(f"- {step}" for step in steps)
    if extra:
        lines.extend(["", "## Notes", ""])
        lines.extend(f"- {item}" for item in extra)
    return "\n".join(lines).strip() + "\n"


def _build_react_app_manifest(prompt: str) -> dict[str, Any]:
    title = _sentence_case(prompt, "Phanes Workbench")
    project_name = _slugify(title, "phanes-workbench")
    focus_points = _extract_focus_points(prompt)
    seed_items = [
        {
            "id": f"seed-{index + 1}",
            "title": point,
            "priority": "high" if index == 0 else "medium",
            "owner": "",
            "done": False,
            "notes": f"Starter scope for {point.lower()}.",
        }
        for index, point in enumerate(focus_points)
    ]

    package_json = dict(VITE_PKG)
    package_json["name"] = project_name

    app_js = """import { useEffect, useMemo, useState } from 'react';
import './styles.css';

const APP_BRIEF = __APP_BRIEF__;
const ORIGINAL_PROMPT = __ORIGINAL_PROMPT__;
const STARTER_FOCUS = __STARTER_FOCUS__;
const STARTER_ITEMS = __STARTER_ITEMS__;
const STORAGE_KEY = __STORAGE_KEY__;

function createEmptyForm() {
  return {
    title: '',
    owner: '',
    priority: 'medium',
    notes: '',
  };
}

function safeReadItems() {
  if (typeof window === 'undefined') return STARTER_ITEMS;

  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return STARTER_ITEMS;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : STARTER_ITEMS;
  } catch {
    return STARTER_ITEMS;
  }
}

export default function App() {
  const [items, setItems] = useState(STARTER_ITEMS);
  const [form, setForm] = useState(createEmptyForm());
  const [query, setQuery] = useState('');
  const [editingId, setEditingId] = useState('');

  useEffect(() => {
    setItems(safeReadItems());
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  }, [items]);

  const visibleItems = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((item) => {
      return [item.title, item.owner, item.priority, item.notes]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(needle);
    });
  }, [items, query]);

  const stats = useMemo(() => {
    const total = items.length;
    const completed = items.filter((item) => item.done).length;
    const active = total - completed;
    const highPriority = items.filter((item) => item.priority === 'high').length;
    return { total, completed, active, highPriority };
  }, [items]);

  function resetForm() {
    setForm(createEmptyForm());
    setEditingId('');
  }

  function handleSubmit(event) {
    event.preventDefault();

    const title = form.title.trim();
    if (!title) return;

    const payload = {
      id: editingId || `item-${Date.now()}`,
      title,
      owner: form.owner.trim(),
      priority: form.priority,
      notes: form.notes.trim(),
      done: false,
    };

    if (editingId) {
      setItems((current) =>
        current.map((item) =>
          item.id === editingId ? { ...item, ...payload, done: item.done } : item,
        ),
      );
    } else {
      setItems((current) => [payload, ...current]);
    }

    resetForm();
  }

  function handleEdit(item) {
    setEditingId(item.id);
    setForm({
      title: item.title,
      owner: item.owner || '',
      priority: item.priority || 'medium',
      notes: item.notes || '',
    });
  }

  function toggleDone(id) {
    setItems((current) =>
      current.map((item) =>
        item.id === id ? { ...item, done: !item.done } : item,
      ),
    );
  }

  function removeItem(id) {
    setItems((current) => current.filter((item) => item.id !== id));
    if (editingId === id) {
      resetForm();
    }
  }

  return (
    <div className="app-shell">
      <section className="hero card">
        <span className="eyebrow">Phanes starter</span>
        <h1>{APP_BRIEF}</h1>
        <p>
          This fallback export gives you a working local app shell with forms,
          summary metrics, searchable records, edit/delete flows, and local persistence.
        </p>
        <div className="hero-tags">
          {STARTER_FOCUS.map((item) => (
            <span key={item}>{item}</span>
          ))}
        </div>
      </section>

      <section className="grid-layout">
        <div className="card">
          <div className="section-header">
            <div>
              <span className="eyebrow">Build form</span>
              <h2>{editingId ? 'Update entry' : 'Add entry'}</h2>
            </div>
            <button type="button" className="ghost-button" onClick={resetForm}>
              Clear
            </button>
          </div>

          <form className="stack" onSubmit={handleSubmit}>
            <label>
              <span>Title</span>
              <input
                value={form.title}
                onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))}
                placeholder="Add the next milestone"
              />
            </label>

            <div className="two-up">
              <label>
                <span>Owner</span>
                <input
                  value={form.owner}
                  onChange={(event) => setForm((current) => ({ ...current, owner: event.target.value }))}
                  placeholder="Who owns this?"
                />
              </label>

              <label>
                <span>Priority</span>
                <select
                  value={form.priority}
                  onChange={(event) => setForm((current) => ({ ...current, priority: event.target.value }))}
                >
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </label>
            </div>

            <label>
              <span>Notes</span>
              <textarea
                value={form.notes}
                onChange={(event) => setForm((current) => ({ ...current, notes: event.target.value }))}
                rows={5}
                placeholder="Capture the experience, rules, or implementation notes"
              />
            </label>

            <button type="submit" className="primary-button">
              {editingId ? 'Save changes' : 'Add entry'}
            </button>
          </form>
        </div>

        <div className="column-stack">
          <div className="stats-grid">
            <article className="card stat-card">
              <span>Total</span>
              <strong>{stats.total}</strong>
            </article>
            <article className="card stat-card">
              <span>Active</span>
              <strong>{stats.active}</strong>
            </article>
            <article className="card stat-card">
              <span>Completed</span>
              <strong>{stats.completed}</strong>
            </article>
            <article className="card stat-card">
              <span>High priority</span>
              <strong>{stats.highPriority}</strong>
            </article>
          </div>

          <div className="card">
            <div className="section-header">
              <div>
                <span className="eyebrow">Search</span>
                <h2>Current workspace</h2>
              </div>
              <input
                className="search-input"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Filter entries"
              />
            </div>

            <div className="list-shell">
              {visibleItems.length === 0 ? (
                <div className="empty-state">
                  <p>No matching entries yet.</p>
                  <p>Use the form to create your first item.</p>
                </div>
              ) : (
                visibleItems.map((item) => (
                  <article key={item.id} className={`list-item ${item.done ? 'done' : ''}`}>
                    <div className="list-copy">
                      <div className="list-title-row">
                        <h3>{item.title}</h3>
                        <span className={`priority-pill priority-${item.priority}`}>{item.priority}</span>
                      </div>
                      <p>{item.notes || 'No notes yet.'}</p>
                      <small>{item.owner ? `Owner: ${item.owner}` : 'Unassigned'}</small>
                    </div>

                    <div className="list-actions">
                      <button type="button" className="ghost-button" onClick={() => toggleDone(item.id)}>
                        {item.done ? 'Mark active' : 'Complete'}
                      </button>
                      <button type="button" className="ghost-button" onClick={() => handleEdit(item)}>
                        Edit
                      </button>
                      <button type="button" className="ghost-button danger-button" onClick={() => removeItem(item.id)}>
                        Delete
                      </button>
                    </div>
                  </article>
                ))
              )}
            </div>
          </div>

          <div className="card prompt-card">
            <span className="eyebrow">Original request</span>
            <pre>{ORIGINAL_PROMPT}</pre>
          </div>
        </div>
      </section>
    </div>
  );
}
"""

    app_js = (
        app_js.replace("__APP_BRIEF__", json.dumps(title))
        .replace("__ORIGINAL_PROMPT__", json.dumps(prompt.strip() or "No prompt provided."))
        .replace("__STARTER_FOCUS__", json.dumps(focus_points, ensure_ascii=False))
        .replace("__STARTER_ITEMS__", json.dumps(seed_items, ensure_ascii=False, indent=2))
        .replace("__STORAGE_KEY__", json.dumps(f"{project_name}:items"))
    )

    styles_css = """:root {
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  color: #f8fafc;
  background: #050816;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  min-width: 320px;
  min-height: 100vh;
  background:
    radial-gradient(circle at top left, rgba(249, 115, 22, 0.16), transparent 30%),
    radial-gradient(circle at top right, rgba(56, 189, 248, 0.12), transparent 28%),
    linear-gradient(180deg, #050816 0%, #0f172a 100%);
}

button,
input,
select,
textarea {
  font: inherit;
}

button {
  cursor: pointer;
}

#root {
  min-height: 100vh;
}

.app-shell {
  max-width: 1200px;
  margin: 0 auto;
  padding: 32px 20px 56px;
}

.grid-layout {
  display: grid;
  grid-template-columns: minmax(320px, 420px) minmax(0, 1fr);
  gap: 20px;
  margin-top: 20px;
}

.column-stack {
  display: grid;
  gap: 20px;
}

.card {
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: rgba(15, 23, 42, 0.72);
  backdrop-filter: blur(14px);
  border-radius: 24px;
  padding: 20px;
  box-shadow: 0 24px 80px rgba(15, 23, 42, 0.32);
}

.hero h1,
.section-header h2,
.list-title-row h3 {
  margin: 0;
}

.hero p,
.list-copy p,
.empty-state p,
.prompt-card pre {
  color: rgba(226, 232, 240, 0.78);
}

.eyebrow {
  display: inline-flex;
  text-transform: uppercase;
  letter-spacing: 0.18em;
  font-size: 0.72rem;
  color: #fb923c;
}

.hero-tags,
.stats-grid,
.two-up,
.list-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.hero-tags span,
.priority-pill {
  border-radius: 999px;
  padding: 6px 10px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.05);
  font-size: 0.86rem;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.stat-card strong {
  display: block;
  margin-top: 10px;
  font-size: 2rem;
}

.stack {
  display: grid;
  gap: 14px;
}

label {
  display: grid;
  gap: 8px;
}

label span,
.stat-card span,
small {
  color: rgba(191, 219, 254, 0.8);
}

input,
select,
textarea {
  width: 100%;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(2, 6, 23, 0.58);
  padding: 12px 14px;
  color: inherit;
}

textarea {
  resize: vertical;
}

.primary-button,
.ghost-button {
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  padding: 12px 16px;
  transition: transform 120ms ease, opacity 120ms ease, border-color 120ms ease;
}

.primary-button {
  background: linear-gradient(135deg, #f97316, #fb923c);
  color: white;
  border: none;
}

.ghost-button {
  background: rgba(255, 255, 255, 0.05);
  color: inherit;
}

.danger-button {
  border-color: rgba(248, 113, 113, 0.45);
}

.primary-button:hover,
.ghost-button:hover {
  opacity: 0.95;
  transform: translateY(-1px);
}

.section-header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: center;
  margin-bottom: 18px;
}

.search-input {
  max-width: 220px;
}

.list-shell {
  display: grid;
  gap: 12px;
}

.list-item {
  display: grid;
  gap: 14px;
  grid-template-columns: minmax(0, 1fr) auto;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 20px;
  padding: 16px;
  background: rgba(2, 6, 23, 0.34);
}

.list-item.done {
  opacity: 0.72;
}

.list-title-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}

.priority-high {
  color: #fdba74;
}

.priority-medium {
  color: #93c5fd;
}

.priority-low {
  color: #86efac;
}

.prompt-card pre {
  margin: 12px 0 0;
  white-space: pre-wrap;
  font-family: inherit;
}

@media (max-width: 980px) {
  .grid-layout {
    grid-template-columns: 1fr;
  }

  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .list-item {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .app-shell {
    padding-inline: 14px;
  }

  .two-up,
  .section-header {
    grid-template-columns: 1fr;
    display: grid;
  }

  .stats-grid {
    grid-template-columns: 1fr 1fr;
  }
}
"""

    return {
        "project_name": project_name,
        "project_type": "react",
        "summary": f"Starter React + Vite workspace for {title.lower()}.",
        "run_instructions": ["npm install", "npm run dev"],
        "files": [
            {"path": "README.md", "content": _with_common_readme(title, f"Starter React + Vite workspace for {title.lower()}.", prompt, ["npm install", "npm run dev"], extra=["Records are saved to localStorage.", "Use this starter as a base when the model export needs a reliable fallback zip."] )},
            {"path": "package.json", "content": json.dumps(package_json, ensure_ascii=False, indent=2) + "\n"},
            {"path": "index.html", "content": "<!doctype html>\n<html lang=\"en\">\n  <head>\n    <meta charset=\"UTF-8\" />\n    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n    <title>Phanes Workbench</title>\n  </head>\n  <body>\n    <div id=\"root\"></div>\n    <script type=\"module\" src=\"/src/main.jsx\"></script>\n  </body>\n</html>\n"},
            {"path": "src/main.jsx", "content": "import React from 'react';\nimport ReactDOM from 'react-dom/client';\nimport App from './App';\n\nReactDOM.createRoot(document.getElementById('root')).render(\n  <React.StrictMode>\n    <App />\n  </React.StrictMode>,\n);\n"},
            {"path": "src/App.jsx", "content": app_js},
            {"path": "src/styles.css", "content": styles_css},
        ],
    }


def _build_react_game_manifest(prompt: str) -> dict[str, Any]:
    title = _sentence_case(prompt, "Phanes Arcade Survival")
    project_name = _slugify(title, "phanes-arcade-survival")
    focus_points = _extract_focus_points(prompt)
    package_json = dict(VITE_PKG)
    package_json["name"] = project_name

    app_js = """import { useEffect, useMemo, useRef, useState } from 'react';
import './styles.css';

const GAME_TITLE = __GAME_TITLE__;
const ORIGINAL_PROMPT = __ORIGINAL_PROMPT__;
const GAME_TAGS = __GAME_TAGS__;
const STORAGE_KEY = __STORAGE_KEY__;
const WIDTH = 900;
const HEIGHT = 560;

function createInitialState() {
  return {
    player: { x: WIDTH / 2 - 18, y: HEIGHT - 78, size: 36, speed: 5 },
    enemies: [],
    score: 0,
    health: 3,
    elapsed: 0,
    wave: 1,
    gameOver: false,
  };
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

export default function App() {
  const canvasRef = useRef(null);
  const animationRef = useRef(0);
  const stateRef = useRef(createInitialState());
  const keysRef = useRef({});
  const lastFrameRef = useRef(0);
  const enemySpawnRef = useRef(0);
  const [snapshot, setSnapshot] = useState(() => {
    if (typeof window === 'undefined') return createInitialState();
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : createInitialState();
    } catch {
      return createInitialState();
    }
  });

  const statusCopy = useMemo(() => {
    if (snapshot.gameOver) return 'Game over — press restart to try again.';
    return 'Use WASD or arrow keys to dodge the incoming swarm.';
  }, [snapshot.gameOver]);

  useEffect(() => {
    stateRef.current = snapshot;
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
    }
  }, [snapshot]);

  useEffect(() => {
    const handleKeyDown = (event) => {
      keysRef.current[event.key.toLowerCase()] = true;
      if (event.key === ' ') {
        event.preventDefault();
      }
    };

    const handleKeyUp = (event) => {
      keysRef.current[event.key.toLowerCase()] = false;
    };

    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
    };
  }, []);

  useEffect(() => {
    const ctx = canvasRef.current?.getContext('2d');
    if (!ctx) return undefined;

    const draw = (state) => {
      ctx.clearRect(0, 0, WIDTH, HEIGHT);

      const gradient = ctx.createLinearGradient(0, 0, 0, HEIGHT);
      gradient.addColorStop(0, '#020617');
      gradient.addColorStop(1, '#172554');
      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, WIDTH, HEIGHT);

      ctx.fillStyle = 'rgba(251, 146, 60, 0.14)';
      for (let i = 0; i < HEIGHT; i += 48) {
        ctx.fillRect(0, i, WIDTH, 1);
      }

      ctx.fillStyle = '#22d3ee';
      ctx.fillRect(state.player.x, state.player.y, state.player.size, state.player.size);

      state.enemies.forEach((enemy) => {
        ctx.fillStyle = enemy.tint;
        ctx.beginPath();
        ctx.arc(enemy.x, enemy.y, enemy.size, 0, Math.PI * 2);
        ctx.fill();
      });

      ctx.fillStyle = '#e2e8f0';
      ctx.font = '16px Inter, sans-serif';
      ctx.fillText(`Score: ${Math.floor(state.score)}`, 18, 28);
      ctx.fillText(`Wave: ${state.wave}`, 18, 50);
      ctx.fillText(`Health: ${state.health}`, 18, 72);
      ctx.fillText(`Time: ${state.elapsed.toFixed(1)}s`, 18, 94);

      if (state.gameOver) {
        ctx.fillStyle = 'rgba(2, 6, 23, 0.7)';
        ctx.fillRect(0, 0, WIDTH, HEIGHT);
        ctx.fillStyle = '#f8fafc';
        ctx.font = 'bold 36px Inter, sans-serif';
        ctx.fillText('Game Over', WIDTH / 2 - 102, HEIGHT / 2 - 12);
        ctx.font = '18px Inter, sans-serif';
        ctx.fillText('Press restart to run another wave.', WIDTH / 2 - 145, HEIGHT / 2 + 26);
      }
    };

    const tick = (timestamp) => {
      if (!lastFrameRef.current) {
        lastFrameRef.current = timestamp;
      }

      const delta = Math.min((timestamp - lastFrameRef.current) / 1000, 0.03);
      lastFrameRef.current = timestamp;
      enemySpawnRef.current += delta;

      const state = stateRef.current;
      const keys = keysRef.current;

      if (!state.gameOver) {
        const horizontal = (keys['arrowright'] || keys['d'] ? 1 : 0) - (keys['arrowleft'] || keys['a'] ? 1 : 0);
        const vertical = (keys['arrowdown'] || keys['s'] ? 1 : 0) - (keys['arrowup'] || keys['w'] ? 1 : 0);
        state.player.x = clamp(state.player.x + horizontal * state.player.speed * 60 * delta, 0, WIDTH - state.player.size);
        state.player.y = clamp(state.player.y + vertical * state.player.speed * 60 * delta, 0, HEIGHT - state.player.size);

        if (enemySpawnRef.current >= Math.max(0.22, 0.72 - state.wave * 0.06)) {
          enemySpawnRef.current = 0;
          state.enemies.push({
            x: 30 + Math.random() * (WIDTH - 60),
            y: -18,
            size: 12 + Math.random() * 18,
            speed: 120 + Math.random() * 90 + state.wave * 12,
            drift: (Math.random() - 0.5) * 0.9,
            tint: Math.random() > 0.5 ? '#fb7185' : '#f97316',
          });
        }

        state.enemies = state.enemies
          .map((enemy) => ({
            ...enemy,
            y: enemy.y + enemy.speed * delta,
            x: clamp(enemy.x + enemy.drift * enemy.speed * delta * 0.2, enemy.size, WIDTH - enemy.size),
          }))
          .filter((enemy) => enemy.y - enemy.size < HEIGHT + 32);

        state.enemies.forEach((enemy) => {
          const playerCenterX = state.player.x + state.player.size / 2;
          const playerCenterY = state.player.y + state.player.size / 2;
          const dx = enemy.x - playerCenterX;
          const dy = enemy.y - playerCenterY;
          const minDistance = enemy.size + state.player.size * 0.5;
          const hit = Math.sqrt(dx * dx + dy * dy) < minDistance;
          if (hit && !enemy.hit) {
            enemy.hit = true;
            state.health -= 1;
          }
        });

        state.enemies = state.enemies.filter((enemy) => !enemy.hit);
        state.elapsed += delta;
        state.score += delta * 100 + state.wave * 0.4;
        state.wave = 1 + Math.floor(state.elapsed / 10);
        if (state.health <= 0) {
          state.gameOver = true;
        }
      }

      draw(state);
      setSnapshot({
        player: { ...state.player },
        enemies: state.enemies.map((enemy) => ({ ...enemy })),
        score: state.score,
        health: state.health,
        elapsed: state.elapsed,
        wave: state.wave,
        gameOver: state.gameOver,
      });
      animationRef.current = window.requestAnimationFrame(tick);
    };

    animationRef.current = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(animationRef.current);
    };
  }, []);

  function restartGame() {
    const next = createInitialState();
    stateRef.current = next;
    lastFrameRef.current = 0;
    enemySpawnRef.current = 0;
    setSnapshot(next);
  }

  return (
    <div className="game-shell">
      <section className="hero card">
        <span className="eyebrow">Browser game fallback</span>
        <h1>{GAME_TITLE}</h1>
        <p>{statusCopy}</p>
        <div className="tag-row">
          {GAME_TAGS.map((tag) => (
            <span key={tag}>{tag}</span>
          ))}
        </div>
      </section>

      <section className="layout-grid">
        <div className="card arena-card">
          <canvas ref={canvasRef} width={WIDTH} height={HEIGHT} />
        </div>

        <div className="side-column">
          <div className="card score-card">
            <span className="eyebrow">Run stats</span>
            <h2>{Math.floor(snapshot.score)} points</h2>
            <div className="mini-grid">
              <article>
                <span>Wave</span>
                <strong>{snapshot.wave}</strong>
              </article>
              <article>
                <span>Health</span>
                <strong>{snapshot.health}</strong>
              </article>
              <article>
                <span>Time</span>
                <strong>{snapshot.elapsed.toFixed(1)}s</strong>
              </article>
            </div>
            <button className="primary-button" type="button" onClick={restartGame}>
              Restart run
            </button>
          </div>

          <div className="card">
            <span className="eyebrow">Controls</span>
            <ul>
              <li>Move with WASD or arrow keys.</li>
              <li>Stay alive as the enemy swarm speeds up.</li>
              <li>Score climbs while you survive longer.</li>
            </ul>
          </div>

          <div className="card prompt-card">
            <span className="eyebrow">Original request</span>
            <pre>{ORIGINAL_PROMPT}</pre>
          </div>
        </div>
      </section>
    </div>
  );
}
"""
    app_js = (
        app_js.replace("__GAME_TITLE__", json.dumps(title))
        .replace("__ORIGINAL_PROMPT__", json.dumps(prompt.strip() or "No prompt provided."))
        .replace("__GAME_TAGS__", json.dumps(focus_points, ensure_ascii=False))
        .replace("__STORAGE_KEY__", json.dumps(f"{project_name}:snapshot"))
    )

    styles_css = """:root {
  font-family: Inter, ui-sans-serif, system-ui, sans-serif;
  color: #f8fafc;
  background: #030712;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  min-height: 100vh;
  background:
    radial-gradient(circle at top left, rgba(34, 211, 238, 0.18), transparent 22%),
    radial-gradient(circle at bottom right, rgba(249, 115, 22, 0.14), transparent 24%),
    linear-gradient(180deg, #020617 0%, #111827 100%);
}

button {
  font: inherit;
  cursor: pointer;
}

#root {
  min-height: 100vh;
}

.game-shell {
  max-width: 1320px;
  margin: 0 auto;
  padding: 28px 20px 48px;
}

.layout-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 20px;
  margin-top: 20px;
}

.side-column {
  display: grid;
  gap: 20px;
}

.card {
  border-radius: 24px;
  padding: 20px;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.12);
  box-shadow: 0 24px 80px rgba(2, 6, 23, 0.36);
}

.hero h1,
.score-card h2 {
  margin: 10px 0 0;
}

.hero p,
li,
pre {
  color: rgba(226, 232, 240, 0.8);
}

.eyebrow {
  text-transform: uppercase;
  letter-spacing: 0.18em;
  color: #22d3ee;
  font-size: 0.72rem;
}

.tag-row,
.mini-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
}

.tag-row span,
.mini-grid article {
  border-radius: 18px;
  padding: 10px 12px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.mini-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.mini-grid span {
  display: block;
  color: rgba(191, 219, 254, 0.8);
  font-size: 0.82rem;
}

.mini-grid strong {
  display: block;
  margin-top: 10px;
  font-size: 1.6rem;
}

.arena-card {
  padding: 14px;
}

canvas {
  display: block;
  width: 100%;
  height: auto;
  border-radius: 18px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: #020617;
}

.primary-button {
  margin-top: 18px;
  width: 100%;
  border: none;
  border-radius: 18px;
  padding: 13px 16px;
  color: white;
  background: linear-gradient(135deg, #0ea5e9, #f97316);
}

ul {
  padding-left: 18px;
  margin-bottom: 0;
}

pre {
  margin: 12px 0 0;
  white-space: pre-wrap;
  font-family: inherit;
}

@media (max-width: 1040px) {
  .layout-grid {
    grid-template-columns: 1fr;
  }
}
"""

    return {
        "project_name": project_name,
        "project_type": "react",
        "summary": f"Starter browser game for {title.lower()} with a real canvas game loop.",
        "run_instructions": ["npm install", "npm run dev"],
        "files": [
            {"path": "README.md", "content": _with_common_readme(title, f"Starter browser game for {title.lower()} with a real canvas game loop.", prompt, ["npm install", "npm run dev"], extra=["The project is intentionally self-contained and client-side.", "Use this starter to keep zip export working for game-like prompts."] )},
            {"path": "package.json", "content": json.dumps(package_json, ensure_ascii=False, indent=2) + "\n"},
            {"path": "index.html", "content": "<!doctype html>\n<html lang=\"en\">\n  <head>\n    <meta charset=\"UTF-8\" />\n    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n    <title>Phanes Game Starter</title>\n  </head>\n  <body>\n    <div id=\"root\"></div>\n    <script type=\"module\" src=\"/src/main.jsx\"></script>\n  </body>\n</html>\n"},
            {"path": "src/main.jsx", "content": "import React from 'react';\nimport ReactDOM from 'react-dom/client';\nimport App from './App';\n\nReactDOM.createRoot(document.getElementById('root')).render(\n  <React.StrictMode>\n    <App />\n  </React.StrictMode>,\n);\n"},
            {"path": "src/App.jsx", "content": app_js},
            {"path": "src/styles.css", "content": styles_css},
        ],
    }


def _build_nextjs_site_manifest(prompt: str) -> dict[str, Any]:
    title = _sentence_case(prompt, "Phanes Showcase Site")
    project_name = _slugify(title, "phanes-showcase-site")
    sections = _extract_focus_points(prompt)
    package_json = dict(NEXT_PKG)
    package_json["name"] = project_name

    page_js = """const SECTIONS = __SECTIONS__;
const ORIGINAL_PROMPT = __ORIGINAL_PROMPT__;

export default function HomePage() {
  return (
    <main className="page-shell">
      <section className="hero-panel">
        <span className="eyebrow">Next.js fallback starter</span>
        <h1>__TITLE__</h1>
        <p>
          This export ships a polished multi-section site shell so the application
          can still produce a clean zip for website-style requests.
        </p>
        <div className="chip-row">
          {SECTIONS.map((section) => (
            <span key={section}>{section}</span>
          ))}
        </div>
      </section>

      <section className="grid-section">
        {SECTIONS.map((section, index) => (
          <article key={section} className="feature-card">
            <span className="feature-index">0{index + 1}</span>
            <h2>{section}</h2>
            <p>
              Expand this section with real copy, richer visuals, and final content for your build.
            </p>
          </article>
        ))}
      </section>

      <section className="story-grid">
        <article className="story-card">
          <span className="eyebrow">Why this exists</span>
          <h2>Keep site exports moving</h2>
          <p>
            When the model-generated export needs a more reliable path, this fallback starter
            still gives you a routed Next.js app with a real homepage and coherent structure.
          </p>
        </article>

        <article className="story-card prompt-card">
          <span className="eyebrow">Original request</span>
          <pre>{ORIGINAL_PROMPT}</pre>
        </article>
      </section>
    </main>
  );
}
"""
    page_js = page_js.replace("__TITLE__", title).replace("__SECTIONS__", json.dumps(sections, ensure_ascii=False)).replace("__ORIGINAL_PROMPT__", json.dumps(prompt.strip() or "No prompt provided."))

    globals_css = """* {
  box-sizing: border-box;
}

html {
  scroll-behavior: smooth;
}

body {
  margin: 0;
  min-height: 100vh;
  font-family: Inter, ui-sans-serif, system-ui, sans-serif;
  background:
    radial-gradient(circle at top left, rgba(168, 85, 247, 0.18), transparent 24%),
    radial-gradient(circle at bottom right, rgba(14, 165, 233, 0.16), transparent 26%),
    linear-gradient(180deg, #020617 0%, #111827 100%);
  color: #f8fafc;
}

a {
  color: inherit;
}

.page-shell {
  max-width: 1200px;
  margin: 0 auto;
  padding: 32px 20px 56px;
}

.hero-panel,
.feature-card,
.story-card {
  border-radius: 28px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(15, 23, 42, 0.68);
  backdrop-filter: blur(12px);
  box-shadow: 0 24px 80px rgba(2, 6, 23, 0.32);
}

.hero-panel {
  padding: 32px;
}

.hero-panel h1,
.story-card h2,
.feature-card h2 {
  margin: 12px 0 0;
}

.hero-panel p,
.feature-card p,
.story-card p,
pre {
  color: rgba(226, 232, 240, 0.82);
}

.eyebrow,
.feature-index {
  text-transform: uppercase;
  letter-spacing: 0.18em;
  font-size: 0.76rem;
  color: #c084fc;
}

.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 18px;
}

.chip-row span {
  padding: 8px 12px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.06);
}

.grid-section,
.story-grid {
  display: grid;
  gap: 20px;
  margin-top: 22px;
}

.grid-section {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.story-grid {
  grid-template-columns: 1.1fr 0.9fr;
}

.feature-card,
.story-card {
  padding: 24px;
}

pre {
  margin: 12px 0 0;
  white-space: pre-wrap;
  font-family: inherit;
}

@media (max-width: 900px) {
  .grid-section,
  .story-grid {
    grid-template-columns: 1fr;
  }
}
"""

    layout_js = """import './globals.css';

export const metadata = {
  title: 'Phanes Next.js Starter',
  description: 'Reliable website starter generated by Phanes.',
};

export default function RootLayout({ children }) {
  return (
    <html lang='en'>
      <body>{children}</body>
    </html>
  );
}
"""

    return {
        "project_name": project_name,
        "project_type": "nextjs",
        "summary": f"Starter Next.js website shell for {title.lower()}.",
        "run_instructions": ["npm install", "npm run dev"],
        "files": [
            {"path": "README.md", "content": _with_common_readme(title, f"Starter Next.js website shell for {title.lower()}.", prompt, ["npm install", "npm run dev"], extra=["This fallback preserves a valid Next.js App Router structure.", "Add your final content, imagery, and interactions on top of this shell."] )},
            {"path": "package.json", "content": json.dumps(package_json, ensure_ascii=False, indent=2) + "\n"},
            {"path": "app/layout.jsx", "content": layout_js},
            {"path": "app/page.jsx", "content": page_js},
            {"path": "app/globals.css", "content": globals_css},
        ],
    }


def _build_fastapi_manifest(prompt: str) -> dict[str, Any]:
    title = _sentence_case(prompt, "Phanes FastAPI Service")
    project_name = _slugify(title, "phanes-fastapi-service")
    focus_points = _extract_focus_points(prompt)
    summary = f"Starter FastAPI service for {title.lower()} with health and CRUD-style sample routes."

    main_py = """from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title=__TITLE__, version='0.1.0')


class ItemIn(BaseModel):
    title: str
    detail: str = ''
    status: str = 'planned'


class Item(ItemIn):
    id: int


SEED_TAGS = __SEED_TAGS__
items: List[Item] = [
    Item(id=index + 1, title=tag, detail=f'Starter scope for {tag.lower()}.', status='planned')
    for index, tag in enumerate(SEED_TAGS)
]


@app.get('/')
def read_root():
    return {
        'service': __TITLE__,
        'message': 'FastAPI starter is running.',
        'original_request': __ORIGINAL_PROMPT__,
        'starter_tags': SEED_TAGS,
    }


@app.get('/health')
def read_health():
    return {'ok': True}


@app.get('/items', response_model=List[Item])
def list_items():
    return items


@app.post('/items', response_model=Item)
def create_item(payload: ItemIn):
    next_id = max((item.id for item in items), default=0) + 1
    item = Item(id=next_id, **payload.model_dump())
    items.append(item)
    return item


@app.put('/items/{item_id}', response_model=Item)
def update_item(item_id: int, payload: ItemIn):
    for index, item in enumerate(items):
        if item.id == item_id:
            updated = Item(id=item_id, **payload.model_dump())
            items[index] = updated
            return updated
    raise HTTPException(status_code=404, detail='Item not found')


@app.delete('/items/{item_id}')
def delete_item(item_id: int):
    for index, item in enumerate(items):
        if item.id == item_id:
            items.pop(index)
            return {'deleted': item_id}
    raise HTTPException(status_code=404, detail='Item not found')
"""
    main_py = (
        main_py.replace("__TITLE__", json.dumps(title))
        .replace("__SEED_TAGS__", json.dumps(focus_points, ensure_ascii=False))
        .replace("__ORIGINAL_PROMPT__", json.dumps(prompt.strip() or "No prompt provided."))
    )

    return {
        "project_name": project_name,
        "project_type": "fastapi",
        "summary": summary,
        "run_instructions": ["python -m venv .venv", ".venv\\Scripts\\pip install -r requirements.txt", ".venv\\Scripts\\uvicorn app.main:app --reload"],
        "files": [
            {"path": "README.md", "content": _with_common_readme(title, summary, prompt, ["python -m venv .venv", ".venv\\Scripts\\pip install -r requirements.txt", ".venv\\Scripts\\uvicorn app.main:app --reload"], extra=["Open /docs for the Swagger UI.", "This fallback keeps API-style exports shippable even when model output needs a more stable base."] )},
            {"path": "requirements.txt", "content": "fastapi\nuvicorn[standard]\npydantic\n"},
            {"path": "app/main.py", "content": main_py},
            {"path": "app/__init__.py", "content": ""},
        ],
    }


def _build_python_script_manifest(prompt: str) -> dict[str, Any]:
    title = _sentence_case(prompt, "Phanes Python Automation")
    project_name = _slugify(title, "phanes-python-automation")
    focus_points = _extract_focus_points(prompt)
    summary = f"Starter Python automation scaffold for {title.lower()}."

    main_py = """from __future__ import annotations

import argparse
from textwrap import dedent

STARTER_STEPS = __STARTER_STEPS__
ORIGINAL_PROMPT = __ORIGINAL_PROMPT__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__TITLE__)
    parser.add_argument('--show-prompt', action='store_true', help='Print the original request that created this starter.')
    parser.add_argument('--step', choices=[str(index + 1) for index in range(len(STARTER_STEPS))], help='Print a single starter step.')
    return parser


def main() -> None:
    args = build_parser().parse_args()

    if args.show_prompt:
        print(ORIGINAL_PROMPT)
        return

    if args.step:
        index = int(args.step) - 1
        print(f'{index + 1}. {STARTER_STEPS[index]}')
        return

    print(__TITLE__)
    print('=' * len(__TITLE__))
    print(dedent('''
    Starter steps:
    ''' ).strip())
    for index, step in enumerate(STARTER_STEPS, start=1):
        print(f'{index}. {step}')


if __name__ == '__main__':
    main()
"""
    main_py = (
        main_py.replace("__TITLE__", repr(title))
        .replace("__STARTER_STEPS__", repr(focus_points))
        .replace("__ORIGINAL_PROMPT__", repr(prompt.strip() or "No prompt provided."))
    )

    return {
        "project_name": project_name,
        "project_type": "python",
        "summary": summary,
        "run_instructions": ["python -m venv .venv", ".venv\\Scripts\\python main.py"],
        "files": [
            {"path": "README.md", "content": _with_common_readme(title, summary, prompt, ["python -m venv .venv", ".venv\\Scripts\\python main.py"], extra=["Use this as a reliable automation/script fallback."] )},
            {"path": "requirements.txt", "content": ""},
            {"path": "main.py", "content": main_py},
        ],
    }
