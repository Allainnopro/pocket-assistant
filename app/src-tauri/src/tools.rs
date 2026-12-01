//! The laptop's side of a command: the engine proposes `{tool, args}`, this file re-validates it (args are
//! untrusted) and runs it. No shell is ever started and no path or program comes from the model: URLs and
//! folders go to the OS opener after checks, apps are only Start Menu shortcuts we scanned ourselves.

use serde_json::Value;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

const MAX_QUERY: usize = 200;
const MAX_NAME: usize = 100;
const MAX_CANDIDATES: usize = 5;
const YOUTUBE_PREFIX: &str = "https://www.youtube.com/";
const MEDIA_ACTIONS: [&str; 6] = ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"];

/// The scanned Start Menu shortcuts: (display name, .lnk path).
static APPS: Mutex<Vec<(String, PathBuf)>> = Mutex::new(Vec::new());

/// One string argument, and no other keys: the engine already checked this, the laptop checks again.
fn one_string(args: &Value, key: &str, max: usize) -> Result<String, String> {
    let object = args.as_object().ok_or("Arguments must be an object")?;
    if object.keys().any(|k| k != key) {
        return Err(format!("Only `{key}` is accepted"));
    }
    let text = object.get(key).and_then(Value::as_str).ok_or_else(|| format!("`{key}` must be text"))?.trim();
    if text.is_empty() {
        return Err(format!("`{key}` is empty"));
    }
    if text.chars().count() > max {
        return Err(format!("`{key}` is longer than {max} characters"));
    }
    Ok(text.to_string())
}

fn has_unsafe_char(text: &str) -> bool {
    text.chars().any(|c| c.is_whitespace() || c.is_control())
}

fn valid_host(host: &str) -> bool {
    host.contains('.')
        && !host.starts_with(['.', '-'])
        && !host.ends_with(['.', '-'])
        && host.chars().all(|c| c.is_alphanumeric() || c == '.' || c == '-')
}

/// http/https only; a bare domain gets `https://`. Everything else (javascript:, file:, C:\) is refused.
fn check_url(input: &str) -> Result<String, String> {
    let url = input.trim();
    if url.is_empty() || has_unsafe_char(url) {
        return Err("Not a web address".to_string());
    }
    if let Some((scheme, rest)) = url.split_once("://") {
        let host = rest.split(['/', '?', '#']).next().unwrap_or("");
        let host = host.rsplit_once(':').filter(|(_, port)| port.chars().all(|c| c.is_ascii_digit())).map_or(host, |(h, _)| h);
        return if matches!(scheme.to_ascii_lowercase().as_str(), "http" | "https") && !host.is_empty() && !host.contains('@') {
            Ok(url.to_string())
        } else {
            Err("Only http and https addresses are allowed".to_string())
        };
    }
    let host = url.split(['/', '?', '#']).next().unwrap_or("");
    if valid_host(host) {
        Ok(format!("https://{url}"))
    } else {
        Err("Not a web address".to_string())
    }
}

fn check_youtube_url(url: &str) -> Result<String, String> {
    let url = url.trim();
    if url.starts_with(YOUTUBE_PREFIX) && !has_unsafe_char(url) {
        Ok(url.to_string())
    } else {
        Err(format!("Only {YOUTUBE_PREFIX} links are allowed"))
    }
}

/// Percent-encodes UTF-8 bytes except the RFC 3986 unreserved set.
fn encode_query(text: &str) -> String {
    text.bytes()
        .map(|b| if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~') { (b as char).to_string() } else { format!("%{b:02X}") })
        .collect()
}

fn search_url(query: &str) -> String {
    format!("https://www.google.com/search?q={}", encode_query(query))
}

/// Only `C:\...` style paths: UNC (`\\server`, `//server`), device (`//./`) and verbatim (`//?/`) forms would
/// reach the network or devices at the first filesystem call, so they are refused before any such call.
fn is_disk_path(path: &Path) -> bool {
    use std::path::{Component, Prefix};
    let mut parts = path.components();
    matches!(parts.next(), Some(Component::Prefix(p)) if matches!(p.kind(), Prefix::Disk(_)))
        && matches!(parts.next(), Some(Component::RootDir))
}

/// A known folder name, or an absolute path that is an existing directory. `known` maps a lowercase name to its path.
fn resolve_folder(input: &str, known: impl Fn(&str) -> Option<PathBuf>) -> Result<PathBuf, String> {
    let name = input.trim();
    if let Some(path) = known(&name.to_lowercase()) {
        return Ok(path);
    }
    let path = Path::new(name);
    if !is_disk_path(path) {
        return Err(format!("`{name}` is not a known folder or a full folder path"));
    }
    if path.components().any(|c| matches!(c, std::path::Component::ParentDir)) {
        return Err("Folder paths can't use `..`".to_string());
    }
    let real = path.canonicalize().map_err(|_| format!("`{name}` does not exist"))?;
    if !real.is_dir() {
        return Err(format!("`{name}` is not a folder"));
    }
    // canonicalize adds the \\?\ prefix; the opener wants the plain drive path
    let plain = real.to_string_lossy().strip_prefix(r"\\?\").filter(|rest| !rest.starts_with("UNC")).map(PathBuf::from);
    Ok(plain.unwrap_or(real))
}

fn known_folder(name: &str) -> Option<PathBuf> {
    use windows::Win32::UI::Shell::*;
    let id = match name {
        "downloads" => FOLDERID_Downloads,
        "documents" => FOLDERID_Documents,
        "desktop" => FOLDERID_Desktop,
        "pictures" => FOLDERID_Pictures,
        "music" => FOLDERID_Music,
        "videos" => FOLDERID_Videos,
        _ => return None,
    };
    // SAFETY: the returned string is owned by COM; it is copied, then freed exactly once.
    unsafe {
        let raw = SHGetKnownFolderPath(&id, KNOWN_FOLDER_FLAG(0), None).ok()?;
        let path = raw.to_string().ok().map(PathBuf::from);
        windows::Win32::System::Com::CoTaskMemFree(Some(raw.0 as *const _));
        path
    }
}

/// The one shortcut `query` names: an exact name wins, otherwise a name containing it, if only one does.
fn match_app(query: &str, names: &[String]) -> Result<usize, String> {
    let q = query.trim().to_lowercase();
    if q.is_empty() {
        return Err("No app name given".to_string());
    }
    if let Some(i) = names.iter().position(|n| n.to_lowercase() == q) {
        return Ok(i);
    }
    let hits: Vec<usize> = (0..names.len()).filter(|&i| names[i].to_lowercase().contains(&q)).collect();
    match hits.as_slice() {
        [] => Err(format!("No app called `{query}` in the Start menu")),
        [one] => Ok(*one),
        many => {
            let shown: Vec<&str> = many.iter().take(MAX_CANDIDATES).map(|&i| names[i].as_str()).collect();
            Err(format!("`{query}` matches several apps: {}. Say which one", shown.join(", ")))
        }
    }
}

/// Uninstallers sit in the Start Menu too; they are never something a voice-style "open" should start.
fn is_uninstaller(name: &str) -> bool {
    name.trim_start().to_lowercase().starts_with("uninstall")
}

const MAX_SCAN_DEPTH: usize = 6;

fn scan_lnks(dir: &Path, out: &mut Vec<(String, PathBuf)>, depth: usize) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let Ok(kind) = entry.file_type() else { continue };
        let path = entry.path();
        // file_type does not follow links, so a junction loop cannot recurse forever
        if kind.is_dir() {
            if depth < MAX_SCAN_DEPTH {
                scan_lnks(&path, out, depth + 1);
            }
        } else if path.extension().is_some_and(|e| e.eq_ignore_ascii_case("lnk")) {
            if let Some(name) = path.file_stem().and_then(|s| s.to_str()).filter(|n| !is_uninstaller(n)) {
                out.push((name.to_string(), path));
            }
        }
    }
}

fn scan_start_menu() -> Vec<(String, PathBuf)> {
    let mut found = Vec::new();
    for var in ["ProgramData", "APPDATA"] {
        if let Some(base) = std::env::var_os(var) {
            scan_lnks(&Path::new(&base).join(r"Microsoft\Windows\Start Menu\Programs"), &mut found, 0);
        }
    }
    found.sort_by_key(|(name, _)| name.to_lowercase());
    found
}

/// Rescans the Start Menu; returns how many shortcuts were found.
#[tauri::command]
pub fn refresh_apps() -> usize {
    let found = scan_start_menu();
    let count = found.len();
    *APPS.lock().expect("apps lock") = found;
    count
}

fn open_app(name: &str) -> Result<String, String> {
    if APPS.lock().expect("apps lock").is_empty() {
        refresh_apps();
    }
    let (label, path) = {
        let apps = APPS.lock().expect("apps lock");
        let names: Vec<String> = apps.iter().map(|(n, _)| n.clone()).collect();
        apps[match_app(name, &names)?].clone()
    };
    tauri_plugin_opener::open_path(&path, None::<&str>).map_err(|e| format!("Couldn't start {label}: {e}"))?;
    Ok(format!("Opened {label}"))
}

fn media_key(action: &str) -> Result<u16, String> {
    use windows::Win32::UI::Input::KeyboardAndMouse::*;
    Ok(match action {
        "play_pause" => VK_MEDIA_PLAY_PAUSE,
        "next" => VK_MEDIA_NEXT_TRACK,
        "previous" => VK_MEDIA_PREV_TRACK,
        "volume_up" => VK_VOLUME_UP,
        "volume_down" => VK_VOLUME_DOWN,
        "mute" => VK_VOLUME_MUTE,
        other => return Err(format!("Unknown media action `{other}`; use one of {}", MEDIA_ACTIONS.join(", "))),
    }
    .0)
}

fn press_media_key(key: u16) -> Result<(), String> {
    use windows::Win32::UI::Input::KeyboardAndMouse::*;
    let event = |flags| INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 { ki: KEYBDINPUT { wVk: VIRTUAL_KEY(key), wScan: 0, dwFlags: flags, time: 0, dwExtraInfo: 0 } },
    };
    let inputs = [event(KEYBD_EVENT_FLAGS(0)), event(KEYEVENTF_KEYUP)];
    // SAFETY: `inputs` is a valid slice of INPUT and the size passed is that struct's size.
    let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
    if sent == inputs.len() as u32 { Ok(()) } else { Err("Windows did not accept the key press".to_string()) }
}

fn open_url(url: &str) -> Result<(), String> {
    tauri_plugin_opener::open_url(url, None::<&str>).map_err(|e| format!("Couldn't open the browser: {e}"))
}

/// Runs one tool. Ok is a short line for the toast; Err is the reason it was refused or failed.
#[tauri::command]
pub fn run_tool(tool: String, args: Value) -> Result<String, String> {
    match tool.as_str() {
        "play_youtube" => {
            // the engine sends the search text along with the link it found
            if let Some(query) = args.get("query") {
                if !query.as_str().is_some_and(|q| q.chars().count() <= MAX_QUERY) {
                    return Err("`query` must be text of at most 200 characters".to_string());
                }
            }
            let mut link_only = args.clone();
            link_only.as_object_mut().ok_or("Arguments must be an object")?.remove("query");
            let url = check_youtube_url(&one_string(&link_only, "url", 2000)?)?;
            open_url(&url)?;
            Ok("Opened YouTube".to_string())
        }
        "open_website" => {
            let url = check_url(&one_string(&args, "url", 2000)?)?;
            open_url(&url)?;
            Ok(format!("Opened {url}"))
        }
        "web_search" => {
            let query = one_string(&args, "query", MAX_QUERY)?;
            open_url(&search_url(&query))?;
            Ok(format!("Searched for {query}"))
        }
        "open_folder" => {
            let path = resolve_folder(&one_string(&args, "folder", 500)?, known_folder)?;
            tauri_plugin_opener::open_path(&path, None::<&str>).map_err(|e| format!("Couldn't open the folder: {e}"))?;
            Ok(format!("Opened {}", path.display()))
        }
        "open_app" => open_app(&one_string(&args, "name", MAX_NAME)?),
        "media" => {
            let action = one_string(&args, "action", MAX_NAME)?;
            press_media_key(media_key(&action)?)?;
            Ok(format!("Done: {action}"))
        }
        _ => Err("not yet".to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::path::PathBuf;

    fn names(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn urls_allow_http_and_bare_domains_only() {
        assert_eq!(check_url("https://example.com/a?b=1").unwrap(), "https://example.com/a?b=1");
        assert_eq!(check_url("http://example.com").unwrap(), "http://example.com");
        assert_eq!(check_url("example.com/path").unwrap(), "https://example.com/path");
        for bad in ["javascript:alert(1)", "javascript://%0aalert(1)", "file:///C:/x", r"C:\Windows\notepad.exe", "ftp://x.com", "", "notadomain", "https://", "https://a@evil.com", "https://x.com/a b", "https://x.com/\nb"] {
            assert!(check_url(bad).is_err(), "{bad} should be refused");
        }
    }

    #[test]
    fn youtube_must_be_a_youtube_link() {
        assert!(check_youtube_url("https://www.youtube.com/watch?v=abc").is_ok());
        for bad in ["https://www.youtube.com.evil.com/x", "http://www.youtube.com/x", "https://evil.com/https://www.youtube.com/", "https://www.youtube.com/ x"] {
            assert!(check_youtube_url(bad).is_err(), "{bad} should be refused");
        }
    }

    #[test]
    fn search_encodes_unicode_and_reserved_characters() {
        assert_eq!(search_url("Để Ai Cần & x"), "https://www.google.com/search?q=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n%20%26%20x");
    }

    #[test]
    fn folders_resolve_known_names_and_real_directories_only() {
        let known = |n: &str| (n == "downloads").then(|| PathBuf::from(r"C:\Users\x\Downloads"));
        assert_eq!(resolve_folder(" Downloads ", known).unwrap(), PathBuf::from(r"C:\Users\x\Downloads"));
        let dir = std::env::temp_dir();
        assert!(resolve_folder(dir.to_str().unwrap(), known).is_ok());
        let file = std::env::current_exe().unwrap();
        assert!(resolve_folder(file.to_str().unwrap(), known).is_err(), "a file is not a folder");
        for bad in [r"..\..", "../x", r"C:\nope\does\not\exist", r"\\server\share", "//server/share", r"/\server\share", r"\/server/share", "//./C:/Windows", "//?/C:/Windows", "Downloads\\..", r"C:\Windows\..\Windows", "relative", ""] {
            assert!(resolve_folder(bad, known).is_err(), "{bad} should be refused");
        }
    }

    #[test]
    fn apps_match_one_shortcut_or_explain() {
        let list = names(&["Visual Studio Code", "Notepad", "Google Chrome", "Chrome Remote Desktop", "Notepad++"]);
        assert_eq!(match_app("code", &list).unwrap(), 0);
        assert_eq!(match_app("NOTEPAD", &list).unwrap(), 1, "exact name beats longer ones");
        let err = match_app("chrome", &list).unwrap_err();
        assert!(err.contains("Google Chrome") && err.contains("Chrome Remote Desktop"), "{err}");
        assert!(match_app("notepad & del x", &list).is_err());
        assert!(match_app("`rm -rf`", &list).is_err());
        assert!(match_app("  ", &list).is_err());
    }

    #[test]
    fn uninstallers_are_not_apps() {
        assert!(is_uninstaller("Uninstall Foo") && is_uninstaller("uninstall"));
        assert!(!is_uninstaller("Foo Uninstaller") && !is_uninstaller("Notepad"));
    }

    #[test]
    fn youtube_accepts_the_engines_args_shape() {
        // refused by the YouTube check, not by the argument shape
        let bad = run_tool("play_youtube".into(), json!({"query": "x", "url": "https://evil.com/"})).unwrap_err();
        assert!(bad.contains("youtube.com"), "{bad}");
        assert!(run_tool("play_youtube".into(), json!({"query": 5, "url": "https://www.youtube.com/x"})).is_err());
        assert!(run_tool("play_youtube".into(), json!({"url": "https://www.youtube.com/x", "extra": 1})).is_err());
    }

    #[test]
    fn media_actions_are_exhaustive() {
        for action in MEDIA_ACTIONS {
            assert!(media_key(action).is_ok(), "{action}");
        }
        assert!(media_key("shutdown").is_err());
        assert!(media_key("").is_err());
    }

    #[test]
    fn args_must_be_one_known_string() {
        assert!(one_string(&json!({"query": "a"}), "query", 5).is_ok());
        assert!(one_string(&json!({"query": "a", "x": 1}), "query", 5).is_err());
        assert!(one_string(&json!({"query": 1}), "query", 5).is_err());
        assert!(one_string(&json!({"query": "toolong"}), "query", 5).is_err());
        assert!(one_string(&json!("query"), "query", 5).is_err());
    }

    #[test]
    fn unknown_and_later_tools_are_refused() {
        assert!(run_tool("format_disk".into(), json!({})).is_err());
        assert_eq!(run_tool("find_file".into(), json!({"query": "a"})).unwrap_err(), "not yet");
    }
}
