# Grouped sidebar and a Projects page: design (short)

Date: 2026-12-03. Follows M7 part a (`2026-12-03-m7a-claude-code-design.md`). Asked by the owner after trying 7a:
not everything belongs in Settings, and projects should come from one folder instead of being added one by one.

## Intent

The sidebar groups pages the way Claude desktop groups sessions, so new features get their own place. Claude Code
projects are simply the folders in one projects root, managed from their own page, and at the laptop a session can
start in any folder the owner names.

## Goals

- **Sidebar groups (my proposal, adjustable):**
  - **Inbox:** Today, Opportunities, Emails, Reports;
  - **Agent:** Projects (new), Command history (moved out of Settings);
  - small collapsible headings with a chevron, open/closed remembered per machine (local storage);
  - **Settings** leaves the list: a gear icon button next to Search at the bottom, with a tooltip and an accessible
    name; the current page's highlight still works when Settings is open.
- **Projects page:**
  - a **projects root** set once per machine (`projects.json` becomes `{ "root": "<folder>" }`); every subfolder is a
    project (name = folder name), listed automatically, newest first;
  - **create** a project: a valid name makes the folder in the root;
  - **delete** a project: a destructive action, so a dialog where the owner types the project's name to confirm; the
    folder goes to the **Recycle Bin** (recoverable), never deleted outright.
- **Any folder at the laptop (owner's choice, 2026-12-03):** a bar command may name a folder by its full path
  ("claude: fix the build in C:\Users\me\Downloads\old-repo"); the confirm shows it as today. Sessions started from
  Telegram (7b) stay inside the projects root, as the Jarvis plan requires.
- Command history becomes its own page (the list moves as is).

## Non-goals

- Renaming or moving projects; a "start here" button on the Projects page (the bar starts sessions).
- Searching the disk for a project by name.
- Anything about remote sessions (7b).

## Approaches

- **A. Projects = subfolders of one root, read live (chosen):** nothing to keep in sync; a folder made in Explorer
  shows up too.
- B. Keep the hand-made list and add a root as a second source: two ways to the same thing.
- C. Scan the whole disk for git folders: slow, and finds clones and old repositories (rejected earlier).

## Design

- **Rust:**
  - `projects.json` → `{root}`. An old list file is read once: its first folder's parent becomes the root
    suggestion, nothing else.
  - Commands: `get_projects` returns `{root, projects: [{name, path}]}` from the root's subfolders, skipping hidden
    ones and those starting with `.`. Also `set_projects_root(path)`, `create_project(name)` (same name rule as now,
    no existing folder) and `delete_project(name)`.
  - `delete_project` sends the folder to the Recycle Bin with the shell's undo-able delete and refuses anything not a
    direct child of the root.
  - `claude_code` accepts either `project` (a name in the root) or `folder` (an absolute local disk path that exists,
    the same `is_disk_path` rule). The confirm shows the folder either way.
- **Engine:** the tool gains an optional `folder`; exactly one of `project` / `folder`; the AI copies a path only
  when the owner typed one; names are still checked against the list the bar sends.
- **Dashboard:**
  - `Shell` renders the groups and the gear;
  - new routes `/projects` and `/commands`;
  - Settings loses the Claude Code projects row and the command history.

## Left to the builder

- Group names and order, icons, empty states.
