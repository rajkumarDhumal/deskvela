//! The icon near the clock. It keeps the app reachable while its window is hidden.

use std::sync::atomic::{AtomicBool, Ordering};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, Window};

/// Whether there is an icon. Without one, a hidden window could not be found again.
#[derive(Default)]
pub struct Tray(AtomicBool);

pub fn create(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open Personal AI", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let mut icon = TrayIconBuilder::with_id("personal-ai")
        .tooltip("Personal AI")
        .menu(&Menu::with_items(app, &[&open, &quit])?)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => crate::overlay::show_main(app.clone()),
            "quit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|icon, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                crate::overlay::show_main(icon.app_handle().clone());
            }
        });
    if let Some(picture) = app.default_window_icon() {
        icon = icon.icon(picture.clone());
    }
    icon.build(app)?;
    app.state::<Tray>().0.store(true, Ordering::SeqCst);
    Ok(())
}

/// Hides the main window instead of closing it. False if it has to be closed.
pub fn hide(window: &Window) -> bool {
    let app = window.app_handle();
    let hidden = window.label() == "main"
        && app.state::<Tray>().0.load(Ordering::SeqCst)
        && window.hide().is_ok();
    if hidden {
        let _ = app.emit("window-hidden", ());
    }
    hidden
}

#[tauri::command(async)]
pub fn hide_main(app: AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        hide(&window.as_ref().window());
    }
}

#[tauri::command]
pub fn quit(app: AppHandle) {
    app.exit(0);
}
