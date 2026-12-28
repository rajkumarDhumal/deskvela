//! Luna's own window. It lies over everything on one screen, is transparent, never takes the
//! keyboard, and lets clicks through except on her own controls. In a full-screen game it shrinks
//! to a dot, because a large transparent window on top would cost the game speed.

use serde::Serialize;
use std::sync::Mutex;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, State};
use tauri::{WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use windows_sys::Win32::Foundation::{POINT, RECT};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GetClassNameW, GetCursorPos, GetForegroundWindow, GetWindowRect, GetWindowThreadProcessId, IsZoomed,
};

const LABEL: &str = "overlay";
const TICK: Duration = Duration::from_millis(40);
const DOT: i32 = 26;
const AWAY: i32 = -32000;

/// The part of a screen that she can use, in real pixels.
#[derive(Clone, Copy, PartialEq, Serialize, Default, Debug)]
pub struct Place {
    x: i32,
    y: i32,
    width: i32,
    height: i32,
    scale: f64,
    /// A full-screen program is in front on this screen.
    game: bool,
    #[serde(skip)]
    screen: [i32; 4],
}

#[derive(Default)]
struct Inner {
    place: Place,
    /// Left, top, right, bottom of her controls, in real pixels inside the window.
    hits: Vec<[i32; 4]>,
    /// While she is dragged, the pointer may leave them.
    held: bool,
    hidden: bool,
}

#[derive(Default)]
pub struct Overlay(Mutex<Inner>);

impl Overlay {
    fn with<T>(&self, work: impl FnOnce(&mut Inner) -> T) -> T {
        work(&mut self.0.lock().unwrap_or_else(|broken| broken.into_inner()))
    }
}

fn contains(area: &[i32; 4], x: i32, y: i32) -> bool {
    area[0] <= x && x < area[2] && area[1] <= y && y < area[3]
}

pub fn create(app: &AppHandle) -> tauri::Result<()> {
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("overlay.html".into()))
        .title("Luna")
        .transparent(true)
        .decorations(false)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .focusable(false)
        // Visible from the start: Windows would give the keyboard to a window that is shown later.
        .focused(false)
        .inner_size(1.0, 1.0)
        .build()?;
    window.set_ignore_cursor_events(true)?;
    let app = app.clone();
    std::thread::spawn(move || watch(&app));
    Ok(())
}

/// The screen with this point, or the main one.
fn find_place(window: &WebviewWindow, at: Option<(i32, i32)>) -> Option<Place> {
    let all = window.available_monitors().ok()?;
    let area = |m: &tauri::Monitor| {
        let (p, s) = (m.position(), m.size());
        [p.x, p.y, p.x + s.width as i32, p.y + s.height as i32]
    };
    let wanted = at.and_then(|(x, y)| all.iter().find(|m| contains(&area(m), x, y)).cloned());
    let monitor = wanted.or_else(|| window.primary_monitor().ok().flatten()).or(all.first().cloned())?;
    let work = monitor.work_area();
    Some(Place {
        x: work.position.x,
        y: work.position.y,
        width: work.size.width as i32,
        height: work.size.height as i32,
        scale: monitor.scale_factor(),
        game: false,
        screen: area(&monitor),
    })
}

/// Moves her window there, or out of sight. Hiding it would take the keyboard when it comes back.
fn apply(window: &WebviewWindow, place: &Place, hidden: bool) {
    if hidden {
        let _ = window.set_position(PhysicalPosition::new(AWAY, AWAY));
        return;
    }
    let (x, y, width, height) = if place.game {
        let [_, _, right, bottom] = place.screen;
        (right - DOT - 14, bottom - DOT - 14, DOT, DOT)
    } else {
        (place.x, place.y, place.width, place.height)
    };
    // Moving to a screen with another scale resizes the window, so its size is set afterwards.
    let _ = window.set_position(PhysicalPosition::new(x, y));
    let _ = window.set_size(PhysicalSize::new(width as u32, height as u32));
    let _ = window.set_position(PhysicalPosition::new(x, y));
}

/// Goes to the screen with this point, and tells where that is.
#[tauri::command(async)]
pub fn overlay_place(app: AppHandle, state: State<Overlay>, x: Option<i32>, y: Option<i32>) -> Option<Place> {
    let window = app.get_webview_window(LABEL)?;
    let mut place = find_place(&window, x.zip(y))?;
    place.game = is_covered(&place.screen);
    let hidden = state.with(|inner| {
        inner.place = place;
        inner.hidden
    });
    apply(&window, &place, hidden);
    Some(place)
}

#[tauri::command]
pub fn overlay_hits(state: State<Overlay>, areas: Vec<[i32; 4]>, held: bool) {
    state.with(|inner| (inner.hits, inner.held) = (areas, held));
}

/// Where the mouse is, for the end of a drag to another screen.
#[tauri::command]
pub fn overlay_pointer() -> (i32, i32) {
    pointer()
}

#[tauri::command(async)]
pub fn overlay_show(app: AppHandle, state: State<Overlay>, on: bool) {
    let place = state.with(|inner| {
        inner.hidden = !on;
        inner.place
    });
    if let Some(window) = app.get_webview_window(LABEL).filter(|_| place.scale > 0.0) {
        apply(&window, &place, !on);
    }
}

#[tauri::command(async)]
pub fn show_main(app: AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// Puts a text on the clipboard. Her page cannot do it, because her window never has the keyboard.
#[tauri::command(async)]
pub fn copy_text(text: String) -> Result<(), String> {
    use windows_sys::Win32::Foundation::GlobalFree;
    use windows_sys::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData,
    };
    use windows_sys::Win32::System::Memory::{GMEM_MOVEABLE, GlobalAlloc, GlobalLock, GlobalUnlock};
    const UNICODE_TEXT: u32 = 13;
    let wide: Vec<u16> = text.replace('\0', "").encode_utf16().chain([0]).collect();
    unsafe {
        // Another program may hold it for a moment.
        if !(0..10).any(|_| {
            let open = OpenClipboard(std::ptr::null_mut()) != 0;
            if !open {
                std::thread::sleep(TICK);
            }
            open
        }) {
            return Err("The clipboard is in use.".into());
        }
        let memory = GlobalAlloc(GMEM_MOVEABLE, wide.len() * 2);
        let target = if memory.is_null() { std::ptr::null_mut() } else { GlobalLock(memory) };
        let mut done = false;
        if !target.is_null() {
            std::ptr::copy_nonoverlapping(wide.as_ptr(), target.cast(), wide.len());
            GlobalUnlock(memory);
            EmptyClipboard();
            done = !SetClipboardData(UNICODE_TEXT, memory).is_null();
        }
        if !done && !memory.is_null() {
            GlobalFree(memory); // otherwise it belongs to Windows now
        }
        CloseClipboard();
        done.then_some(()).ok_or_else(|| "The text could not be copied.".into())
    }
}

fn pointer() -> (i32, i32) {
    let mut point = POINT { x: 0, y: 0 };
    unsafe { GetCursorPos(&mut point) };
    (point.x, point.y)
}

/// Whether another program fills this whole screen, such as a game or a video.
fn is_covered(screen: &[i32; 4]) -> bool {
    unsafe {
        let front = GetForegroundWindow();
        if front.is_null() || IsZoomed(front) != 0 {
            return false;
        }
        let mut process = 0;
        GetWindowThreadProcessId(front, &mut process);
        let mut name = [0u16; 32];
        let length = GetClassNameW(front, name.as_mut_ptr(), name.len() as i32).max(0) as usize;
        let class = String::from_utf16_lossy(&name[..length]);
        // The desktop itself also fills the screen.
        if process == std::process::id() || matches!(class.as_str(), "Progman" | "WorkerW") {
            return false;
        }
        let mut area = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        GetWindowRect(front, &mut area) != 0 && covers(&area, screen)
    }
}

fn covers(area: &RECT, screen: &[i32; 4]) -> bool {
    area.left <= screen[0] && area.top <= screen[1] && area.right >= screen[2] && area.bottom >= screen[3]
}

/// Lets the mouse through wherever she has no control, and follows changes of the screens.
fn watch(app: &AppHandle) {
    let mut solid = false;
    for tick in 0u64.. {
        std::thread::sleep(TICK);
        let Some(window) = app.get_webview_window(LABEL) else { return };
        let state = app.state::<Overlay>();
        let (x, y) = pointer();
        let (place, wanted) = state.with(|inner| {
            let (left, top) = (x - inner.place.x, y - inner.place.y);
            let on_her = inner.hits.iter().any(|area| contains(area, left, top));
            (inner.place, !inner.hidden && !inner.place.game && (inner.held || on_her))
        });
        if wanted != solid && window.set_ignore_cursor_events(!wanted).is_ok() {
            solid = wanted;
        }
        if place.scale == 0.0 || !tick.is_multiple_of(12) {
            continue; // the page has not asked for a place yet
        }
        let middle = ((place.screen[0] + place.screen[2]) / 2, (place.screen[1] + place.screen[3]) / 2);
        let Some(mut now) = find_place(&window, Some(middle)) else { continue };
        now.game = is_covered(&now.screen);
        if now != place {
            // Unless the page chose another screen in this moment.
            let changed = state.with(|inner| {
                (inner.place == place).then(|| {
                    inner.place = now;
                    inner.hidden
                })
            });
            if let Some(hidden) = changed {
                apply(&window, &now, hidden);
                let _ = app.emit_to(LABEL, "overlay-place", now);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_her_controls_take_clicks() {
        let button = [10, 10, 50, 30];
        assert!(contains(&button, 10, 10) && contains(&button, 49, 29));
        assert!(!contains(&button, 50, 20) && !contains(&button, 9, 20));
    }

    #[test]
    fn a_window_beside_the_taskbar_is_no_game() {
        let screen = [0, 0, 1920, 1080];
        let area = |bottom| RECT { left: 0, top: 0, right: 1920, bottom };
        assert!(covers(&area(1080), &screen));
        assert!(!covers(&area(1032), &screen));
    }
}
