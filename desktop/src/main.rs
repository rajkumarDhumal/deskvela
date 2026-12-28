#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod job;
mod overlay;
mod tray;

use backend::{Backend, Status};
use std::{
    os::windows::process::CommandExt,
    process::Command,
    sync::atomic::{AtomicBool, Ordering},
};
use tauri::webview::{PermissionKind, PermissionResponse};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, WindowEvent};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

/// Talking without the name first. The interface shows the same keys.
const TALK: &str = "Ctrl+Alt+L";
/// `personal-ai-desktop.exe --quit` ends the running copy, for scripts and updates.
const QUIT: &str = "--quit";
/// Windows starts the app with this after signing in: only Luna is shown, not the main window.
const QUIET: &str = "--quiet";

#[tauri::command]
fn backend_status(backend: State<Backend>) -> Status {
    backend.status()
}

#[tauri::command(async)]
fn restart_backend(app: AppHandle) {
    backend::start(&app);
}

#[tauri::command]
fn starts_with_windows(app: AppHandle) -> Result<bool, String> {
    app.autolaunch().is_enabled().map_err(|error| error.to_string())
}

/// Returns whether it does afterwards. Without an entry, there is nothing to take away.
#[tauri::command]
fn start_with_windows(app: AppHandle, on: bool) -> Result<bool, String> {
    let entry = app.autolaunch();
    match (on, entry.is_enabled()) {
        (true, _) => entry.enable(),
        (false, Ok(true)) => entry.disable(),
        (false, _) => Ok(()),
    }
    .map_err(|error| error.to_string())?;
    starts_with_windows(app)
}

/// Whether the app starts again once it has ended.
#[derive(Default)]
struct Again(AtomicBool);

#[tauri::command]
fn restart_app(app: AppHandle, again: State<Again>) {
    again.0.store(true, Ordering::SeqCst);
    app.exit(0);
}

/// Explorer starts the new copy. A child of this process would end with it, because of the job.
fn start_again(app: &AppHandle) {
    const CREATE_BREAKAWAY_FROM_JOB: u32 = 0x0100_0000;
    // Otherwise the new copy finds this one and closes itself, or misses the shortcut.
    tauri_plugin_single_instance::destroy(app);
    let _ = app.global_shortcut().unregister_all();
    let started = std::env::current_exe().and_then(|exe| {
        Command::new("explorer.exe").arg(exe).creation_flags(CREATE_BREAKAWAY_FROM_JOB).spawn()
    });
    if let Err(error) = started {
        eprintln!("The app could not be started again: {error}");
    }
}

fn main() {
    if let Err(error) = job::bind_children_to_this_process() {
        // Not fatal: the backend also exits by itself when its stdin closes.
        eprintln!("Could not create the process job: {error}");
    }
    tauri::Builder::default()
        // Must be the first plugin: a second launch focuses the running window instead.
        .plugin(tauri_plugin_single_instance::init(|app, arguments, _| {
            if arguments.iter().any(|a| a == QUIT) {
                app.exit(0);
            } else if !arguments.iter().any(|a| a == QUIET) {
                overlay::show_main(app.clone());
            }
        }))
        // Only the interface runs in the window, and it opens the microphone when voice is turned on.
        // The web view's own question for it is easily missed.
        .on_permission_request(|_, kind| match kind {
            PermissionKind::Microphone => PermissionResponse::Allow,
            _ => PermissionResponse::Deny,
        })
        .manage(Backend::new())
        .manage(Again::default())
        .manage(overlay::Overlay::default())
        .manage(tray::Tray::default())
        .invoke_handler(tauri::generate_handler![
            backend_status,
            restart_backend,
            restart_app,
            starts_with_windows,
            start_with_windows,
            overlay::overlay_place,
            overlay::overlay_hits,
            overlay::overlay_pointer,
            overlay::overlay_show,
            overlay::show_main,
            overlay::copy_text,
            tray::hide_main,
            tray::quit
        ])
        // Closing the main window only hides it. Neither window lives without the other.
        .on_window_event(|window, event| match event {
            WindowEvent::CloseRequested { api, .. } if tray::hide(window) => api.prevent_close(),
            WindowEvent::Destroyed => window.app_handle().exit(0),
            _ => {}
        })
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _, event| {
                    if event.state() == ShortcutState::Pressed {
                        let _ = app.emit("talk", ());
                    }
                })
                .build(),
        )
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec![QUIET])))
        .setup(|app| {
            if std::env::args().any(|a| a == QUIT) {
                std::process::exit(0); // no other copy is running
            }
            // Not fatal: closing the window then ends the app.
            let tray = tray::create(app.handle());
            if let Err(error) = &tray {
                eprintln!("The icon near the clock could not be created: {error}");
            }
            if tray.is_err() || !std::env::args().any(|a| a == QUIET) {
                overlay::show_main(app.handle().clone());
            }
            // Works while another program is in front. Not fatal if another program has it already.
            if let Err(error) = app.global_shortcut().register(TALK) {
                eprintln!("The shortcut {TALK} is not available: {error}");
            }
            // Not fatal: everything also works in the main window.
            if let Err(error) = overlay::create(app.handle()) {
                eprintln!("Luna's window could not be created: {error}");
            }
            backend::start(app.handle());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the desktop window could not be created")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                app.state::<Backend>().stop();
                if app.state::<Again>().0.swap(false, Ordering::SeqCst) {
                    start_again(app);
                }
            }
        });
}
