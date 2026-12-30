//! What the settle actually does to a picture, on the vendor encoder.
//!
//!   refine-probe BEFORE.nv12 AFTER.nv12 OUT.h265 [mbit] [schedule]
//!
//! Two raw 1920x1080 NV12 pictures: the desktop before a change and after it.
//! The encoder is configured exactly as the stream configures it
//! (`lowlat_encode::nvenc`, the quality floor of the default setting), and is
//! fed whatever sequence of pictures `schedule` describes: the pictures the
//! loop would submit, in order, with everything it suppresses left out.
//!
//! `schedule` is a comma-separated list of steps:
//!
//! - `aN` / `bN`: N predicted copies of the before / after picture, which is
//!   what a change, the settle and the heartbeat submit;
//! - `A` / `B`: one copy forced as a refresh;
//! - `rM`: the rate the loop's controller applies moves to M megabits, which
//!   reaches the encoder as the live reconfigure `tick_rate` performs.
//!
//! The default, `A,a59,b1,b15,b1,b1,b1`, is a settled desktop, one change, the
//! shipped burst after it and three heartbeats.
//!
//! Prints one line per picture with which of the two it was, the kind and
//! quantiser the driver reports, its size and the rate it was coded at, and
//! writes the elementary stream so each decoded picture can be compared
//! against the one it was coded from (ffmpeg's `psnr` filter against a raw
//! reference built from the same before/after column).
//!
//! **Needs the vendor driver and nothing else**: no display, no privileges.

use lowlat_common::clock::Time;
use lowlat_encode::nvenc;

const WIDTH: u32 = 1920;
const HEIGHT: u32 = 1080;

fn fail(why: &str) -> ! {
    eprintln!("{why}");
    std::process::exit(2);
}

fn frame(bytes: &[u8], index: u64) -> lowlat_capture::Frame<'_> {
    let luma = (WIDTH * HEIGHT) as usize;
    lowlat_capture::Frame {
        width: WIDTH,
        height: HEIGHT,
        luma: lowlat_capture::Plane {
            bytes: &bytes[..luma],
            stride: WIDTH as usize,
        },
        chroma: lowlat_capture::Plane {
            bytes: &bytes[luma..],
            stride: WIDTH as usize,
        },
        captured_at: Time::now(),
        index,
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.len() < 3 {
        fail("usage: refine-probe BEFORE.nv12 AFTER.nv12 OUT.h265 [mbit] [schedule]");
    }
    let before = std::fs::read(&args[0]).unwrap_or_else(|e| fail(&format!("{}: {e}", args[0])));
    let after = std::fs::read(&args[1]).unwrap_or_else(|e| fail(&format!("{}: {e}", args[1])));
    let want = (WIDTH * HEIGHT * 3 / 2) as usize;
    if before.len() != want || after.len() != want {
        fail("both pictures must be 1920x1080 NV12");
    }
    let mbit: f64 = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(30.0);
    let codec = match std::env::var("LOWLAT_CODEC").as_deref() {
        Ok("h264") => nvenc::Codec::H264,
        _ => nvenc::Codec::H265,
    };

    let cuda = lowlat_encode::cuda::Cuda::load().unwrap_or_else(|e| fail(&format!("cuda: {e}")));
    let device = cuda
        .any_device()
        .unwrap_or_else(|e| fail(&format!("device: {e}")));
    let context = cuda
        .retain_primary(&device)
        .unwrap_or_else(|e| fail(&format!("context: {e}")));
    let api = nvenc::Api::load().unwrap_or_else(|e| fail(&format!("nvenc: {e}")));
    let session = api
        .open_session(context)
        .unwrap_or_else(|e| fail(&format!("session: {e:?}")));
    #[allow(
        clippy::cast_possible_truncation,
        clippy::cast_sign_loss,
        reason = "megabits from the command line"
    )]
    let bitrate_bps = (mbit * 1_000_000.0) as u32;
    let mut encoder = session
        .initialize(
            &cuda,
            nvenc::Config {
                codec,
                width: WIDTH,
                height: HEIGHT,
                fps: 60,
                bitrate_bps,
                min_qp: lowlat_encode::Quality::default().min_qp(),
                thorough: lowlat_encode::Quality::default().thorough(),
                chroma: nvenc::Chroma::Yuv420,
                depth: nvenc::Depth::Eight,
            },
        )
        .unwrap_or_else(|e| fail(&format!("initialize: {e:?}")));

    let plan = plan(args.get(4).map_or("A,a59,b1,b15,b1,b1,b1", String::as_str));
    let mut stream = Vec::new();
    let mut index = 0usize;
    for step in plan {
        let (changed, forced) = match step {
            Step::Picture { after, forced } => (after, forced),
            Step::Rate(mbit) => {
                #[allow(
                    clippy::cast_possible_truncation,
                    clippy::cast_sign_loss,
                    reason = "megabits from the command line"
                )]
                encoder
                    .reconfigure((mbit * 1_000_000.0) as u32)
                    .unwrap_or_else(|e| fail(&format!("reconfigure: {e:?}")));
                continue;
            }
        };
        let bytes = if changed { &after } else { &before };
        encoder
            .submit(&frame(bytes, index as u64), forced)
            .unwrap_or_else(|e| fail(&format!("submit {index}: {e:?}")));
        loop {
            match encoder.poll() {
                Ok(lowlat_encode::Poll::Ready { bitstream, .. }) => {
                    stream.extend_from_slice(bitstream);
                    break;
                }
                Ok(lowlat_encode::Poll::Pending) => std::hint::spin_loop(),
                Err(e) => fail(&format!("poll {index}: {e:?}")),
            }
        }
        let report = encoder
            .last_lock()
            .unwrap_or_else(|| fail("no lock report"));
        println!(
            "{index:4} {} {:?} qp={} bytes={} mbit={:.2}",
            if changed { "after " } else { "before" },
            report.picture,
            report.frame_avg_qp,
            report.size,
            f64::from(encoder.config().bitrate_bps) / 1e6
        );
        index += 1;
    }
    std::fs::write(&args[2], &stream).unwrap_or_else(|e| fail(&format!("{}: {e}", args[2])));
}

/// One thing the loop does to the encoder.
#[derive(Debug, Clone, Copy)]
enum Step {
    Picture { after: bool, forced: bool },
    Rate(f64),
}

fn plan(schedule: &str) -> Vec<Step> {
    let mut steps = Vec::new();
    for step in schedule.split(',') {
        let (head, tail) = step.split_at(step.len().min(1));
        match head {
            "A" | "B" => steps.push(Step::Picture {
                after: head == "B",
                forced: true,
            }),
            "a" | "b" => {
                let count = tail
                    .parse::<usize>()
                    .unwrap_or_else(|_| fail(&format!("bad step {step}")));
                steps.extend(std::iter::repeat_n(
                    Step::Picture {
                        after: head == "b",
                        forced: false,
                    },
                    count,
                ));
            }
            "r" => steps.push(Step::Rate(
                tail.parse()
                    .unwrap_or_else(|_| fail(&format!("bad step {step}"))),
            )),
            _ => fail(&format!("unknown step {step}")),
        }
    }
    steps
}
