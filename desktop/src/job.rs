//! Ties every child process to the lifetime of the shell.

use std::{io, mem::size_of, ptr::null};
use windows_sys::Win32::System::{
    JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_BREAKAWAY_OK, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    },
    Threading::GetCurrentProcess,
};

/// Puts this process in a job that Windows ends when the process goes away, even after a crash
/// or a kill from Task Manager. The shell itself joins, rather than each child, because children
/// inherit membership at creation; assigning them afterwards would miss fast grandchildren.
/// BREAKAWAY_OK lets the backend deliberately launch the user's own apps outside the job.
pub fn bind_children_to_this_process() -> io::Result<()> {
    // SAFETY: plain Win32 calls with valid, correctly sized arguments. The job handle is never
    // closed on purpose: closing it is what ends the job.
    unsafe {
        let job = CreateJobObjectW(null(), null());
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        limits.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
        let set = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            (&raw const limits).cast(),
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if set == 0 || AssignProcessToJobObject(job, GetCurrentProcess()) == 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}
