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

/// One entry of the shared platform list (`src/assistant/platforms.json`, also read by the engine and the bar).
#[derive(serde::Deserialize)]
struct Platform {
    name: String,
    label: String,
    kinds: Vec<String>,
    web: String,
    app: Option<String>,
}

#[derive(serde::Deserialize)]
struct PlatformList {
    platforms: Vec<Platform>,
}

fn platforms() -> &'static [Platform] {
    static LIST: std::sync::OnceLock<Vec<Platform>> = std::sync::OnceLock::new();
    LIST.get_or_init(|| {
        let raw = include_str!("../../../src/assistant/platforms.json");
        serde_json::from_str::<PlatformList>(raw).expect("platforms.json is checked by tests").platforms
    })
}

/// `en` or `pt-BR`: the only shape `to` may take, so it can go into a link unencoded.
fn valid_language(code: &str) -> bool {
    let b = code.as_bytes();
    let lower = |s: &[u8]| s.iter().all(u8::is_ascii_lowercase);
    match b.len() {
        2 => lower(b),
        5 => lower(&b[..2]) && b[2] == b'-' && b[3..].iter().all(u8::is_ascii_uppercase),
        _ => false,
    }
}

/// The link for `query` on platform `name`, used as `kind` (play or search). Built by code from the list only;
/// the Spotify app link only when the app is installed, since Windows can't open `spotify:` otherwise.
fn platform_link(name: &str, kind: &str, query: &str, to: Option<&str>, spotify_installed: bool) -> Result<String, String> {
    let allowed: Vec<&Platform> = platforms().iter().filter(|p| p.kinds.iter().any(|k| k == kind)).collect();
    let Some(platform) = allowed.iter().find(|p| p.name.eq_ignore_ascii_case(name)) else {
        let known: Vec<&str> = allowed.iter().map(|p| p.name.as_str()).collect();
        return Err(format!("`{name}` is not a platform for {kind}; known: {}", known.join(", ")));
    };
    let to = to.unwrap_or("en");
    if !valid_language(to) {
        return Err("`to` must be a language code like en or pt-BR".to_string());
    }
    let template = match &platform.app {
        Some(app) if spotify_installed && platform.name == "spotify" => app,
        _ => &platform.web,
    };
    Ok(template.replace("{to}", to).replace("{q}", &encode_query(query)))
}

/// A Spotify track or playlist the engine found: the app link when Spotify is installed, else the web player.
fn spotify_target(uri: &str, installed: bool) -> Result<String, String> {
    let (kind, id) = uri.strip_prefix("spotify:").and_then(|rest| rest.split_once(':')).ok_or("Not a Spotify link")?;
    if !matches!(kind, "track" | "playlist") || id.len() != 22 || !id.bytes().all(|b| b.is_ascii_alphanumeric()) {
        return Err("Only Spotify track and playlist links are allowed".to_string());
    }
    Ok(if installed { uri.to_string() } else { format!("https://open.spotify.com/{kind}/{id}") })
}

fn spotify_installed() -> bool {
    if APPS.lock().expect("apps lock").is_empty() {
        refresh_apps();
    }
    APPS.lock().map(|apps| apps.iter().any(|(name, _)| name.eq_ignore_ascii_case("spotify"))).unwrap_or(false)
}

/// Text argument `key` of at most `max` characters, if present.
fn optional_string(object: &serde_json::Map<String, Value>, key: &str, max: usize) -> Result<Option<String>, String> {
    let Some(value) = object.get(key) else { return Ok(None) };
    let text = value.as_str().ok_or_else(|| format!("`{key}` must be text"))?.trim();
    if text.is_empty() {
        return Err(format!("`{key}` is empty"));
    }
    if text.chars().count() > max {
        return Err(format!("`{key}` is longer than {max} characters"));
    }
    Ok(Some(text.to_string()))
}

/// play/search arguments: `query` and `platform` always, plus only the `extra` keys.
fn platform_args<'a>(args: &'a Value, extra: &[&str]) -> Result<(&'a serde_json::Map<String, Value>, String, String), String> {
    let object = args.as_object().ok_or("Arguments must be an object")?;
    if let Some(bad) = object.keys().find(|k| !["query", "platform"].contains(&k.as_str()) && !extra.contains(&k.as_str())) {
        return Err(format!("`{bad}` is not accepted here"));
    }
    let query = optional_string(object, "query", MAX_QUERY)?.ok_or("`query` must be text")?;
    let platform = optional_string(object, "platform", MAX_NAME)?.ok_or("`platform` must be text")?;
    Ok((object, query, platform))
}

fn label(name: &str) -> &'static str {
    platforms().iter().find(|p| p.name.eq_ignore_ascii_case(name)).map_or("", |p| p.label.as_str())
}

/// Only `C:\...` style paths: UNC (`\\server`, `//server`), device (`//./`) and verbatim (`//?/`) forms would
/// reach the network or devices at the first filesystem call, so they are refused before any such call.
pub(crate) fn is_disk_path(path: &Path) -> bool {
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

/// A Store app from the Apps folder, opened through `shell:AppsFolder\<app id>`. Only real app ids
/// (`Family_publisher!App`) qualify; desktop apps there are paths and come from shortcuts instead.
fn store_app(name: &str, app_id: &str) -> Option<(String, PathBuf)> {
    let safe = |c: char| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-' | '!');
    let valid = app_id.matches('!').count() == 1 && app_id.chars().all(safe);
    (valid && !name.trim().is_empty() && !is_uninstaller(name))
        .then(|| (name.to_string(), PathBuf::from(format!(r"shell:AppsFolder\{app_id}"))))
}

/// Shortcuts first (they also map a name to its exe); Store apps fill in the names no shortcut has.
fn merge_apps(mut lnks: Vec<(String, PathBuf)>, store: Vec<(String, PathBuf)>) -> Vec<(String, PathBuf)> {
    for (name, path) in store {
        if !lnks.iter().any(|(n, _)| n.eq_ignore_ascii_case(&name)) {
            lnks.push((name, path));
        }
    }
    lnks.sort_by_key(|(name, _)| name.to_lowercase());
    lnks
}

fn scan_store_apps() -> Vec<(String, PathBuf)> {
    use windows::Win32::System::Com::*;
    use windows::Win32::UI::Shell::*;
    let mut out = Vec::new();
    // SAFETY: COM calls on interfaces created here; each returned string is copied, then freed once;
    // COM is un-initialised only if this call initialised it.
    unsafe {
        let started = CoInitializeEx(None, COINIT_APARTMENTTHREADED).is_ok();
        let text = |item: &IShellItem, kind| {
            let raw = item.GetDisplayName(kind).ok()?;
            let s = raw.to_string().ok();
            CoTaskMemFree(Some(raw.0 as *const _));
            s
        };
        if let Ok(folder) = SHGetKnownFolderItem::<IShellItem>(&FOLDERID_AppsFolder, KF_FLAG_DEFAULT, None) {
            if let Ok(items) = folder.BindToHandler::<_, IEnumShellItems>(None, &BHID_EnumItems) {
                loop {
                    let mut one = [None];
                    let mut fetched = 0u32;
                    // Next returns S_FALSE (still Ok) at the end, so the fetched count decides
                    if items.Next(&mut one, Some(&mut fetched)).is_err() || fetched == 0 {
                        break;
                    }
                    let Some(item) = one[0].take() else { break };
                    if let (Some(name), Some(id)) = (text(&item, SIGDN_NORMALDISPLAY), text(&item, SIGDN_PARENTRELATIVEPARSING)) {
                        out.extend(store_app(&name, &id));
                    }
                }
            }
        }
        if started {
            CoUninitialize();
        }
    }
    out
}

fn scan_start_menu() -> Vec<(String, PathBuf)> {
    let mut found = Vec::new();
    for var in ["ProgramData", "APPDATA"] {
        if let Some(base) = std::env::var_os(var) {
            scan_lnks(&Path::new(&base).join(r"Microsoft\Windows\Start Menu\Programs"), &mut found, 0);
        }
    }
    merge_apps(found, scan_store_apps())
}

/// Rescans the Start Menu; returns how many shortcuts were found.
#[tauri::command(async)]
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
    // open_path checks the file exists, which a shell:AppsFolder target never does; open_url passes it to the shell as is
    let opened = match path.to_str().filter(|p| p.starts_with(r"shell:AppsFolder\")) {
        Some(target) => tauri_plugin_opener::open_url(target, None::<&str>),
        None => tauri_plugin_opener::open_path(&path, None::<&str>),
    };
    opened.map_err(|e| format!("Couldn't start {label}: {e}"))?;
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
#[tauri::command(async)]
pub fn run_tool(tool: String, args: Value) -> Result<String, String> {
    match tool.as_str() {
        "play" => {
            let (object, query, platform) = platform_args(&args, &["url", "uri", "name"])?;
            optional_string(object, "name", MAX_QUERY)?; // display only: the bar shows it
            // the engine's lookups send the found video (YouTube) or track/playlist (Spotify);
            // anything else is built here from the list
            let url = match (optional_string(object, "url", 4000)?, optional_string(object, "uri", 100)?) {
                (Some(url), None) if platform.eq_ignore_ascii_case("youtube") => check_youtube_url(&url)?,
                (None, Some(uri)) if platform.eq_ignore_ascii_case("spotify") => spotify_target(&uri, spotify_installed())?,
                (None, None) => platform_link(&platform, "play", &query, None, spotify_installed())?,
                _ => return Err("`url` is only for YouTube and `uri` only for Spotify".to_string()),
            };
            open_url(&url)?;
            Ok(format!("Opened {}", label(&platform)))
        }
        "open_website" => {
            let url = check_url(&one_string(&args, "url", 2000)?)?;
            open_url(&url)?;
            Ok(format!("Opened {url}"))
        }
        "search" => {
            let (object, query, platform) = platform_args(&args, &["to"])?;
            let to = optional_string(object, "to", 5)?;
            open_url(&platform_link(&platform, "search", &query, to.as_deref(), false)?)?;
            Ok(format!("Searching {} for {query}", label(&platform)))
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
        "find_file" => find_file(&one_string(&args, "query", MAX_QUERY)?),
        "arrange_windows" => arrange_windows(&args),
        "close_app" => close_app(&args),
        "claude_code" => {
            confirmed_targets("claude_code", &args)?; // only the session the confirm row showed, once
            crate::start_claude(&args)
        }
        _ => Err(format!("Unknown tool `{tool}`")),
    }
}

// ---- find_file ----
//
// File search is a bounded walk of the owner's known folders, not the Windows Search index: the walk needs no
// COM/OLE DB setup, has no query language to escape (the query is untrusted), and 2 s is plenty for personal
// folders. It goes breadth first so shallow files win when time runs out.
// shortcut: depth- and 2 s-limited walk can miss deep files in huge folders; use the Windows Search index if that hurts.

const MAX_RESULTS: usize = 8;
const MAX_SEARCH_DEPTH: usize = 5;
const SEARCH_BUDGET: std::time::Duration = std::time::Duration::from_secs(2);
const SEARCH_FOLDERS: [&str; 6] = ["desktop", "documents", "downloads", "pictures", "music", "videos"];
/// Files that can run code (or lead to code): find_file is a harmless tool, so these are shown in Explorer, never started.
const REVEAL_ONLY: &[&str] = &[
    "exe", "com", "bat", "cmd", "ps1", "psm1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "msi", "msp", "scr", "lnk", "url", "hta", "cpl", "reg", "jar", "pif", "scf", "msc", "appref-ms",
    "application", "settingcontent-ms", "ws", "wsc", "inf", "diagcab", "library-ms", "search-ms", "psd1", "ps1xml", "psc1", "msh", "msh1", "msh2", "mshxml", "msh1xml", "msh2xml", "gadget", "xll",
];

/// The paths of the last `find_file`; `open_found` opens only these.
static FOUND: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());

struct Entry {
    name: String,
    path: PathBuf,
    is_dir: bool,
}

/// Plain directory listing. `file_type` does not follow links, so symlinks and junctions are neither dirs nor files here.
fn list_dir(dir: &Path) -> Vec<Entry> {
    let Ok(entries) = std::fs::read_dir(dir) else { return Vec::new() };
    entries
        .flatten()
        .filter_map(|e| {
            let kind = e.file_type().ok()?;
            (kind.is_dir() || kind.is_file()).then_some(())?;
            Some(Entry { name: e.file_name().into_string().ok()?, path: e.path(), is_dir: kind.is_dir() })
        })
        .collect()
}

/// A name or path with a control character (tab, newline) would break the `name\tpath` line format.
fn fits_line_format(entry: &Entry) -> bool {
    !entry.name.chars().any(char::is_control) && !entry.path.to_string_lossy().chars().any(char::is_control)
}

/// Files whose name contains every word of `query` (plain substrings, no wildcards), at most `MAX_RESULTS`.
fn search(query: &str, roots: &[PathBuf], budget: std::time::Duration, list: impl Fn(&Path) -> Vec<Entry>) -> Vec<(String, PathBuf)> {
    let words: Vec<String> = query.split_whitespace().map(str::to_lowercase).collect();
    let mut hits = Vec::new();
    if words.is_empty() {
        return hits;
    }
    let deadline = std::time::Instant::now() + budget;
    let mut queue: std::collections::VecDeque<(PathBuf, usize)> = roots.iter().cloned().map(|r| (r, 0)).collect();
    while let Some((dir, depth)) = queue.pop_front() {
        if std::time::Instant::now() >= deadline {
            break;
        }
        for entry in list(&dir) {
            if std::time::Instant::now() >= deadline {
                return hits;
            }
            if entry.is_dir {
                if depth < MAX_SEARCH_DEPTH {
                    queue.push_back((entry.path, depth + 1));
                }
                continue;
            }
            let lower = entry.name.to_lowercase();
            if fits_line_format(&entry) && words.iter().all(|w| lower.contains(w)) {
                hits.push((entry.name, entry.path));
                if hits.len() == MAX_RESULTS {
                    return hits;
                }
            }
        }
    }
    hits
}

fn find_file(query: &str) -> Result<String, String> {
    let roots: Vec<PathBuf> = SEARCH_FOLDERS.iter().filter_map(|n| known_folder(n)).collect();
    let hits = search(query, &roots, SEARCH_BUDGET, list_dir);
    let lines = hits.iter().map(|(name, path)| format!("{name}\t{}", path.display())).collect::<Vec<_>>().join("\n");
    *FOUND.lock().expect("found lock") = hits.into_iter().map(|(_, p)| p).collect();
    if lines.is_empty() {
        Err(format!("No file matching `{query}` in your Desktop, Documents, Downloads, Pictures, Music or Videos"))
    } else {
        Ok(lines)
    }
}

fn must_reveal(path: &Path) -> bool {
    // Win32 drops trailing dots and spaces, so "x.exe." and "x.exe " are still x.exe: look past them
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("").trim_end_matches(['.', ' ']);
    name.rsplit_once('.').is_some_and(|(_, ext)| REVEAL_ONLY.contains(&ext.to_lowercase().as_str()))
}

fn pick_found(found: &[PathBuf], index: usize) -> Result<PathBuf, String> {
    found.get(index).cloned().ok_or_else(|| "That result is no longer available; search again".to_string())
}

/// Opens one result of the last `find_file`. Programs, scripts and shortcuts are shown in Explorer instead.
#[tauri::command(async)]
pub fn open_found(index: usize) -> Result<(), String> {
    let path = pick_found(&FOUND.lock().expect("found lock"), index)?;
    if !path.is_file() {
        return Err("That file is gone; search again".to_string());
    }
    if must_reveal(&path) {
        tauri_plugin_opener::reveal_item_in_dir(&path).map_err(|e| format!("Couldn't show the file: {e}"))
    } else {
        tauri_plugin_opener::open_path(&path, None::<&str>).map_err(|e| format!("Couldn't open the file: {e}"))
    }
}

// ---- windows: arrange and close ----

#[derive(Clone, Debug)]
struct Win {
    hwnd: isize,
    pid: u32,
    exe: String,
    title: String,
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Rect {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
}

#[derive(Debug, PartialEq)]
enum Arrange {
    Pair(String, String),
    MinimiseAll,
}

/// Indexes of the windows `query` names: the shortcut's exe, else an exe called `<query>.exe`, else (3+ characters)
/// a title containing it. The query is only ever compared as text.
fn match_windows(query: &str, shortcut_exe: Option<&str>, wins: &[Win]) -> Vec<usize> {
    let q = query.trim().to_lowercase();
    if q.is_empty() {
        return Vec::new();
    }
    let by = |keep: &dyn Fn(&Win) -> bool| -> Vec<usize> { (0..wins.len()).filter(|&i| keep(&wins[i])).collect() };
    if let Some(exe) = shortcut_exe {
        let hits = by(&|w| w.exe.eq_ignore_ascii_case(exe));
        if !hits.is_empty() {
            return hits;
        }
    }
    let hits = by(&|w| Path::new(&w.exe).file_stem().is_some_and(|s| s.to_string_lossy().to_lowercase() == q));
    if !hits.is_empty() || q.chars().count() < 3 {
        return hits;
    }
    by(&|w| w.title.to_lowercase().contains(&q))
}

/// Left and right halves of a monitor work area; an odd width gives the extra pixel to the right half.
fn halves(work: Rect) -> (Rect, Rect) {
    let left_w = work.w / 2;
    (Rect { w: left_w, ..work }, Rect { x: work.x + left_w, w: work.w - left_w, ..work })
}

fn parse_arrange(args: &Value) -> Result<Arrange, String> {
    let object = args.as_object().ok_or("Arguments must be an object")?;
    if object.contains_key("minimise_all") {
        return if object.len() == 1 && object["minimise_all"] == Value::Bool(true) {
            Ok(Arrange::MinimiseAll)
        } else {
            Err("`minimise_all` stands alone and must be true".to_string())
        };
    }
    if object.len() != 2 || !object.contains_key("left") || !object.contains_key("right") {
        return Err("Give `left` and `right` app names, or `minimise_all`".to_string());
    }
    let side = |key: &str| one_string(&serde_json::json!({ key: object[key].clone() }), key, MAX_NAME);
    Ok(Arrange::Pair(side("left")?, side("right")?))
}

/// The first (topmost) window of each named app; the two must be different windows.
fn pick_pair(left: &str, right: &str, wins: &[Win]) -> Result<(usize, usize), String> {
    let first = |name: &str| {
        match_windows(name, shortcut_exe_for(name).as_deref(), wins).first().copied().ok_or_else(|| format!("No open window for `{name}`"))
    };
    let pair = (first(left)?, first(right)?);
    if pair.0 == pair.1 {
        Err("Left and right are the same window".to_string())
    } else {
        Ok(pair)
    }
}

/// Sends the close request to each window through `send`. Nothing here can kill a process.
fn close_windows(wins: &[&Win], send: &mut impl FnMut(isize) -> Result<(), String>) -> Result<String, String> {
    if wins.is_empty() {
        return Err("No open window matches".to_string());
    }
    for w in wins {
        send(w.hwnd).map_err(|e| format!("Couldn't ask `{}` to close: {e}", w.title))?;
    }
    Ok(format!("Asked to close: {}", titles(wins.iter().copied())))
}

fn titles<'a>(wins: impl Iterator<Item = &'a Win>) -> String {
    wins.map(|w| format!("{} ({})", w.title, w.exe)).collect::<Vec<_>>().join("; ")
}

/// The exe file name (lowercase) a Start Menu shortcut named like `name` points at, if exactly one matches.
fn shortcut_exe_for(name: &str) -> Option<String> {
    if APPS.lock().expect("apps lock").is_empty() {
        refresh_apps();
    }
    let lnk = {
        let apps = APPS.lock().expect("apps lock");
        let names: Vec<String> = apps.iter().map(|(n, _)| n.clone()).collect();
        apps[match_app(name, &names).ok()?].1.clone()
    };
    shortcut_target_exe(&lnk)
}

fn shortcut_target_exe(lnk: &Path) -> Option<String> {
    use std::os::windows::ffi::OsStrExt;
    use windows::core::{Interface, PCWSTR};
    use windows::Win32::Storage::FileSystem::WIN32_FIND_DATAW;
    use windows::Win32::System::Com::*;
    use windows::Win32::UI::Shell::{IShellLinkW, ShellLink};
    // SAFETY: plain COM calls on interfaces we create here; every buffer outlives its call, and COM is
    // un-initialised only if this call initialised it.
    unsafe {
        let started = CoInitializeEx(None, COINIT_APARTMENTTHREADED).is_ok();
        let target = (|| {
            let link: IShellLinkW = CoCreateInstance(&ShellLink, None, CLSCTX_INPROC_SERVER).ok()?;
            let file: IPersistFile = link.cast().ok()?;
            let wide: Vec<u16> = lnk.as_os_str().encode_wide().chain(Some(0)).collect();
            file.Load(PCWSTR(wide.as_ptr()), STGM_READ).ok()?;
            let mut buf = [0u16; 1024];
            let mut data = WIN32_FIND_DATAW::default();
            link.GetPath(&mut buf, &mut data, 0).ok()?;
            let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
            Some(String::from_utf16_lossy(&buf[..len]))
        })();
        if started {
            CoUninitialize();
        }
        let name = Path::new(&target?).file_name()?.to_string_lossy().to_lowercase();
        name.ends_with(".exe").then_some(name)
    }
}

/// Shell, desktop and taskbar windows: closing or moving these would break the desktop, not an app.
fn is_shell_class(class: &str) -> bool {
    matches!(class, "Shell_TrayWnd" | "Shell_SecondaryTrayWnd" | "Progman" | "WorkerW")
}

fn hwnd_of(h: isize) -> windows::Win32::Foundation::HWND {
    windows::Win32::Foundation::HWND(h as *mut core::ffi::c_void)
}

fn exe_of_process(pid: u32) -> Option<String> {
    use windows::core::PWSTR;
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Threading::*;
    // SAFETY: the handle is closed once; the buffer and length passed match.
    unsafe {
        // fails for processes we may not inspect (other users, protected): those windows are left alone
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        let mut buf = [0u16; 1024];
        let mut len = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(handle, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut len).is_ok();
        let _ = CloseHandle(handle);
        if !ok {
            return None;
        }
        Path::new(&String::from_utf16_lossy(&buf[..len as usize])).file_name().map(|n| n.to_string_lossy().into_owned())
    }
}

/// Visible, titled, top-level windows of other apps run by this user, topmost first. Our own windows and the
/// shell are never listed, so they can never be closed, moved or minimised.
fn list_windows() -> Vec<Win> {
    use windows::core::BOOL;
    use windows::Win32::Foundation::{HWND, LPARAM};
    use windows::Win32::UI::WindowsAndMessaging::*;
    unsafe extern "system" fn each(hwnd: HWND, out: LPARAM) -> BOOL {
        // SAFETY: `out` is the pointer to the Vec passed below, alive for the whole EnumWindows call.
        let out = unsafe { &mut *(out.0 as *mut Vec<Win>) };
        if let Some(w) = unsafe { describe(hwnd) } {
            out.push(w);
        }
        true.into()
    }
    unsafe fn describe(hwnd: HWND) -> Option<Win> {
        unsafe {
            if !IsWindowVisible(hwnd).as_bool() || GetWindow(hwnd, GW_OWNER).is_ok_and(|o| !o.0.is_null()) {
                return None;
            }
            if GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32 & WS_EX_TOOLWINDOW.0 != 0 {
                return None;
            }
            let mut text = vec![0u16; GetWindowTextLengthW(hwnd).max(0) as usize + 1];
            let len = GetWindowTextW(hwnd, &mut text).max(0) as usize;
            let title = String::from_utf16_lossy(&text[..len]);
            let mut class = [0u16; 256];
            let class_len = GetClassNameW(hwnd, &mut class).max(0) as usize;
            if title.trim().is_empty() || is_shell_class(&String::from_utf16_lossy(&class[..class_len])) {
                return None;
            }
            let mut pid = 0u32;
            GetWindowThreadProcessId(hwnd, Some(&mut pid));
            if pid == std::process::id() {
                return None;
            }
            Some(Win { hwnd: hwnd.0 as isize, pid, exe: exe_of_process(pid)?, title })
        }
    }
    let mut out: Vec<Win> = Vec::new();
    // SAFETY: the callback only touches the Vec behind the pointer, which outlives the call.
    unsafe {
        let _ = EnumWindows(Some(each), LPARAM(&mut out as *mut Vec<Win> as isize));
    }
    out
}

fn post_close(hwnd: isize) -> Result<(), String> {
    use windows::Win32::Foundation::{LPARAM, WPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{PostMessageW, WM_CLOSE};
    // SAFETY: posting a message to a window handle is safe even if the window has since gone.
    unsafe { PostMessageW(Some(hwnd_of(hwnd)), WM_CLOSE, WPARAM(0), LPARAM(0)) }.map_err(|e| e.to_string())
}

fn work_area_of(hwnd: isize) -> Result<Rect, String> {
    use windows::Win32::Graphics::Gdi::*;
    let mut info = MONITORINFO { cbSize: std::mem::size_of::<MONITORINFO>() as u32, ..Default::default() };
    // SAFETY: `info` is a valid MONITORINFO with cbSize set.
    let ok = unsafe { GetMonitorInfoW(MonitorFromWindow(hwnd_of(hwnd), MONITOR_DEFAULTTONEAREST), &mut info) }.as_bool();
    let r = info.rcWork;
    if ok {
        Ok(Rect { x: r.left, y: r.top, w: r.right - r.left, h: r.bottom - r.top })
    } else {
        Err("Couldn't read the screen size".to_string())
    }
}

fn place(hwnd: isize, r: Rect) -> Result<(), String> {
    use windows::Win32::UI::WindowsAndMessaging::*;
    // SAFETY: plain window calls on a handle that may have gone; failures come back as errors.
    unsafe {
        let _ = ShowWindow(hwnd_of(hwnd), SW_RESTORE);
        MoveWindow(hwnd_of(hwnd), r.x, r.y, r.w, r.h, true).map_err(|e| e.to_string())
    }
}

fn minimise(hwnd: isize) {
    use windows::Win32::UI::WindowsAndMessaging::*;
    // SAFETY: plain window call; a gone window just makes it a no-op.
    unsafe {
        let _ = ShowWindow(hwnd_of(hwnd), SW_MINIMIZE);
    }
}

/// The windows a change tool will act on, decided at preview time (what the confirm row shows) and nowhere else.
/// Close: every match. Arrange pair: [left, right]. Minimise all: every listed window.
fn resolve_targets(tool: &str, args: &Value, wins: &[Win]) -> Result<Vec<Win>, String> {
    match tool {
        "close_app" => {
            let name = one_string(args, "name", MAX_NAME)?;
            let hits = match_windows(&name, shortcut_exe_for(&name).as_deref(), wins);
            if hits.is_empty() {
                return Err("No open window matches".to_string());
            }
            Ok(hits.into_iter().map(|i| wins[i].clone()).collect())
        }
        "arrange_windows" => match parse_arrange(args)? {
            Arrange::MinimiseAll if wins.is_empty() => Err("No open windows".to_string()),
            Arrange::MinimiseAll => Ok(wins.to_vec()),
            Arrange::Pair(left, right) => {
                let (l, r) = pick_pair(&left, &right, wins)?;
                Ok(vec![wins[l].clone(), wins[r].clone()])
            }
        },
        "claude_code" => crate::describe_claude(args).map(|_| Vec::new()), // no windows: folder and prompt
        _ => Err("Nothing to preview".to_string()),
    }
}

/// The previewed set, with the tool+args it was made for and when.
type Preview = Mutex<Option<(String, std::time::Instant, Vec<Win>)>>;
static PREVIEW: Preview = Mutex::new(None);
const PREVIEW_TTL: std::time::Duration = std::time::Duration::from_secs(60);

fn preview_key(tool: &str, args: &Value) -> String {
    format!("{tool}
{args}")
}

/// Takes the stored preview for exactly this tool+args (one confirm allows one run), no older than a minute, and
/// checks each previewed window is still the same one: same handle, process id and exe. Titles are not compared:
/// they change all the time (songs, tabs) while the window stays the same.
fn take_preview(store: &Preview, key: &str, fresh: &[Win], now: std::time::Instant) -> Result<Vec<Win>, String> {
    let (stored_key, at, set) = store.lock().expect("preview lock").take().ok_or("Nothing was confirmed; ask again")?;
    if stored_key != key {
        return Err("This is not what was confirmed; ask again".to_string());
    }
    if now.saturating_duration_since(at) > PREVIEW_TTL {
        return Err("The confirmation expired; ask again".to_string());
    }
    if set.iter().any(|w| !fresh.iter().any(|f| f.hwnd == w.hwnd && f.pid == w.pid && f.exe == w.exe)) {
        return Err("The windows changed since you confirmed; ask again".to_string());
    }
    Ok(set)
}

/// Disarms any earlier preview first, so a failed preview can never leave an older confirm usable.
fn preview_into(store: &Preview, tool: &str, args: &Value, wins: &[Win], now: std::time::Instant) -> Result<String, String> {
    *store.lock().expect("preview lock") = None;
    let set = resolve_targets(tool, args, wins)?;
    let shown = if tool == "claude_code" { crate::describe_claude(args)? } else { titles(set.iter()) };
    *store.lock().expect("preview lock") = Some((preview_key(tool, args), now, set));
    Ok(shown)
}

fn confirmed_targets(tool: &str, args: &Value) -> Result<Vec<Win>, String> {
    take_preview(&PREVIEW, &preview_key(tool, args), &list_windows(), std::time::Instant::now())
}

fn close_app(args: &Value) -> Result<String, String> {
    let set = confirmed_targets("close_app", args)?;
    close_windows(&set.iter().collect::<Vec<_>>(), &mut post_close)
}

fn arrange_windows(args: &Value) -> Result<String, String> {
    let arrange = parse_arrange(args)?;
    let set = confirmed_targets("arrange_windows", args)?;
    match arrange {
        Arrange::MinimiseAll => {
            set.iter().for_each(|w| minimise(w.hwnd));
            Ok(format!("Minimised: {}", titles(set.iter())))
        }
        Arrange::Pair(..) => {
            let (left_rect, right_rect) = halves(work_area_of(set[0].hwnd)?);
            place(set[0].hwnd, left_rect)?;
            place(set[1].hwnd, right_rect)?;
            Ok(format!("Left: {}; right: {}", set[0].title, set[1].title))
        }
    }
}

/// What a change tool will touch: lists the windows and remembers exactly that set. The change tool then acts
/// only on this set, so the confirm row and the action cannot differ.
#[tauri::command(async)]
pub fn preview_tool(tool: String, args: Value) -> Result<String, String> {
    preview_into(&PREVIEW, &tool, &args, &list_windows(), std::time::Instant::now())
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
        assert_eq!(platform_link("google", "search", "Để Ai Cần & x", None, false).unwrap(), "https://www.google.com/search?q=%C4%90%E1%BB%83%20Ai%20C%E1%BA%A7n%20%26%20x");
    }

    #[test]
    fn platform_links_match_the_spec() {
        let link = |name, kind, q, to| platform_link(name, kind, q, to, false).unwrap();
        assert_eq!(link("youtube", "play", "lo fi", None), "https://www.youtube.com/results?search_query=lo%20fi");
        assert_eq!(link("youtube", "search", "lo fi", None), "https://www.youtube.com/results?search_query=lo%20fi");
        assert_eq!(link("spotify", "play", "Skyfall Adele", None), "https://open.spotify.com/search/Skyfall%20Adele");
        assert_eq!(link("maps", "search", "chợ Bến Thành", None), "https://www.google.com/maps/search/?api=1&query=ch%E1%BB%A3%20B%E1%BA%BFn%20Th%C3%A0nh");
        assert_eq!(link("translate", "search", "hello", Some("vi")), "https://translate.google.com/?sl=auto&tl=vi&text=hello&op=translate");
        assert_eq!(link("translate", "search", "hello", None), "https://translate.google.com/?sl=auto&tl=en&text=hello&op=translate");
        assert_eq!(link("shopee", "search", "áo", None), "https://shopee.vn/search?keyword=%C3%A1o");
        assert_eq!(link("wikipedia", "search", "Ada/Lovelace", None), "https://en.wikipedia.org/w/index.php?search=Ada%2FLovelace");
        assert_eq!(link("github", "search", "tauri", None), "https://github.com/search?q=tauri");
    }

    #[test]
    fn spotify_app_link_only_when_installed() {
        assert_eq!(platform_link("spotify", "play", "Skyfall", None, true).unwrap(), "spotify:search:Skyfall");
        assert_eq!(platform_link("spotify", "play", "Skyfall", None, false).unwrap(), "https://open.spotify.com/search/Skyfall");
        assert_eq!(platform_link("youtube", "play", "x", None, true).unwrap(), "https://www.youtube.com/results?search_query=x");
    }

    #[test]
    fn platform_refusals() {
        let unknown = platform_link("tiktok", "play", "x", None, false).unwrap_err();
        assert!(unknown.contains("youtube, spotify"), "{unknown}");
        assert!(platform_link("maps", "play", "x", None, false).is_err());
        assert!(platform_link("spotify", "search", "x", None, false).is_err());
        for bad in ["xx-yy", "english", "e", "en-us", "en&x=1"] {
            assert!(platform_link("translate", "search", "x", Some(bad), false).is_err(), "{bad}");
        }
        assert!(platform_link("translate", "search", "x", Some("pt-BR"), false).is_ok());
    }

    #[test]
    fn every_platform_web_link_passes_the_url_check() {
        let names: Vec<String> = platforms().iter().map(|p| p.name.clone()).collect();
        assert_eq!(names, ["youtube", "spotify", "google", "maps", "translate", "shopee", "wikipedia", "github"], "same list as the engine");
        for p in platforms() {
            let kind = p.kinds[0].as_str();
            let link = platform_link(&p.name, kind, "a b&c/ợ", None, false).unwrap();
            assert_eq!(check_url(&link).unwrap(), link, "{}", p.name);
        }
    }

    #[test]
    fn spotify_check_fills_an_empty_app_list() {
        // on a fresh start nothing has scanned the Start Menu yet; every Windows install has some shortcuts
        APPS.lock().unwrap().clear();
        spotify_installed();
        assert!(!APPS.lock().unwrap().is_empty());
    }

    #[test]
    fn spotify_uris_open_in_the_app_or_on_the_web() {
        let track = format!("spotify:track:{}", "A".repeat(22));
        let playlist = format!("spotify:playlist:{}", "B".repeat(22));
        assert_eq!(spotify_target(&track, true).unwrap(), track);
        assert_eq!(spotify_target(&track, false).unwrap(), format!("https://open.spotify.com/track/{}", "A".repeat(22)));
        assert_eq!(spotify_target(&playlist, false).unwrap(), format!("https://open.spotify.com/playlist/{}", "B".repeat(22)));
        for bad in [format!("spotify:artist:{}", "A".repeat(22)), format!("spotify:track:{}", "A".repeat(21)),
                    "https://open.spotify.com/track/x".to_string(), format!("spotify:track:{}!", "A".repeat(21))] {
            assert!(spotify_target(&bad, true).is_err(), "{bad}");
        }
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "youtube", "uri": track})).is_err());
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "spotify", "uri": "spotify:artist:x"})).is_err());
    }

    #[test]
    fn play_and_search_check_their_args() {
        assert_eq!(run_tool("play_youtube".into(), json!({"query": "x"})).unwrap_err(), "Unknown tool `play_youtube`");
        assert_eq!(run_tool("web_search".into(), json!({"query": "x"})).unwrap_err(), "Unknown tool `web_search`");
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "spotify", "url": "https://www.youtube.com/x"})).is_err());
        assert!(run_tool("search".into(), json!({"query": "x", "platform": "google", "url": "https://evil.com/"})).is_err());
        assert!(run_tool("search".into(), json!({"query": "", "platform": "google"})).is_err());
        assert!(run_tool("search".into(), json!({"query": "x".repeat(201), "platform": "google"})).is_err());
        assert!(run_tool("search".into(), json!({"query": "x", "platform": "maps", "to": 5})).is_err());
        assert!(run_tool("play".into(), json!({"query": "x"})).is_err(), "platform is required");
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
    fn store_apps_join_the_list_by_their_app_id_only() {
        let (name, path) = store_app("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App").unwrap();
        assert_eq!((name.as_str(), path), ("Notepad", PathBuf::from(r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App")));
        // desktop apps in the Apps folder are paths, not app ids: those come from shortcuts instead
        assert!(store_app("Notepad++", r"{6D809377-6AF0-444B-8957-A3773F02200E}\Notepad++\notepad++.exe").is_none());
        assert!(store_app("Bad", "a!b!c").is_none());
        assert!(store_app("Bad", "x!y & del z").is_none());
        assert!(store_app("Uninstall Foo", "Foo_123!App").is_none());
        assert!(store_app("", "Foo_123!App").is_none());

        let lnks = vec![("Spotify".to_string(), PathBuf::from(r"C:\s\Spotify.lnk"))];
        let store = vec![store_app("spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify").unwrap(), store_app("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App").unwrap()];
        let merged = merge_apps(lnks, store);
        let names: Vec<&str> = merged.iter().map(|(n, _)| n.as_str()).collect();
        assert_eq!(names, ["Notepad", "Spotify"], "a shortcut wins over a store entry of the same name");
        assert_eq!(merged[1].1, PathBuf::from(r"C:\s\Spotify.lnk"));
    }

    #[test]
    fn youtube_accepts_the_engines_args_shape() {
        // refused by the YouTube check, not by the argument shape
        let bad = run_tool("play".into(), json!({"query": "x", "platform": "youtube", "url": "https://evil.com/"})).unwrap_err();
        assert!(bad.contains("youtube.com"), "{bad}");
        assert!(run_tool("play".into(), json!({"query": 5, "platform": "youtube", "url": "https://www.youtube.com/x"})).is_err());
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "youtube", "url": "https://www.youtube.com/x", "extra": 1})).is_err());
    }

    #[test]
    fn youtube_link_limit_fits_an_engine_search_url() {
        // an emoji query encodes to about 2,400 characters: past the shape check, refused only by the host check
        let long = format!("https://evil.com/{}", "x".repeat(3000));
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "youtube", "url": long})).unwrap_err().contains("youtube.com"));
        let too_long = format!("https://evil.com/{}", "x".repeat(4000));
        assert!(run_tool("play".into(), json!({"query": "x", "platform": "youtube", "url": too_long})).unwrap_err().contains("longer than 4000"));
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
    }

    fn win(hwnd: isize, exe: &str, title: &str) -> Win {
        Win { hwnd, pid: hwnd as u32 * 10, exe: exe.to_string(), title: title.to_string() }
    }

    fn entry(name: &str, dir: bool) -> Entry {
        Entry { name: name.to_string(), path: PathBuf::from(format!(r"C:\r\{name}")), is_dir: dir }
    }

    fn root() -> [PathBuf; 1] {
        [PathBuf::from(r"C:\r")]
    }

    #[test]
    fn search_caps_results_at_eight_and_matches_name_words() {
        let list = |d: &Path| -> Vec<Entry> {
            if d != Path::new(r"C:\r") {
                return Vec::new();
            }
            (0..20).map(|i| entry(&format!("Report Final {i}.pdf"), false)).chain([entry("notes.txt", false), entry("Report Folder", true)]).collect()
        };
        let hits = search("final REPORT", &root(), SEARCH_BUDGET, list);
        assert_eq!(hits.len(), 8);
        assert!(hits.iter().all(|(n, _)| n.to_lowercase().contains("final")));
        assert_eq!(search("notes", &root(), SEARCH_BUDGET, list).len(), 1);
        assert!(search("*.pdf", &root(), SEARCH_BUDGET, list).is_empty(), "no globbing");
        assert!(search("  ", &root(), SEARCH_BUDGET, list).is_empty());
    }

    #[test]
    fn search_skips_names_that_would_break_the_line_format() {
        let list = |_: &Path| vec![entry("a\tb report.txt", false), entry("a\nb report.txt", false), entry("ok report.txt", false)];
        let hits = search("report", &root(), SEARCH_BUDGET, list);
        assert_eq!(hits.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>(), ["ok report.txt"]);
    }

    #[test]
    fn search_stops_at_its_time_budget() {
        let calls = std::cell::Cell::new(0);
        let slow = |_: &Path| {
            calls.set(calls.get() + 1);
            std::thread::sleep(std::time::Duration::from_millis(60));
            vec![entry("sub", true), entry("sub2", true)]
        };
        let start = std::time::Instant::now();
        let hits = search("zzz", &root(), std::time::Duration::from_millis(200), slow);
        assert!(hits.is_empty());
        assert!(start.elapsed() < std::time::Duration::from_millis(600), "took {:?}", start.elapsed());
        assert!(calls.get() < 10, "kept walking: {}", calls.get());
    }

    #[test]
    fn open_found_takes_only_stored_indexes() {
        let stored = vec![PathBuf::from(r"C:\a.txt")];
        assert_eq!(pick_found(&stored, 0).unwrap(), PathBuf::from(r"C:\a.txt"));
        assert!(pick_found(&stored, 9).is_err());
        assert!(pick_found(&[], 0).is_err());
    }

    #[test]
    fn runnable_files_are_revealed_not_opened() {
        for ext in ["exe", "com", "bat", "cmd", "ps1", "psm1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "msi", "msp", "scr", "lnk", "url", "hta", "cpl", "reg", "jar", "EXE", "Lnk"] {
            assert!(must_reveal(Path::new(&format!(r"C:\x\f.{ext}"))), "{ext}");
        }
        for tricky in ["f.exe.", "f.exe ", "f.exe. .", "f.pdf.exe", "F.EXE", "invoice.pdf.pif", "a.search-ms", "a.appref-ms", "a.xll"] {
            assert!(must_reveal(Path::new(&format!(r"C:\x\{tricky}"))), "{tricky}");
        }
        for ok in [r"C:\x\f.pdf", r"C:\x\f.txt", r"C:\x\noext", r"C:\x\f.exe.txt", r"C:\x\f.pdf.", r"C:\x\exe"] {
            assert!(!must_reveal(Path::new(ok)), "{ok}");
        }
    }

    #[test]
    fn windows_match_by_exe_then_title() {
        let wins = [win(1, "chrome.exe", "Spotify - Web Player"), win(2, "Spotify.exe", "Don't Stop Me Now - Queen"), win(3, "Code.exe", "tools.rs - Visual Studio Code")];
        assert_eq!(match_windows("spotify", Some("spotify.exe"), &wins), [1], "song title still matches by exe");
        assert_eq!(match_windows("spotify", None, &wins), [1], "exe stem equals the name");
        assert_eq!(match_windows("visual studio", None, &wins), [2], "title fallback");
        assert!(match_windows("sp", None, &wins).is_empty(), "title fallback needs 3+ characters");
        for bad in ["notepad & del x", "`rm -rf`", "  ", ""] {
            assert!(match_windows(bad, None, &wins).is_empty(), "{bad}");
        }
    }

    #[test]
    fn halves_split_a_work_area() {
        let (l, r) = halves(Rect { x: 0, y: 0, w: 1920, h: 1040 });
        assert_eq!((l, r), (Rect { x: 0, y: 0, w: 960, h: 1040 }, Rect { x: 960, y: 0, w: 960, h: 1040 }));
        let (l, r) = halves(Rect { x: -1921, y: 10, w: 1921, h: 1000 });
        assert_eq!((l.x, l.w, r.x, r.w), (-1921, 960, -961, 961), "odd width loses no pixel, negative origin ok");
    }

    #[test]
    fn arrange_args_are_left_right_or_minimise_all() {
        assert_eq!(parse_arrange(&json!({"left": "Code", "right": " Spotify "})).unwrap(), Arrange::Pair("Code".into(), "Spotify".into()));
        assert_eq!(parse_arrange(&json!({"minimise_all": true})).unwrap(), Arrange::MinimiseAll);
        for bad in [json!({"minimise_all": false}), json!({"minimise_all": true, "left": "a"}), json!({"left": "a"}), json!({"left": "a", "right": "b", "x": 1}), json!({"left": 1, "right": "b"}), json!({"left": "", "right": "b"}), json!("x")] {
            assert!(parse_arrange(&bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn pair_needs_two_different_windows() {
        let wins = [win(1, "Code.exe", "a - Visual Studio Code"), win(2, "Spotify.exe", "song"), win(3, "Code.exe", "b")];
        assert_eq!(pick_pair("code", "spotify", &wins).unwrap(), (0, 1), "first window of each app");
        assert!(pick_pair("code", "code", &wins).is_err());
        assert!(pick_pair("code", "nothing", &wins).unwrap_err().contains("nothing"));
    }

    #[test]
    fn close_posts_to_each_window_and_lists_titles() {
        let wins = [win(1, "a.exe", "One"), win(2, "a.exe", "Two")];
        let all: Vec<&Win> = wins.iter().collect();
        let mut sent = Vec::new();
        let said = close_windows(&all, &mut |h| { sent.push(h); Ok(()) }).unwrap();
        assert_eq!(sent, [1, 2]);
        assert!(said.contains("One") && said.contains("Two"), "{said}");
        assert!(close_windows(&[], &mut |_| Ok(())).is_err(), "nothing matched is an error");
        assert!(close_windows(&all, &mut |_| Err("no".into())).is_err());
    }

    #[test]
    fn search_checks_the_deadline_inside_a_folder() {
        let slow_big = |_: &Path| {
            std::thread::sleep(std::time::Duration::from_millis(100));
            (0..20).map(|i| entry(&format!("hit {i}.txt"), false)).collect::<Vec<_>>()
        };
        assert!(search("hit", &root(), std::time::Duration::from_millis(50), slow_big).is_empty());
    }

    #[test]
    fn a_change_acts_only_on_what_was_previewed() {
        let wins = [win(1, "Spotify.exe", "song"), win(2, "Code.exe", "a - Visual Studio Code")];
        let args = json!({"name": "spotify"});
        let key = preview_key("close_app", &args);
        let store: Preview = Mutex::new(None);
        let now = std::time::Instant::now();
        let arm = || {
            preview_into(&store, "close_app", &args, &wins, now).unwrap();
        };

        arm();
        let acted = take_preview(&store, &key, &wins, now).unwrap();
        assert_eq!(acted.iter().map(|w| w.hwnd).collect::<Vec<_>>(), [1], "action == preview");
        assert!(take_preview(&store, &key, &wins, now).unwrap_err().contains("confirmed"), "one confirm, one run");

        arm();
        let renamed = [win(1, "Spotify.exe", "another song"), wins[1].clone()];
        assert!(take_preview(&store, &key, &renamed, now).is_ok(), "a renamed window is still the same window");
        arm();
        let other_pid = [Win { pid: 999, ..wins[0].clone() }];
        assert!(take_preview(&store, &key, &other_pid, now).unwrap_err().contains("changed"), "same handle, different process");
        arm();
        let other_exe = [win(1, "notepad.exe", "song")];
        assert!(take_preview(&store, &key, &other_exe, now).unwrap_err().contains("changed"), "same handle, different exe");
        arm();
        assert!(take_preview(&store, &key, &wins[1..], now).is_err(), "window gone");
        arm();
        assert!(take_preview(&store, &preview_key("close_app", &json!({"name": "code"})), &wins, now).is_err(), "other args");
    }

    #[test]
    fn a_failed_preview_disarms_the_old_one() {
        let wins = [win(1, "Spotify.exe", "song")];
        let (a, b) = (json!({"name": "spotify"}), json!({"name": "nothing open"}));
        let store: Preview = Mutex::new(None);
        let now = std::time::Instant::now();
        preview_into(&store, "close_app", &a, &wins, now).unwrap();
        assert!(preview_into(&store, "close_app", &b, &wins, now).is_err());
        assert!(take_preview(&store, &preview_key("close_app", &a), &wins, now).is_err());
    }

    #[test]
    fn a_preview_expires_after_a_minute() {
        let wins = [win(1, "Spotify.exe", "song")];
        let args = json!({"name": "spotify"});
        let key = preview_key("close_app", &args);
        let store: Preview = Mutex::new(None);
        let t0 = std::time::Instant::now();
        preview_into(&store, "close_app", &args, &wins, t0).unwrap();
        assert!(take_preview(&store, &key, &wins, t0 + std::time::Duration::from_secs(59)).is_ok());
        preview_into(&store, "close_app", &args, &wins, t0).unwrap();
        assert!(take_preview(&store, &key, &wins, t0 + std::time::Duration::from_secs(61)).unwrap_err().contains("expired"));
    }

    #[test]
    fn minimise_all_previews_every_window() {
        let wins = [win(1, "a.exe", "One"), win(2, "b.exe", "Two")];
        let set = resolve_targets("arrange_windows", &json!({"minimise_all": true}), &wins).unwrap();
        assert_eq!(set.len(), 2);
        assert!(titles(set.iter()).contains("One") && titles(set.iter()).contains("Two"));
        assert!(resolve_targets("arrange_windows", &json!({"minimise_all": true}), &[]).is_err());
        let pair = resolve_targets("arrange_windows", &json!({"left": "a", "right": "b"}), &wins).unwrap();
        assert_eq!(pair.iter().map(|w| w.hwnd).collect::<Vec<_>>(), [1, 2]);
    }
}
