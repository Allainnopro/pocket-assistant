//! Starting with Windows, through a Task Scheduler task instead of the Run registry entry: the Run list is read
//! only at a real sign-in, while this laptop mostly sleeps and wakes, and Windows' Restart Manager (updaters)
//! can close the app at any time. The task starts the app at sign-in and at every unlock; a second start while it
//! runs does nothing (MultipleInstancesPolicy, and the app ignores a second `--autostart` launch).

pub const TASK_NAME: &str = "Pocket Assistant";

fn escape(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;").replace('\'', "&apos;")
}

/// The task definition for `exe`, run as `user` (DOMAIN\name) at that user's sign-in and unlock.
pub fn task_xml(exe: &str, user: &str, arg: &str) -> String {
    let (exe, user, arg) = (escape(exe), escape(user), escape(arg));
    format!(r#"<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Starts Pocket Assistant at sign-in and when this PC is unlocked. Does nothing if it is already running.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger>
    <SessionStateChangeTrigger><Enabled>true</Enabled><StateChange>SessionUnlock</StateChange><UserId>{user}</UserId></SessionStateChangeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{exe}</Command><Arguments>{arg}</Arguments></Exec>
  </Actions>
</Task>
"#)
}

fn schtasks(args: &[&str]) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000; // no console flash
    let out = std::process::Command::new("schtasks.exe").args(args).creation_flags(CREATE_NO_WINDOW).output()
        .map_err(|e| format!("Couldn't run schtasks: {e}"))?;
    if out.status.success() { Ok(()) } else { Err(String::from_utf8_lossy(&out.stderr).trim().to_string()) }
}

pub fn is_enabled() -> bool {
    schtasks(&["/Query", "/TN", TASK_NAME]).is_ok()
}

/// (Re)creates the task for the running exe, so the newest build is the one started.
pub fn enable(arg: &str) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| format!("Can't find this app's path: {e}"))?;
    let user = format!("{}\\{}", std::env::var("USERDOMAIN").unwrap_or_default(), std::env::var("USERNAME").unwrap_or_default());
    let xml = task_xml(&exe.to_string_lossy(), &user, arg);
    // schtasks reads the file as UTF-16 with a byte-order mark, as the XML declaration says
    let bytes: Vec<u8> = std::iter::once(0xFEFF_u16).chain(xml.encode_utf16()).flat_map(u16::to_le_bytes).collect();
    let file = std::env::temp_dir().join("pocket-assistant-task.xml");
    std::fs::write(&file, bytes).map_err(|e| format!("Can't write {}: {e}", file.display()))?;
    let made = schtasks(&["/Create", "/TN", TASK_NAME, "/XML", &file.to_string_lossy(), "/F"]);
    let _ = std::fs::remove_file(&file);
    made
}

pub fn disable() -> Result<(), String> {
    schtasks(&["/Delete", "/TN", TASK_NAME, "/F"])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_task_starts_the_app_at_sign_in_and_unlock_quietly() {
        let xml = task_xml(r"C:\Apps\pocket-assistant.exe", r"LAPTOP\nhppr", "--autostart");
        assert!(xml.contains("<LogonTrigger>") && xml.contains("<StateChange>SessionUnlock</StateChange>"));
        assert!(xml.contains(r"<Command>C:\Apps\pocket-assistant.exe</Command>"));
        assert!(xml.contains("<Arguments>--autostart</Arguments>"));
        assert!(xml.contains(r"<UserId>LAPTOP\nhppr</UserId>") && xml.contains("<RunLevel>LeastPrivilege</RunLevel>"));
        assert!(xml.contains("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"));
        assert!(xml.contains("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"));
    }

    #[test]
    fn paths_and_names_are_escaped() {
        let xml = task_xml(r"C:\R&D <x>\a.exe", r#"D\o'neil "q""#, "--autostart");
        assert!(xml.contains(r"<Command>C:\R&amp;D &lt;x&gt;\a.exe</Command>"));
        assert!(xml.contains(r"D\o&apos;neil &quot;q&quot;"));
    }
}
