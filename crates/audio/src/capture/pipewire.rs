//! Whole-desktop capture via the native PipeWire tools. Named sources
//! (including the opt-in application mix) always use the Pulse backend.
use super::{Capture, Config, Error, FRAME_BYTES};
use std::io::{self, Read};
use std::os::fd::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

fn runtime() -> Option<PathBuf> {
    // SAFETY: geteuid has no preconditions.
    let uid = unsafe { libc::geteuid() };
    (uid != 0).then(|| PathBuf::from(format!("/run/user/{uid}")))
}

pub(super) fn selected(config: &Config) -> bool {
    let live = config.wanted.read();
    if live.device.is_some() || live.mute_local {
        return false;
    }
    match std::env::var("OPEN_PARSEC_AUDIO_BACKEND").as_deref() {
        Ok("pipewire") => true,
        Ok("auto") => runtime().is_some_and(|dir| {
            !dir.join("pulse/native").exists() && dir.join("pipewire-0").exists()
        }),
        _ => false,
    }
}

fn tool(program: &str, runtime: &Path) -> Command {
    let mut command = Command::new(program);
    command
        .env_clear()
        .env("XDG_RUNTIME_DIR", runtime)
        .env("LC_ALL", "C")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    command
}

// Resolve the output explicitly. An absent sink must never turn into the
// default recording source. Serials are unique for a PipeWire server lifetime.
fn sink_serial(info: &str) -> Option<u64> {
    let mut sink = false;
    let mut serial = None;
    for line in info.lines() {
        let Some((key, value)) = line.trim_start_matches([' ', '*', '\t']).split_once(" = ") else {
            continue;
        };
        match key {
            "media.class" => sink = value == "\"Audio/Sink\"",
            "object.serial" => serial = value.trim_matches('"').parse().ok(),
            _ => {}
        }
    }
    serial.filter(|id| *id > 0 && sink)
}

struct Stream(Child);

impl Drop for Stream {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn start(runtime: &Path) -> Result<(Stream, u64), Error> {
    let info = tool("/usr/bin/timeout", runtime)
        .args([
            "-k",
            "1",
            "2",
            "/usr/bin/wpctl",
            "inspect",
            "@DEFAULT_AUDIO_SINK@",
        ])
        .output()
        .map_err(|_| Error::Unavailable)?;
    let serial = info
        .status
        .success()
        .then(|| sink_serial(&String::from_utf8_lossy(&info.stdout)))
        .flatten()
        .ok_or(Error::NoSuchDevice)?;
    let process = tool("/usr/bin/pw-cat", runtime)
        .args(["--record", "--raw", "--format=s16", "--rate=48000", "--channels=2",
               "--latency=20ms", "--target", &serial.to_string(), "--properties",
               "{ stream.capture.sink=true node.dont-fallback=true node.dont-reconnect=true node.name=open-parsec-monitor }", "-"])
        .spawn().map_err(|_| Error::Unavailable)?;
    Ok((Stream(process), serial))
}

fn pump(mut stream: Stream, running: impl Fn() -> bool, mut on_frame: impl FnMut(&[u8])) {
    let Some(mut pipe) = stream.0.stdout.take() else {
        return;
    };
    let mut frame = [0_u8; FRAME_BYTES];
    let mut filled = 0;
    let mut poll = libc::pollfd {
        fd: pipe.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    };
    let mut last = Instant::now();
    while running() && last.elapsed() < Duration::from_secs(4) {
        // SAFETY: one valid pollfd and a live, exclusively owned read end.
        match unsafe { libc::poll(&raw mut poll, 1, 100) } {
            -1 if io::Error::last_os_error().kind() == io::ErrorKind::Interrupted => continue,
            -1 => break,
            0 => continue,
            _ => {}
        }
        match pipe.read(&mut frame[filled..]) {
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Ok(0) | Err(_) => break,
            Ok(n) => filled += n,
        }
        if filled == frame.len() {
            on_frame(&frame);
            filled = 0;
            last = Instant::now();
        }
    }
}

pub(super) fn open<S>(config: Config, mut sink: S) -> Result<Capture, Error>
where
    S: FnMut(&[u8]) + Send + 'static,
{
    let (stream, serial) = start(&runtime().ok_or(Error::Unavailable)?)?;
    let stop = Arc::new(AtomicBool::new(false));
    let wanted = config.wanted;
    let generation = wanted.generation();
    let (report, opened) = std::sync::mpsc::channel();
    let thread = {
        let wanted = wanted.clone();
        let stop = stop.clone();
        std::thread::Builder::new()
            .name("open-parsec-pw".into())
            .spawn(move || {
                let mut report = Some(report);
                pump(
                    stream,
                    || !stop.load(Ordering::Acquire) && generation == wanted.generation(),
                    |frame| {
                        if let Some(report) = report.take() {
                            let _ = report.send(());
                        }
                        sink(frame);
                    },
                );
            })
            .map_err(|_| Error::Unavailable)?
    };
    let capture = Capture {
        stop,
        wanted,
        thread: Some(thread),
        device: Arc::new(Mutex::new(format!("PipeWire sink #{serial}"))),
    };
    opened
        .recv_timeout(Duration::from_secs(4))
        .map_err(|_| Error::Refused(0))?;
    Ok(capture)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_an_output_with_a_positive_serial_is_valid() {
        let info = "  * media.class = \"Audio/Sink\"\n  * object.serial = \"142\"\n";
        assert_eq!(sink_serial(info), Some(142));
        assert_eq!(sink_serial(&info.replace("Sink", "Source")), None);
        assert_eq!(sink_serial(&info.replace("142", "0")), None);
        assert_eq!(sink_serial(""), None);
    }

    #[test]
    fn raw_audio_is_reassembled_and_incomplete_tail_discarded() {
        let process = Command::new("/usr/bin/head")
            .args(["-c", &(FRAME_BYTES * 3 + 7).to_string(), "/dev/zero"])
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut frames = 0;
        pump(
            Stream(process),
            || true,
            |frame| {
                assert_eq!(frame.len(), FRAME_BYTES);
                frames += 1;
            },
        );
        assert_eq!(frames, 3);
    }

    #[test]
    #[ignore = "requires isolated PipeWire runtime with a synthetic output"]
    fn isolated_output() {
        let dir = std::env::var("OPEN_PARSEC_TEST_PIPEWIRE").expect("test runtime");
        assert!(dir.starts_with("/tmp/"));
        let (stream, _) = start(Path::new(&dir)).unwrap();
        let frames = std::cell::Cell::new(0);
        pump(
            stream,
            || frames.get() < 3,
            |data| {
                assert_eq!(data.len(), FRAME_BYTES);
                frames.set(frames.get() + 1);
            },
        );
        assert_eq!(frames.get(), 3);
    }
}
