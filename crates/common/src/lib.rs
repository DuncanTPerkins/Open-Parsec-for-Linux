//! Shared primitives for every lowlat crate.
//!
//! Nothing here is protocol-aware. The rules these types exist to enforce are
//! in docs/02-io-shell.md; each one is a production failure from an earlier
//! implementation, and the comments say which.

pub mod bytes;
pub mod clock;
#[cfg(target_os = "linux")]
pub mod devices;
pub mod dynlib;
pub mod env_file;
pub mod events;
pub mod handoff;
pub mod latest;
pub mod log;
pub mod pool;
// RFC 1982 sequence arithmetic lives in `lowlat-core`: it is protocol
// semantics, and the core cannot reach it here because this crate is std.
pub mod spsc;
pub mod wait;

#[cfg(feature = "alloc-counter")]
pub mod alloc_counter;

pub mod sync;

/// Whether the owner asked for full-range video: black at zero and white at
/// the top, for a client that shows limited-range black as grey.
///
/// Read once, and by the conversion and every encoder alike: pixels in one
/// range labelled as the other are wrong on every client.
pub fn full_range() -> bool {
    static ASKED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ASKED.get_or_init(|| {
        // ScreenCast ingress always delivers limited-range NV12.
        #[cfg(target_os = "linux")]
        if devices::portal() {
            return false;
        }
        std::env::var("LOWLAT_FULL_RANGE").is_ok_and(|value| value == "1")
    })
}
