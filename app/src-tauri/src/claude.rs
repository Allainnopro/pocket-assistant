//! Claude Code from the bar (M7 part a): the owner's project list, starting `claude` in a visible console in a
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
    (1..=40).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

/// The list as it may be saved: plain unique names, existing local disk folders, at most MAX_PROJECTS.
pub fn validate(projects: Vec<Project>) -> Result<Vec<Project>, String> {
    if projects.len() > MAX_PROJECTS {
        return Err(format!("At most {MAX_PROJECTS} projects"));
    }
    let mut seen = std::collections::HashSet::new();
    for p in &projects {
        if !valid_name(&p.name) {
            return Err(format!("`{}`: a name is up to 40 letters, digits, dots, dashes or underscores", p.name));
        }
        if !seen.insert(p.name.to_lowercase()) {
            return Err(format!("`{}` is in the list twice", p.name));
        }
        let path = Path::new(&p.path);
        if !crate::tools::is_disk_path(path) || !path.is_dir() {
            return Err(format!("`{}` is not a folder on this computer", p.path));
        }
    }
    Ok(projects)
}

pub fn load(file: &Path) -> Vec<Project> {
    std::fs::read_to_string(file).ok().and_then(|text| serde_json::from_str(&text).ok()).unwrap_or_default()
}

pub fn save(file: &Path, projects: Vec<Project>) -> Result<(), String> {
    let projects = validate(projects)?;
    if let Some(dir) = file.parent() {
        std::fs::create_dir_all(dir).map_err(|e| format!("Can't create {}: {e}", dir.display()))?;
    }
    std::fs::write(file, serde_json::to_string_pretty(&projects).expect("projects serialize"))
        .map_err(|e| format!("Can't write {}: {e}", file.display()))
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

fn args_of(args: &Value) -> Result<(String, String), String> {
    let object = args.as_object().ok_or("Arguments must be an object")?;
    if object.keys().any(|k| k != "project" && k != "prompt") {
        return Err("Only `project` and `prompt` are accepted".to_string());
    }
    let project = object.get("project").and_then(Value::as_str).ok_or("`project` must be text")?;
    let prompt = object.get("prompt").and_then(Value::as_str).ok_or("`prompt` must be text")?.trim();
    if prompt.is_empty() || prompt.chars().count() > MAX_PROMPT {
        return Err(format!("The prompt must be 1 to {MAX_PROMPT} characters"));
    }
    if prompt.chars().any(|c| c.is_control() && c != '\n' && c != '\t' && c != '\r') {
        return Err("The prompt has control characters".to_string());
    }
    Ok((project.to_string(), prompt_for_claude(prompt)))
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
            "No Claude Code projects yet: add one in Settings → Desktop agent".to_string()
        } else {
            format!("`{name}` isn't one of your projects ({})", names.join(", "))
        }
    })
}

/// The confirm row: the folder and the full prompt, or why it can't start.
pub fn describe(args: &Value, projects: &[Project]) -> Result<String, String> {
    let (name, prompt) = args_of(args)?;
    let project = find(&name, projects)?;
    if !Path::new(&project.path).is_dir() {
        return Err(format!("`{}` no longer exists", project.path));
    }
    Ok(format!("Folder: {}\nPrompt:\n{prompt}", project.path))
}

/// Starts the confirmed session in a new console; `on_change` runs when the number of running sessions changes.
pub fn start(args: &Value, projects: &[Project], settings_file: &Path, on_change: impl Fn() + Send + 'static)
    -> Result<String, String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;
    let (name, prompt) = args_of(args)?;
    let project = find(&name, projects)?;
    let exe = std::env::current_exe().map_err(|e| format!("Can't find this app's path: {e}"))?;
    std::fs::write(settings_file, session_settings(&exe.to_string_lossy()))
        .map_err(|e| format!("Can't write {}: {e}", settings_file.display()))?;
    let plan = command_for(&prompt, settings_file, Path::new(&project.path));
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
    Ok(format!("Started Claude Code in {}", project.name))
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
    fn projects_need_a_plain_unique_name_and_a_real_local_folder() {
        let dir = temp_dir("p");
        let ok = vec![Project { name: "pocket-assistant".into(), path: dir.to_string_lossy().into() }];
        assert_eq!(validate(ok.clone()).unwrap(), ok);
        for bad in [
            vec![Project { name: "bad name".into(), path: dir.to_string_lossy().into() }],
            vec![Project { name: "a".into(), path: r"C:\does\not\exist\here".into() }],
            vec![Project { name: "a".into(), path: r"\\server\share".into() }],
            vec![Project { name: "A".into(), path: dir.to_string_lossy().into() },
                 Project { name: "a".into(), path: dir.to_string_lossy().into() }],
        ] {
            assert!(validate(bad).is_err());
        }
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
