fn main() {
    // Declaring the app commands turns on Tauri's checks for them: each window may call only the commands its
    // capability file grants (capabilities/*.json), and a command granted nowhere is refused everywhere.
    let commands = &[
        "load_connection", "check_address", "legacy_key", "save_connection", "forget_connection",
        "report_connection", "latest_backup_date", "save_backup", "get_hotkey", "set_hotkey", "hotkey_error",
        "hide_bar", "run_tool", "refresh_apps", "open_found", "preview_tool", "machine_name",
        "get_remote", "set_remote", "reveal_bar", "idle_seconds", "show_bar_quietly", "open_dashboard",
        "get_projects", "set_projects_root", "create_project", "delete_project",
    ];
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(commands)))
        .expect("tauri build");
}
