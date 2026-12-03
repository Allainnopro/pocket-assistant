//! Claude Code from the bar (M7 part a): the owner's projects (the folders in one projects root), starting `claude` in a visible console in a
//! project folder, and the `Stop` hook that reports each reply to the engine. The session runs on the owner's
//! own subscription login: the API-key variables are removed, so it can never bill the API instead.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

pub const MAX_PROJECTS: usize = 30;
pub const MAX_PROMPT: usize = 4000;
pub const MAX_REPORT: usize = 8000;
const AUTH_VARS: [&str; 3] = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"];
const REPORT_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(8);

/// Sessions this app started that are still running: the laptop stays awake while any is.
pub static RUNNING: AtomicUsize = AtomicUsize::new(0);

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Project {
    pub name: String,
    pub path: String,
}

fn valid_name(name: &str) -> bool {
    (1..=40).contains(&name.len())
        && !name.starts_with('.')
        && !name.ends_with('.') // Windows drops a trailing dot: "thesis." would name "thesis"
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

/// What the Projects page and the bar see: the root, its projects, or why there are none.
#[derive(Serialize)]
pub struct ProjectsView {
    pub root: Option<String>,
    pub suggestion: Option<String>,
    pub projects: Vec<Project>,
    pub problem: Option<String>,
}

/// (the saved root, a suggestion from an old project list file).
pub fn load_root(file: &Path) -> (Option<String>, Option<String>) {
    let Some(saved) = std::fs::read_to_string(file).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()) else {
        return (None, None);
    };
    if let Some(root) = saved.get("root").and_then(Value::as_str) {
        return (Some(root.to_string()), None);
    }
    let first = saved.get(0).and_then(|p| p.get("path")).and_then(Value::as_str);
    let parent = first.and_then(|p| Path::new(p).parent()).map(|p| p.to_string_lossy().to_string());
    (None, parent)
}

pub fn save_root(file: &Path, root: &str) -> Result<(), String> {
    let root = root.trim();
    let path = Path::new(root);
    if !crate::tools::is_disk_path(path) || !path.is_dir() {
        return Err(format!("`{root}` is not a folder on this computer"));
    }
    if let Some(dir) = file.parent() {
        std::fs::create_dir_all(dir).map_err(|e| format!("Can't create {}: {e}", dir.display()))?;
    }
    std::fs::write(file, serde_json::json!({"root": root}).to_string())
        .map_err(|e| format!("Can't write {}: {e}", file.display()))
}

fn is_hidden(meta: &std::fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    const FILE_ATTRIBUTE_HIDDEN: u32 = 0x2;
    meta.file_attributes() & FILE_ATTRIBUTE_HIDDEN != 0
}

/// The root's plain subfolders (valid names, not hidden), newest first, at most MAX_PROJECTS.
pub fn list(root: &Path) -> Result<Vec<Project>, String> {
    let entries = std::fs::read_dir(root).map_err(|_| format!("The projects folder `{}` doesn't exist", root.display()))?;
    let mut found: Vec<(std::time::SystemTime, Project)> = entries
        .filter_map(Result::ok)
        .filter_map(|e| {
            let meta = e.metadata().ok()?;
            let name = e.file_name().to_str()?.to_string();
            (meta.is_dir() && !is_hidden(&meta) && valid_name(&name)).then(|| {
                let path = e.path().to_string_lossy().to_string();
                (meta.modified().unwrap_or(std::time::UNIX_EPOCH), Project { name, path })
            })
        })
        .collect();
    found.sort_by_key(|f| std::cmp::Reverse(f.0));
    Ok(found.into_iter().take(MAX_PROJECTS).map(|(_, p)| p).collect())
}

pub fn view(file: &Path) -> ProjectsView {
    let (root, suggestion) = load_root(file);
    let Some(root) = root else {
        return ProjectsView { root: None, suggestion, projects: Vec::new(), problem: None };
    };
    match list(Path::new(&root)) {
        Ok(projects) => ProjectsView { root: Some(root), suggestion: None, projects, problem: None },
        Err(problem) => ProjectsView { root: Some(root), suggestion: None, projects: Vec::new(), problem: Some(problem) },
    }
}

/// Makes a new project folder in the root.
pub fn create(root: &Path, name: &str) -> Result<Project, String> {
    if !valid_name(name) {
        return Err(format!("`{name}`: a name is up to 40 letters, digits, dots, dashes or underscores, not starting with a dot"));
    }
    let path = root.join(name);
    if path.exists() {
        return Err(format!("`{name}` already exists"));
    }
    std::fs::create_dir(&path).map_err(|e| format!("Couldn't create `{name}`: {e}"))?;
    Ok(Project { name: name.to_string(), path: path.to_string_lossy().to_string() })
}

/// The folder a delete may touch: a direct child of the root by its real location (so `..`, separators and a
/// junction pointing elsewhere are all refused).
pub fn delete_target(root: &Path, name: &str) -> Result<PathBuf, String> {
    if !valid_name(name) {
        return Err(format!("`{name}` isn't a project name"));
    }
    let real_root = root.canonicalize().map_err(|_| "The projects folder doesn't exist".to_string())?;
    let real = root.join(name).canonicalize().map_err(|_| format!("`{name}` isn't in your projects folder"))?;
    if real.parent() != Some(real_root.as_path()) || !real.is_dir() {
        return Err(format!("`{name}` isn't a folder directly inside your projects folder"));
    }
    Ok(real)
}

/// Sends a folder to the Recycle Bin (recoverable), never deleting it outright.
pub fn recycle(path: &Path) -> Result<(), String> {
    use windows::core::PCWSTR;
    use windows::Win32::UI::Shell::{
        SHFileOperationW, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_WANTNUKEWARNING, FO_DELETE, SHFILEOPSTRUCTW,
    };
    let plain = path.to_string_lossy().trim_start_matches(r"\\?\").to_string(); // the shell can't take \\?\ paths
    let from: Vec<u16> = plain.encode_utf16().chain([0, 0]).collect(); // a double-null-terminated list of one
    let mut op = SHFILEOPSTRUCTW {
        wFunc: FO_DELETE,
        pFrom: PCWSTR(from.as_ptr()),
        // WANTNUKEWARNING: if the bin can't take it (too big, no bin on that drive), Windows asks before
        // deleting for good instead of doing it silently; a "No" comes back as an aborted operation.
        fFlags: (FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_WANTNUKEWARNING).0 as u16,
        ..Default::default()
    };
    // SAFETY: `op` points at `from`, which lives across the call; no window handle is needed.
    let code = unsafe { SHFileOperationW(&mut op) };
    if code == 0 && !op.fAnyOperationsAborted.as_bool() { Ok(()) } else { Err(format!("Windows couldn't move it to the Recycle Bin ({code})")) }
}

/// The one-session settings: only the Stop hook in 7a (rules for remote sessions come with 7b).
pub fn session_settings(exe: &str) -> String {
    serde_json::json!({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": format!("\"{exe}\" --hook stop")}]}]}})
        .to_string()
}

pub struct CommandPlan {
    pub args: Vec<String>,
    pub cwd: PathBuf,
    pub removed_env: [&'static str; 3],
}

/// What gets started: arguments as a list (never one shell string), the folder, and the variables removed.
pub fn command_for(prompt: &str, settings_file: &Path, cwd: &Path) -> CommandPlan {
    CommandPlan {
        args: vec![prompt.to_string(), "--settings".into(), settings_file.to_string_lossy().into()],
        cwd: cwd.to_path_buf(),
        removed_env: AUTH_VARS,
    }
}

/// Where a session runs: one of the projects, or a folder the owner typed (laptop only).
enum Place {
    Project(String),
    Folder(String),
}

fn args_of(args: &Value) -> Result<(Place, String), String> {
    let object = args.as_object().ok_or("Arguments must be an object")?;
    if object.keys().any(|k| !matches!(k.as_str(), "project" | "folder" | "prompt")) {
        return Err("Only `project`, `folder` and `prompt` are accepted".to_string());
    }
    let place = match (object.get("project").and_then(Value::as_str), object.get("folder").and_then(Value::as_str)) {
        (Some(name), None) => Place::Project(name.to_string()),
        (None, Some(folder)) => Place::Folder(folder.trim().to_string()),
        _ => return Err("Give a project or a folder".to_string()),
    };
    let prompt = object.get("prompt").and_then(Value::as_str).ok_or("`prompt` must be text")?.trim();
    if prompt.is_empty() || prompt.chars().count() > MAX_PROMPT {
        return Err(format!("The prompt must be 1 to {MAX_PROMPT} characters"));
    }
    if prompt.chars().any(|c| c.is_control() && c != '\n' && c != '\t' && c != '\r') {
        return Err("The prompt has control characters".to_string());
    }
    Ok((place, prompt_for_claude(prompt)))
}

/// (what to call it, the folder) for a place, checked.
fn resolve(place: &Place, projects: &[Project]) -> Result<(String, PathBuf), String> {
    let (label, path) = match place {
        Place::Project(name) => {
            let project = find(name, projects)?;
            (project.name.clone(), PathBuf::from(&project.path))
        }
        Place::Folder(folder) => {
            let path = PathBuf::from(folder);
            if !crate::tools::is_disk_path(&path) {
                return Err(format!("`{folder}` isn't a full folder path on this computer"));
            }
            let label = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| folder.clone());
            (label, path)
        }
    };
    if !path.is_dir() {
        return Err(format!("`{}` doesn't exist", path.display()));
    }
    Ok((label, path))
}

/// claude reads an argument starting with "-" as an option ("--help", "- Goal: …"); a leading space keeps it the
/// prompt. The preview shows this same text, so what was confirmed is what is sent.
fn prompt_for_claude(prompt: &str) -> String {
    if prompt.starts_with('-') { format!(" {prompt}") } else { prompt.to_string() }
}

fn find<'a>(name: &str, projects: &'a [Project]) -> Result<&'a Project, String> {
    projects.iter().find(|p| p.name.eq_ignore_ascii_case(name)).ok_or_else(|| {
        let names: Vec<&str> = projects.iter().map(|p| p.name.as_str()).collect();
        if names.is_empty() {
            "No Claude Code projects yet: set a projects folder on the Projects page".to_string()
        } else {
            format!("`{name}` isn't one of your projects ({})", names.join(", "))
        }
    })
}

/// The confirm row: the folder and the full prompt, or why it can't start.
pub fn describe(args: &Value, projects: &[Project]) -> Result<String, String> {
    let (place, prompt) = args_of(args)?;
    let (_, path) = resolve(&place, projects)?;
    Ok(format!("Folder: {}\nPrompt:\n{prompt}", path.display()))
}

/// Starts the confirmed session in a new console; `on_change` runs when the number of running sessions changes.
pub fn start(args: &Value, projects: &[Project], settings_file: &Path, on_change: impl Fn() + Send + 'static)
    -> Result<String, String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;
    let (place, prompt) = args_of(args)?;
    let (label, path) = resolve(&place, projects)?;
    let exe = std::env::current_exe().map_err(|e| format!("Can't find this app's path: {e}"))?;
    std::fs::write(settings_file, session_settings(&exe.to_string_lossy()))
        .map_err(|e| format!("Can't write {}: {e}", settings_file.display()))?;
    let plan = command_for(&prompt, settings_file, &path);
    // shortcut: std inherits the parent's std handles; from the tray (no handles) claude gets the new console, but a
    // dev build started from a terminal hands it that terminal (checked live 2026-12-03). CreateProcessW without
    // STARTF_USESTDHANDLES if that ever matters outside development.
    let mut spawned = None;
    for program in claude_programs(std::env::var("USERPROFILE").ok().as_deref()) {
        let mut command = std::process::Command::new(&program);
        command.args(&plan.args).current_dir(&plan.cwd).creation_flags(CREATE_NEW_CONSOLE);
        for var in plan.removed_env {
            command.env_remove(var);
        }
        match command.spawn() {
            Ok(child) => {
                spawned = Some(child);
                break;
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            Err(e) => return Err(format!("Couldn't start Claude Code: {e}")),
        }
    }
    let mut child = spawned.ok_or("Claude Code isn't installed: see deploy/README.md")?;
    RUNNING.fetch_add(1, Ordering::SeqCst);
    on_change();
    std::thread::spawn(move || {
        let _ = child.wait();
        RUNNING.fetch_sub(1, Ordering::SeqCst);
        on_change();
    });
    Ok(format!("Started Claude Code in {label}"))
}

/// Where to look for claude: PATH first, then the native installer's folder. The app keeps the PATH it started
/// with, so a Claude Code installed (or a PATH changed) after the app started is still found.
fn claude_programs(user_profile: Option<&str>) -> Vec<PathBuf> {
    let mut programs = vec![PathBuf::from("claude")];
    if let Some(home) = user_profile {
        programs.push(Path::new(home).join(".local").join("bin").join("claude.exe"));
    }
    programs
}

/// A folder name as a project name the engine accepts.
fn as_name(folder: &str) -> String {
    let name: String = folder.chars().take(40).map(|c| if c.is_ascii_alphanumeric() || "._-".contains(c) { c } else { '-' }).collect();
    if name.is_empty() { "project".to_string() } else { name }
}

/// From the Stop hook's stdin: (project name, Claude's last message), or None when there is nothing to report.
pub fn hook_report(input: &str, projects: &[Project]) -> Option<(String, String)> {
    let parsed: Value = serde_json::from_str(input).ok()?;
    let message = parsed.get("last_assistant_message")?.as_str()?.trim();
    if message.is_empty() {
        return None;
    }
    let cwd = parsed.get("cwd").and_then(Value::as_str).unwrap_or("");
    let project = projects.iter().find(|p| p.path.trim_end_matches('\\').eq_ignore_ascii_case(cwd.trim_end_matches('\\')))
        .map(|p| p.name.clone())
        .unwrap_or_else(|| as_name(Path::new(cwd).file_name().and_then(|n| n.to_str()).unwrap_or("")));
    Some((project, message.chars().take(MAX_REPORT).collect()))
}

/// Posts a report; best effort, bounded by REPORT_TIMEOUT.
pub fn post_report(base_url: &str, key: &str, project: &str, message: &str) -> Result<(), String> {
    let agent: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(REPORT_TIMEOUT)).build().into();
    agent.post(format!("{base_url}/api/claude/report"))
        .header("Authorization", format!("Bearer {key}"))
        .send_json(serde_json::json!({"project": project, "message": message}))
        .map(|_| ())
        .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::path::PathBuf;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("pa-claude-{}-{name}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn projects_are_the_root_folders_plain_subfolders_newest_first() {
        let root = temp_dir("root");
        for name in ["older", "newer", ".git", "bad name", "hidden"] {
            std::fs::create_dir_all(root.join(name)).unwrap();
        }
        std::fs::write(root.join("file.txt"), "x").unwrap();
        mark_hidden(&root.join("hidden"));
        std::thread::sleep(std::time::Duration::from_millis(30));
        std::fs::write(root.join("newer").join("touch"), "x").unwrap();
        let names: Vec<String> = list(&root).unwrap().into_iter().map(|p| p.name).collect();
        assert_eq!(names, ["newer", "older"]);
        assert!(list(&root.join("missing")).unwrap_err().contains("doesn't exist"));
    }

    fn mark_hidden(path: &Path) {
        let _ = std::process::Command::new("attrib").arg("+h").arg(path).status();
    }

    #[test]
    fn the_root_is_saved_and_an_old_list_only_suggests_one() {
        let dir = temp_dir("rootfile");
        let file = dir.join("projects.json");
        std::fs::write(&file, r#"[{"name": "a", "path": "C:\\Code\\a"}]"#).unwrap();
        assert_eq!(load_root(&file), (None, Some(r"C:\Code".to_string())));
        save_root(&file, &dir.to_string_lossy()).unwrap();
        assert_eq!(load_root(&file), (Some(dir.to_string_lossy().to_string()), None));
        assert!(save_root(&file, r"\\server\share").is_err());
        assert!(save_root(&file, r"C:\does\not\exist\here").is_err());
    }

    #[test]
    fn creating_needs_a_plain_new_name() {
        let root = temp_dir("create");
        assert_eq!(create(&root, "thesis").unwrap().name, "thesis");
        assert!(root.join("thesis").is_dir());
        for bad in ["thesis", "..", ".hidden", "a\\b", "a/b", "bad name", ""] {
            assert!(create(&root, bad).is_err(), "{bad}");
        }
        assert!(!valid_name("thesis.")); // final review: Windows drops a trailing dot, so it names another folder
    }

    #[test]
    fn deleting_only_reaches_a_direct_child_of_the_root() {  // sidebar Review Focus 1
        let root = temp_dir("delete");
        std::fs::create_dir_all(root.join("thesis")).unwrap();
        assert_eq!(delete_target(&root, "thesis").unwrap(), root.join("thesis").canonicalize().unwrap());
        for bad in ["..", ".", "a\\b", "C:\\x", "missing", ""] {
            assert!(delete_target(&root, bad).is_err(), "{bad}");
        }
        let outside = temp_dir("outside");
        let link = root.join("link");
        let _ = std::process::Command::new("cmd").args(["/c", "mklink", "/J"]).arg(&link).arg(&outside).status();
        if link.exists() {
            assert!(delete_target(&root, "link").is_err(), "a junction pointing outside is refused");
        }
    }

    #[test]
    fn a_typed_folder_is_shown_and_checked() {  // sidebar Review Focus 2
        let dir = temp_dir("Tài liệu old repo");
        let shown = describe(&json!({"folder": dir.to_string_lossy(), "prompt": "Fix it."}), &[]).unwrap();
        assert!(shown.starts_with(&format!("Folder: {}", dir.to_string_lossy())));
        for bad in [r"\\server\share", r"relative\path", r"C:\does\not\exist\here"] {
            assert!(describe(&json!({"folder": bad, "prompt": "x"}), &[]).is_err(), "{bad}");
        }
        assert!(describe(&json!({"folder": dir.to_string_lossy(), "project": "p", "prompt": "x"}), &[]).is_err());
    }

    #[test]
    fn the_session_file_only_adds_the_stop_hook_running_this_app() {
        let text = session_settings(r"C:\Apps\pocket assistant.exe");
        let parsed: Value = serde_json::from_str(&text).unwrap();
        let command = parsed["hooks"]["Stop"][0]["hooks"][0]["command"].as_str().unwrap();
        assert_eq!(command, r#""C:\Apps\pocket assistant.exe" --hook stop"#);
        assert_eq!(parsed["hooks"]["Stop"][0]["hooks"][0]["type"], "command");
        assert!(parsed.get("permissions").is_none(), "7a adds no rules: the owner is at the terminal");
    }

    #[test]
    fn the_prompt_is_one_argument_and_the_api_key_never_reaches_the_session() {  // Review Focus 1 and 3
        let prompt = "Fix \"quotes\" & pipes | %PATH% ^ < >\nline two";
        let plan = command_for(prompt, Path::new(r"C:\s\session.json"), Path::new(r"C:\code\p"));
        assert_eq!(plan.args, vec![prompt.to_string(), "--settings".into(), r"C:\s\session.json".into()]);
        assert_eq!(plan.cwd, PathBuf::from(r"C:\code\p"));
        for var in ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"] {
            assert!(plan.removed_env.contains(&var), "{var}");
        }
    }

    #[test]
    fn claude_is_looked_up_on_path_then_in_its_standard_install_folder() {
        assert_eq!(claude_programs(Some(r"C:\Users\me")),
                   vec![PathBuf::from("claude"), PathBuf::from(r"C:\Users\me\.local\bin\claude.exe")]);
        assert_eq!(claude_programs(None), vec![PathBuf::from("claude")]);
    }

    #[test]
    fn a_prompt_starting_with_a_dash_is_never_read_as_an_option() {  // final review 2
        let dir = temp_dir("d");
        let projects = vec![Project { name: "p".into(), path: dir.to_string_lossy().into() }];
        let (_, prompt) = args_of(&json!({"project": "p", "prompt": "--help me fix it"})).unwrap();
        assert!(!prompt.starts_with('-') && prompt.trim_start() == "--help me fix it");
        let shown = describe(&json!({"project": "p", "prompt": "- Goal: x"}), &projects).unwrap();
        assert!(shown.ends_with(&prompt_for_claude("- Goal: x")));
    }

    #[test]
    fn the_preview_shows_folder_and_prompt_and_refuses_unknown_projects() {  // Review Focus 2
        let dir = temp_dir("v");
        let projects = vec![Project { name: "pocket-assistant".into(), path: dir.to_string_lossy().into() }];
        let shown = describe(&json!({"project": "pocket-assistant", "prompt": "Add dark mode."}), &projects).unwrap();
        assert!(shown.contains(&dir.to_string_lossy().to_string()) && shown.contains("Add dark mode."));
        assert!(describe(&json!({"project": "other", "prompt": "x"}), &projects).is_err());
        assert!(describe(&json!({"project": "pocket-assistant", "prompt": "bell\u{7}"}), &projects).is_err());
        assert!(describe(&json!({"project": "pocket-assistant", "prompt": "x".repeat(4001)}), &projects).is_err());
        assert!(describe(&json!({"project": "pocket-assistant", "prompt": "x", "extra": 1}), &projects).is_err());
    }

    #[test]
    fn the_stop_hook_maps_the_folder_to_its_project_and_caps_the_message() {
        let projects = vec![Project { name: "pocket-assistant".into(), path: r"C:\Code\Pocket-Assistant".into() }];
        let input = json!({"cwd": r"c:\code\pocket-assistant", "last_assistant_message": "Done.".repeat(3000)}).to_string();
        let (project, message) = hook_report(&input, &projects).unwrap();
        assert_eq!(project, "pocket-assistant");
        assert_eq!(message.chars().count(), MAX_REPORT);
        let other = json!({"cwd": r"C:\Elsewhere\my repo (1)", "last_assistant_message": "ok"}).to_string();
        assert_eq!(hook_report(&other, &projects).unwrap().0, "my-repo--1-");
        assert!(hook_report("not json", &projects).is_none());
        assert!(hook_report(&json!({"cwd": "C:\\x"}).to_string(), &projects).is_none(), "no message, no report");
    }
}
