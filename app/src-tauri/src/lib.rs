//! Pocket Assistant's desktop app: a tray icon and the dashboard window, a viewer of the engine on the cloud VM.

mod autostart;
mod claude;
pub mod settings;
pub mod tools;

use serde::Serialize;
use std::path::PathBuf;
use std::sync::Mutex;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use tauri_plugin_window_state::StateFlags;

const TRAY: &str = "tray";
/// Windows' autostart entry passes this: start in the tray with the dashboard hidden.
const AUTOSTART_ARG: &str = "--autostart";
const KEY_SERVICE: &str = "pocket-assistant-app";
const BAR: &str = "bar";
const BAR_MARGIN: i32 = 12;
/// Showing the bar can fire a spurious blur; a blur this soon after showing is ignored.
const BAR_BLUR_GRACE: std::time::Duration = std::time::Duration::from_millis(150);

/// When the bar was last shown.
#[derive(Default)]
struct BarShownAt(Mutex<Option<std::time::Instant>>);

/// Why the hotkey isn't registered (taken by another app, say); None when it is. Settings shows it.
#[derive(Default)]
struct HotkeyError(Mutex<Option<String>>);

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Connection {
    base_url: String,
    key: String,
}

fn settings_file() -> Result<PathBuf, String> {
    settings::app_data(settings::connection_names(cfg!(debug_assertions)).0).ok_or_else(|| "APPDATA is not set".to_string())
}

fn key_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new(KEY_SERVICE, settings::connection_names(cfg!(debug_assertions)).1).map_err(|e| format!("Can't reach Credential Manager: {e}"))
}

fn set_tooltip(app: &AppHandle, text: &str) {
    // Windows keeps 128 UTF-16 units including the terminating NUL
    let tip: String = format!("Pocket Assistant · {text}").chars().take(127).collect();
    let main = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(tray) = main.tray_by_id(TRAY) {
            let _ = tray.set_tooltip(Some(tip));
        }
    });
}

/// The saved address and key, if both are there and the address is still acceptable.
#[tauri::command]
fn load_connection() -> Option<Connection> {
    let address = settings::load_address(&settings_file().ok()?)?;
    let base_url = settings::base_url(&address, cfg!(debug_assertions)).ok()?;
    let key = key_entry().ok()?.inner.get_password().ok()?;
    Some(Connection { base_url, key })
}

/// What the dashboard will connect to for this address, or the reason it can't.
#[tauri::command]
fn check_address(address: String) -> Result<String, String> {
    settings::base_url(&address, cfg!(debug_assertions))
}

/// The laptop's key from M2, best effort.
///
/// shortcut: keyring 4.x builds Windows target names itself ("<user>.<service>"), and an explicit target needs
/// keyring-core, which isn't a direct dependency. So this reads the entry the M2 name most plausibly maps to;
/// any miss or error is None and pairing with a code is the fallback.
#[tauri::command]
fn legacy_key() -> Option<String> {
    keyring::Entry::new("pocket-assistant", "device-key").ok()?.inner.get_password().ok()
}

#[tauri::command]
fn save_connection(address: String, key: String) -> Result<(), String> {
    let address = address.trim().to_lowercase();
    settings::base_url(&address, cfg!(debug_assertions))?;
    key_entry()?.inner.set_password(&key).map_err(|e| format!("Can't save the key to Credential Manager: {e}"))?;
    settings::save_address(&settings_file()?, &address)
}

#[tauri::command]
fn forget_connection(app: AppHandle) -> Result<(), String> {
    forget(&app)
}

fn forget(app: &AppHandle) -> Result<(), String> {
    match key_entry()?.inner.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => {}
        Err(e) => return Err(format!("Can't remove the key from Credential Manager: {e}")),
    }
    settings::forget_address(&settings_file()?)?;
    set_tooltip(app, "Not connected");
    Ok(())
}

/// The dashboard says whether the engine answered; the tray tooltip follows.
#[tauri::command]
fn report_connection(app: AppHandle, online: bool, since: Option<String>) {
    let text = match settings_file().ok().and_then(|file| settings::load_address(&file)) {
        None => "Not connected".to_string(),
        Some(address) if online => format!("Connected to {address}"),
        Some(address) => match since {
            Some(since) => format!("Can't reach {address} since {since}"),
            None => format!("Can't reach {address}"),
        },
    };
    set_tooltip(&app, &text);
}

const KEEP_BACKUPS: usize = 7;

fn backups_dir() -> Result<PathBuf, String> {
    settings::local_data("backups").ok_or_else(|| "LOCALAPPDATA is not set".to_string())
}

/// The date of the newest backup this PC holds, so the dashboard only downloads a newer one.
#[tauri::command]
fn latest_backup_date() -> Option<String> {
    settings::latest_backup_date(&backups_dir().ok()?)
}

/// Keeps one downloaded backup. The body is the raw file; its name comes in the `x-backup-name` header.
/// Written to a temporary name and renamed, so a failure never leaves a half file under a backup name.
#[tauri::command]
fn save_backup(request: tauri::ipc::Request<'_>) -> Result<(), String> {
    let tauri::ipc::InvokeBody::Raw(bytes) = request.body() else { return Err("Expected the backup file's bytes".to_string()) };
    let name = request.headers().get("x-backup-name").and_then(|v| v.to_str().ok()).unwrap_or("");
    if !settings::valid_backup_name(name) {
        return Err("Not a backup file name".to_string());
    }
    let dir = backups_dir()?;
    std::fs::create_dir_all(&dir).map_err(|e| format!("Can't create {}: {e}", dir.display()))?;
    let temp = dir.join(format!("{name}.tmp"));
    let target = dir.join(name);
    let saved = std::fs::write(&temp, bytes).and_then(|()| std::fs::rename(&temp, &target));
    if let Err(e) = saved {
        let _ = std::fs::remove_file(&temp);
        return Err(format!("Can't save {}: {e}", target.display()));
    }
    settings::prune_backups(&dir, KEEP_BACKUPS).map_err(|e| format!("Can't tidy {}: {e}", dir.display()))
}

fn hotkey_file() -> Result<PathBuf, String> {
    settings::app_data(settings::hotkey_file_name(cfg!(debug_assertions))).ok_or_else(|| "APPDATA is not set".to_string())
}

/// The bar goes bottom-right of the work area of the monitor the mouse is on, then shows and takes focus.
fn show_bar(app: &AppHandle) {
    place_and_show_bar(app, true);
}

/// Shows the bar bottom-right; `focus` false for alerts, so typing elsewhere isn't interrupted.
fn place_and_show_bar(app: &AppHandle, focus: bool) {
    let Some(bar) = app.get_webview_window(BAR) else { return };
    let monitor = app
        .cursor_position()
        .ok()
        .and_then(|p| app.monitor_from_point(p.x, p.y).ok().flatten())
        .or_else(|| app.primary_monitor().ok().flatten());
    if let (Some(monitor), Ok(size)) = (monitor, bar.outer_size()) {
        let area = monitor.work_area();
        let (x, y) = settings::bar_position(
            (area.position.x, area.position.y),
            (area.size.width, area.size.height),
            (size.width, size.height),
            BAR_MARGIN,
        );
        let _ = bar.set_position(PhysicalPosition::new(x, y));
    }
    *app.state::<BarShownAt>().0.lock().expect("bar shown lock") = Some(std::time::Instant::now());
    if focus {
        let _ = bar.show();
        let _ = bar.set_focus();
    } else if let Ok(hwnd) = bar.hwnd() {
        // Tauri's show() is ShowWindow(SW_SHOW), which activates the window and takes the keyboard; an alert must
        // not, so it shows without activating.
        use windows::Win32::UI::WindowsAndMessaging::{ShowWindow, SW_SHOWNOACTIVATE};
        // SAFETY: `hwnd` is this app's own live bar window.
        let _ = unsafe { ShowWindow(hwnd, SW_SHOWNOACTIVATE) };
    }
}

fn register_hotkey(app: &AppHandle, combo: &str) -> Result<(), String> {
    let shortcut = settings::parse_hotkey(combo)?;
    app.global_shortcut()
        .on_shortcut(shortcut, |app, _, event| {
            // Released fires too: only the press opens the bar
            if event.state == ShortcutState::Pressed {
                show_bar(app);
            }
        })
        .map_err(|e| format!("Can't use {combo} ({e}). Another app may have it; pick a different combo"))
}

fn note_hotkey(app: &AppHandle, result: &Result<(), String>) {
    *app.state::<HotkeyError>().0.lock().expect("hotkey error lock") = result.as_ref().err().cloned();
}

#[tauri::command]
fn get_hotkey() -> String {
    hotkey_file().map(|file| settings::load_hotkey(&file)).unwrap_or_else(|_| settings::DEFAULT_HOTKEY.to_string())
}

/// The reason the saved hotkey isn't active, if it isn't.
#[tauri::command]
fn hotkey_error(app: AppHandle) -> Option<String> {
    app.state::<HotkeyError>().0.lock().expect("hotkey error lock").clone()
}

/// Switches to `combo` and saves it. If the new one can't be registered the old one stays active and saved.
#[tauri::command]
fn set_hotkey(app: AppHandle, combo: String) -> Result<(), String> {
    let combo = combo.trim().to_string();
    settings::parse_hotkey(&combo)?;
    let file = hotkey_file()?;
    let old = settings::load_hotkey(&file);
    if let Ok(old_shortcut) = settings::parse_hotkey(&old) {
        let _ = app.global_shortcut().unregister(old_shortcut);
    }
    let result = register_hotkey(&app, &combo);
    if let Err(e) = &result {
        // best effort: bring the old one back so the owner isn't left without a hotkey
        let restored = register_hotkey(&app, &old);
        note_hotkey(&app, &restored);
        return Err(e.clone());
    }
    note_hotkey(&app, &result);
    settings::save_hotkey(&file, &combo)
}

fn projects_file() -> Result<PathBuf, String> {
    let name = if cfg!(debug_assertions) { "projects-dev.json" } else { "projects.json" };
    settings::app_data(name).ok_or_else(|| "APPDATA is not set".to_string())
}

fn claude_session_file() -> Result<PathBuf, String> {
    settings::app_data("claude-session.json").ok_or_else(|| "APPDATA is not set".to_string())
}

/// This machine's projects root and its folders; the bar sends only the names to the engine.
#[tauri::command]
fn get_projects() -> claude::ProjectsView {
    match projects_file() {
        Ok(file) => claude::view(&file),
        Err(problem) => claude::ProjectsView { root: None, suggestion: None, projects: Vec::new(), problem: Some(problem) },
    }
}

fn project_list() -> Vec<claude::Project> {
    get_projects().projects
}

fn projects_root() -> Result<PathBuf, String> {
    claude::load_root(&projects_file()?).0.map(PathBuf::from).ok_or_else(|| "Set a projects folder first".to_string())
}

#[tauri::command]
fn set_projects_root(root: String) -> Result<(), String> {
    claude::save_root(&projects_file()?, &root)
}

#[tauri::command]
fn create_project(name: String) -> Result<claude::Project, String> {
    claude::create(&projects_root()?, name.trim())
}

/// Destructive: the page asks for the project's name typed out first; the folder goes to the Recycle Bin.
#[tauri::command]
fn delete_project(name: String) -> Result<(), String> {
    claude::recycle(&claude::delete_target(&projects_root()?, &name)?)
}

/// Starts the confirmed Claude Code session; the laptop stays awake until it ends.
pub(crate) fn start_claude(args: &serde_json::Value) -> Result<String, String> {
    claude::start(args, &project_list(), &claude_session_file()?, refresh_awake)
}

pub(crate) fn describe_claude(args: &serde_json::Value) -> Result<String, String> {
    claude::describe(args, &project_list())
}

/// Awake while remote mode is on or any Claude Code session runs.
fn refresh_awake() {
    keep_awake(get_remote() || claude::RUNNING.load(std::sync::atomic::Ordering::SeqCst) > 0);
}

/// `--hook stop`: Claude Code's Stop hook runs this app briefly to report the reply. Always exits 0 and never
/// waits long, so a report can never hold Claude Code up.
fn run_hook(kind: &str) -> ! {
    if kind == "stop" {
        let mut input = String::new();
        let _ = std::io::Read::read_to_string(&mut std::io::stdin(), &mut input);
        if let (Some((project, message)), Some(conn)) = (claude::hook_report(&input, &project_list()), load_connection()) {
            let _ = claude::post_report(&conn.base_url, &conn.key, &project, &message);
        }
    }
    std::process::exit(0)
}

fn remote_file() -> Result<PathBuf, String> {
    settings::app_data(settings::remote_file_name(cfg!(debug_assertions))).ok_or_else(|| "APPDATA is not set".to_string())
}

/// Keeps Windows from sleeping while remote mode is on or a Claude Code session runs (the screen may still turn
/// off). The flag belongs to the thread that sets it, so one long-lived thread owns it and every caller, on any
/// thread, just sends it on or off.
fn keep_awake(on: bool) {
    static KEEPER: std::sync::OnceLock<std::sync::Mutex<std::sync::mpsc::Sender<bool>>> = std::sync::OnceLock::new();
    let sender = KEEPER.get_or_init(|| {
        let (tx, rx) = std::sync::mpsc::channel::<bool>();
        std::thread::spawn(move || {
            use windows::Win32::System::Power::{SetThreadExecutionState, ES_CONTINUOUS, ES_SYSTEM_REQUIRED};
            for on in rx {
                // SAFETY: a plain flags call with no pointers.
                unsafe { SetThreadExecutionState(if on { ES_CONTINUOUS | ES_SYSTEM_REQUIRED } else { ES_CONTINUOUS }) };
            }
        });
        std::sync::Mutex::new(tx)
    });
    let _ = sender.lock().expect("keep-awake lock").send(on);
}

/// The tray's "Remote mode" tick, kept so a change from Settings shows there too.
struct RemoteItem(CheckMenuItem<tauri::Wry>);

#[tauri::command]
fn get_remote() -> bool {
    remote_file().is_ok_and(|file| settings::load_remote(&file))
}

/// Remote mode, switched on this machine only: saves it, keeps Windows awake while on, ticks the tray, and tells
/// both windows (the bar reports it to the engine). Sync on purpose: keep_awake must run on the main thread.
#[tauri::command]
fn set_remote(app: AppHandle, on: bool) -> Result<(), String> {
    settings::save_remote(&remote_file()?, on)?;
    refresh_awake();
    if let Some(item) = app.try_state::<RemoteItem>() {
        let _ = item.0.set_checked(on);
    }
    let _ = app.emit_to(BAR, "remote-changed", on);
    let _ = app.emit_to("dashboard", "remote-changed", on);
    Ok(())
}

/// Shows the bar for a command that came from Telegram, so every remote action is seen on this machine.
#[tauri::command]
fn reveal_bar(app: AppHandle) {
    show_bar(&app);
}

/// Seconds since the last keyboard or mouse input on this machine (a time only, never what was typed).
#[tauri::command]
fn idle_seconds() -> u32 {
    use windows::Win32::System::SystemInformation::GetTickCount;
    use windows::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
    let mut info = LASTINPUTINFO { cbSize: std::mem::size_of::<LASTINPUTINFO>() as u32, dwTime: 0 };
    // SAFETY: `info` is a valid LASTINPUTINFO with cbSize set, as the call requires.
    if !unsafe { GetLastInputInfo(&mut info) }.as_bool() {
        return u32::MAX;
    }
    // SAFETY: no arguments. Both are 32-bit tick counts, so the wrapping difference survives the 49-day rollover.
    unsafe { GetTickCount() }.wrapping_sub(info.dwTime) / 1000
}

/// An alert from the engine: the bar shows without taking focus.
#[tauri::command]
fn show_bar_quietly(app: AppHandle) {
    place_and_show_bar(&app, false);
}

/// "Open" on a report line: the dashboard comes up.
#[tauri::command]
fn open_dashboard(app: AppHandle) {
    show_dashboard(&app);
}

/// This computer's name, which the Spotify app also uses as its device name.
#[tauri::command]
fn machine_name() -> String {
    std::env::var("COMPUTERNAME").unwrap_or_default()
}

#[tauri::command]
fn hide_bar(app: AppHandle) {
    if let Some(bar) = app.get_webview_window(BAR) {
        let _ = bar.hide();
    }
}

fn show_dashboard(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("dashboard") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// On by default: a release build turns it on at its first start, and enabling again records this exe's path,
/// so the newest release build is the one started. Debug builds never touch it. Returns whether it is on.
/// It is a Task Scheduler task now (sign-in and every unlock); the old Run entry is removed.
fn autostart_at_launch(app: &AppHandle, first_run: bool) -> bool {
    let old = app.autolaunch();
    let was_on = old.is_enabled().unwrap_or(false);
    if cfg!(not(debug_assertions)) && (first_run || was_on || autostart::is_enabled())
        && autostart::enable(AUTOSTART_ARG).is_ok() && was_on
    {
        let _ = old.disable();
    }
    autostart::is_enabled()
}

/// A launch by the task or the old Run entry: stay in the tray, and do nothing if the app already runs.
fn is_autostart(args: &[String]) -> bool {
    args.iter().any(|arg| arg == AUTOSTART_ARG)
}

/// Asks Windows to start the app again after an updater (Restart Manager) closes it; not after a crash or hang.
fn restart_after_updates() {
    use windows::core::HSTRING;
    use windows::Win32::System::Recovery::{RegisterApplicationRestart, RESTART_NO_CRASH, RESTART_NO_HANG};
    // SAFETY: a plain call with an owned wide string that lives across it.
    let _ = unsafe { RegisterApplicationRestart(&HSTRING::from(AUTOSTART_ARG), RESTART_NO_CRASH | RESTART_NO_HANG) };
}

fn build_tray(app: &AppHandle, starts_with_windows: bool) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open dashboard", true, None::<&str>)?;
    let autostart = CheckMenuItem::with_id(app, "autostart", "Start with Windows", true, starts_with_windows, None::<&str>)?;
    let remote = CheckMenuItem::with_id(app, "remote", "Remote mode (Telegram)", true, get_remote(), None::<&str>)?;
    app.manage(RemoteItem(remote.clone()));
    let forget_item = MenuItem::with_id(app, "forget", "Forget this engine", true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let line = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &autostart, &remote, &forget_item, &line, &quit_item])?;
    let mut tray = TrayIconBuilder::with_id(TRAY)
        .tooltip("Pocket Assistant · Not connected")
        .menu(&menu)
        .show_menu_on_left_click(false);
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.on_tray_icon_event(|tray, event| {
        if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
            show_dashboard(tray.app_handle());
        }
    })
    .on_menu_event(move |app, event| match event.id.as_ref() {
        "open" => show_dashboard(app),
        "remote" => {
            let _ = set_remote(app.clone(), !get_remote());
        }
        "autostart" => {
            let _ = if autostart::is_enabled() { autostart::disable() } else { autostart::enable(AUTOSTART_ARG) };
            let _ = app.autolaunch().disable(); // the old Run entry never comes back
            let _ = autostart.set_checked(autostart::is_enabled());
        }
        "forget" => {
            if forget(app).is_ok() {
                let _ = app.emit_to("dashboard", "connection-forgotten", ());
                show_dashboard(app);
            }
        }
        "quit" => app.exit(0),
        _ => {}
    })
    .build(app)?;
    Ok(())
}

pub fn run() {
    let args: Vec<String> = std::env::args().collect();
    if let Some(at) = args.iter().position(|a| a == "--hook") {
        run_hook(args.get(at + 1).map(String::as_str).unwrap_or(""));
    }
    tauri::Builder::default()
        // first: a second launch only shows this one's dashboard
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if !is_autostart(&args) {
                show_dashboard(app); // a click on the app opens it; the unlock task's start does nothing
            }
        }))
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec![AUTOSTART_ARG])))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(HotkeyError::default())
        .manage(BarShownAt::default())
        // the size and place are remembered; whether it was shown is not (an autostart stays in the tray)
        .plugin(tauri_plugin_window_state::Builder::default().with_state_flags(StateFlags::all().difference(StateFlags::VISIBLE)).build())
        .invoke_handler(tauri::generate_handler![
            load_connection,
            check_address,
            legacy_key,
            save_connection,
            forget_connection,
            report_connection,
            latest_backup_date,
            save_backup,
            get_hotkey,
            set_hotkey,
            hotkey_error,
            hide_bar,
            machine_name,
            get_remote,
            set_remote,
            reveal_bar,
            idle_seconds,
            show_bar_quietly,
            open_dashboard,
            get_projects,
            set_projects_root,
            create_project,
            delete_project,
            tools::run_tool,
            tools::refresh_apps,
            tools::open_found,
            tools::preview_tool
        ])
        .on_window_event(|window, event| {
            // closing the dashboard only hides it: it opens again instantly from the tray
            match event {
                tauri::WindowEvent::CloseRequested { api, .. } if window.label() == "dashboard" => {
                    api.prevent_close();
                    let _ = window.hide();
                }
                // the bar goes away when the owner clicks elsewhere
                tauri::WindowEvent::Focused(false) if window.label() == BAR => {
                    let just_shown = window
                        .app_handle()
                        .state::<BarShownAt>()
                        .0
                        .lock()
                        .expect("bar shown lock")
                        .is_some_and(|at| at.elapsed() < BAR_BLUR_GRACE);
                    if !just_shown {
                        let _ = window.hide();
                    }
                }
                _ => {}
            }
        })
        .setup(|app| {
            // app.json exists only once connected, so a marker file tells a first start from a later one
            let marker = settings::app_data("started").ok_or("APPDATA is not set")?;
            let first_run = !settings_file()?.exists() && !marker.exists();
            if first_run {
                if let Some(dir) = marker.parent() {
                    let _ = std::fs::create_dir_all(dir);
                }
                let _ = std::fs::write(&marker, b"");
            }
            let starts_with_windows = autostart_at_launch(app.handle(), first_run);
            restart_after_updates();
            build_tray(app.handle(), starts_with_windows)?;
            refresh_awake(); // remote mode left on before a restart stays on, awake included
            let registered = register_hotkey(app.handle(), &get_hotkey());
            note_hotkey(app.handle(), &registered);
            if !is_autostart(&std::env::args().collect::<Vec<_>>()) {
                show_dashboard(app.handle());
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Pocket Assistant");
}

#[cfg(test)]
mod tests {
    use serde_json::Value;
    use std::collections::BTreeSet;

    /// The app commands a capability file grants (`allow-<command>`, written kebab-case).
    fn granted(capability: &str) -> BTreeSet<String> {
        let parsed: Value = serde_json::from_str(capability).unwrap();
        parsed["permissions"].as_array().unwrap().iter().filter_map(Value::as_str)
            .filter_map(|p| p.strip_prefix("allow-")).map(|c| c.replace('-', "_")).collect()
    }

    fn set(names: &[&str]) -> BTreeSet<String> {
        names.iter().map(|n| n.to_string()).collect()
    }

    #[test]
    fn a_second_autostart_launch_stays_quiet_and_a_manual_one_shows_the_dashboard() {
        let args = |list: &[&str]| list.iter().map(|a| a.to_string()).collect::<Vec<_>>();
        assert!(super::is_autostart(&args(&["pocket-assistant.exe", "--autostart"])));
        assert!(!super::is_autostart(&args(&["pocket-assistant.exe"])));
    }

    #[test]
    fn each_window_may_call_only_its_own_commands() {
        // the bar runs laptop tools and reads the connection; it can't change settings or keys
        assert_eq!(granted(include_str!("../capabilities/bar.json")),
            set(&["load_connection", "hide_bar", "run_tool", "preview_tool", "open_found", "machine_name",
                  "get_remote", "set_remote", "reveal_bar", "idle_seconds", "show_bar_quietly", "open_dashboard",
                  "get_projects"]));
        // the dashboard manages the connection, backups and the hotkey; it can't run laptop tools
        assert_eq!(granted(include_str!("../capabilities/default.json")),
            set(&["load_connection", "check_address", "legacy_key", "save_connection", "forget_connection",
                  "report_connection", "latest_backup_date", "save_backup", "get_hotkey", "set_hotkey",
                  "hotkey_error", "refresh_apps", "get_remote", "set_remote", "get_projects", "set_projects_root",
                  "create_project", "delete_project"]));
    }
}
