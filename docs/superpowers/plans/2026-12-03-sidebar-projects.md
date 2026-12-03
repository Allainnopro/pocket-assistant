# Grouped sidebar and a Projects page: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Grouped sidebar (Inbox, Agent) with Settings as a gear; Claude Code projects are the subfolders of one root, created and deleted (to the Recycle Bin) from a Projects page; a bar command may name any local folder at the laptop.

**Architecture:** Rust owns the root and reads it live; the engine's `claude_code` tool takes a project name or a folder path; the dashboard gets `/projects` and `/commands` routes and a grouped `Shell`.

**Tech Stack:** Rust/Tauri 2 (`windows` crate `Win32_UI_Shell`, already enabled), Python/FastAPI, React.

**Spec:** `docs/superpowers/specs/2026-12-03-sidebar-projects-design.md`

## Global Constraints

- `projects.json` (`projects-dev.json` in debug) is `{"root": "<folder>"}`; an old list file (`[{name, path}]`) yields a root suggestion only (the first folder's parent), saved nowhere until the owner sets a root.
- Projects = direct subfolders of the root whose names match `^[A-Za-z0-9._-]{1,40}$`, not hidden, not starting with `.`; at most 30 listed (newest modified first).
- `create_project(name)`: name rule as above, must not exist; `delete_project(name)`: must be a direct child of the root; sent to the Recycle Bin (`SHFileOperationW` `FO_DELETE` with `FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI`), never removed outright.
- `claude_code` args: exactly one of `project` (a name in the list) or `folder` (an absolute local disk path that exists, `is_disk_path`, ≤ 260 chars). Engine: same "exactly one" rule; a folder is accepted only when the command text contains it (the AI may not invent paths).
- Dashboard: groups **Inbox** (Today, Opportunities, Emails, Reports) and **Agent** (Projects, Command history); collapsed state in `localStorage` key `sidebar.collapsed` (try/catch); Settings is a gear `Button` next to Search with `aria-label="Settings"` and a tooltip; the delete dialog requires typing the exact name.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. `delete_project("..")`, a name with a path separator, or a junction pointing outside the root never deletes anything outside the root.
2. A typed path with spaces or Vietnamese letters reaches the confirm and the session unchanged.
3. The AI proposing a folder the owner didn't type is refused.
4. The sidebar still marks the current page, including Settings via the gear, and keyboard shortcuts (g e, Ctrl K) keep working.
5. A projects root that no longer exists shows a clear message, not an empty list.

---

### Task 1: The engine

**Files:** `src/assistant/commands.py` (`ClaudeArgs.project` optional, `folder` optional, exactly one), `src/assistant/engine/api_commands.py` (folder must appear in the command text, case-insensitive), tests.

- [ ] **Step 1: Failing tests:** project-only and folder-only parse; both or neither → ValueError; a folder not in the text → refusal; a folder in the text → proposed with `folder`.
- [ ] **Step 2–4:** RED; implement; `pytest -q`, `npm run check:api` green.
- [ ] **Step 5: Commit** `Claude Code: a session may name a folder the owner typed`.

### Task 2: The laptop

**Files:** `app/src-tauri/src/claude.rs` (root model, list, create, delete, folder path), `app/src-tauri/src/lib.rs` (commands `get_projects` → `{root, projects, problem?}`, `set_projects_root`, `create_project`, `delete_project`; remove `set_projects`), `tools.rs` unchanged entry points, build.rs, capabilities (bar: `get_projects`; dashboard: all four), grants test.

- [ ] **Step 1: Failing tests:** listing skips dotted/hidden/badly named folders and sorts newest first; a missing root gives a problem message; create refuses a bad or existing name; delete refuses `..`, `a\b`, `C:\x`, and a name not in the root (pure `delete_target(root, name) -> Result<PathBuf>`); `describe` with `folder` shows that folder, refuses UNC / missing / relative; an old list file gives the suggestion.
- [ ] **Step 2–4:** RED; implement; `cargo test --lib`, clippy green.
- [ ] **Step 5: Commit** `Projects: one root folder; create, delete to the Recycle Bin; any folder at the laptop`.

### Task 3: The dashboard

**Files:** `app/src/components/Shell.tsx` (groups, chevrons, gear), `app/src/views/Projects.tsx` (new), `app/src/views/Commands.tsx` (new, hosts `CommandHistory`), `app/src/routes.tsx`, `app/src/views/Settings.tsx` (remove history), `app/src/components/DesktopAgent.tsx` (remove the projects row), `app/src/views/Bar.tsx` (names from the new `get_projects` shape), tests.

- [ ] **Step 1: Failing tests:** the sidebar shows both group headings and their links, collapses a group and remembers it, the gear opens Settings and is marked current there; Projects lists folders, sets a root, creates one, and deletes only after the exact name is typed; Command history renders on `/commands` and is gone from Settings; the bar sends names from `{root, projects}`.
- [ ] **Step 2–4:** RED; implement; `npm run verify` green.
- [ ] **Step 5: Commit** `Dashboard: grouped sidebar, Projects and Command history pages`.

### Task 4: Docs

**Files:** `deploy/README.md` (projects root instead of the list), `CLAUDE.md` (layout).

- [ ] **Step 1–3:** write, suites green, commit `Docs: projects root and the new sidebar`.
