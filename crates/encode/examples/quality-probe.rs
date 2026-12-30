//! Encode a real clip through the shipped rate control and say what each
//! picture cost, so picture quality can be measured rather than argued.
//!
//!   LOWLAT_SOURCE=/path/clip.nv12 LOWLAT_BACKEND=nvenc LOWLAT_CODEC=h265 \
//!     LOWLAT_BPS=30000000 quality-probe /path/out
//!
//! Writes `out.264` or `out.265` and `out.csv` (one row per picture: index,
//! bytes, keyframe, and the quantiser where the backend reports one). Then:
//!
//!   ffmpeg -i out.265 -f rawvideo -s 1920x1080 -pix_fmt nv12 -i clip.nv12 \
//!     -lavfi "[0:v][1:v]psnr=stats_file=psnr.log" -f null -
//!
//! **The synthetic source cannot answer this question.** It is a bar on a flat
//! field, which codes to a few hundred bytes whatever the rate control is
//! told, so a cap that crushes every real refresh is invisible through it.
//! The clip is raw NV12 at the size given, limited range, as capture hands it
//! over; the rate control is frame-counted, so nothing here needs pacing.
//!
//! `LOWLAT_BACKEND=vulkan` takes the clip as raw RGBA instead, because that
//! backend is fed by the capture side's own conversion shader and never sees
//! NV12 bytes; `LOWLAT_VULKAN_NODE` names the display node it opens
//! (`/dev/dri/card1`). Compare its output against an NV12 rendering of the
//! same clip, and expect a ceiling of a few tens of dB from the two
//! conversions disagreeing in rounding; differences between runs are what
//! it measures.
//!
//! Knobs, all optional: `LOWLAT_W`, `LOWLAT_H` (1920x1080), `LOWLAT_FPS` (60),
//! `LOWLAT_QUALITY` (`latency`, `balanced`, `highest`), `LOWLAT_VAAPI_NODE`
//! (`/dev/dri/renderD128`), `LOWLAT_FRAMES` (the whole clip), and
//! `LOWLAT_KEY_EVERY` (force a refresh every that many pictures, the way the
//! delivery gate asks for one after a loss), and `LOWLAT_RECONFIGURE_EVERY`
//! (reconfigure to the same rate every that many pictures, the way the
//! congestion controller's ramp does twice a second, so a reconfigure that
//! disturbs the rate control shows up as a difference against a run without).

use std::ffi::CString;
use std::io::Write;

use lowlat_encode::{Encoder, Poll, Quality, nvenc, vaapi};

fn env<T: core::str::FromStr>(name: &str, default: T) -> T {
    std::env::var(name)
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(default)
}

struct Clip {
    bytes: Vec<u8>,
    width: u32,
    height: u32,
}

impl Clip {
    fn frame_bytes(&self) -> usize {
        self.width as usize * self.height as usize * 3 / 2
    }

    fn len(&self) -> usize {
        self.bytes.len() / self.frame_bytes()
    }

    fn frame(&self, index: usize) -> lowlat_capture::Frame<'_> {
        let at = (index % self.len()) * self.frame_bytes();
        let luma = self.width as usize * self.height as usize;
        lowlat_capture::Frame {
            width: self.width,
            height: self.height,
            luma: lowlat_capture::Plane {
                bytes: &self.bytes[at..at + luma],
                stride: self.width as usize,
            },
            chroma: lowlat_capture::Plane {
                bytes: &self.bytes[at + luma..at + self.frame_bytes()],
                stride: self.width as usize,
            },
            captured_at: lowlat_common::clock::Time::now(),
            index: index as u64,
        }
    }
}

/// One generic loop for every backend, writing the stream and the table.
///
/// `qp` asks the encoder for the quantiser of the picture just collected,
/// where the backend has one to give.
#[allow(
    clippy::too_many_arguments,
    reason = "a probe's one loop, called from two places"
)]
fn run<E: Encoder>(
    encoder: &mut E,
    clip: &Clip,
    frames: usize,
    key_every: usize,
    bps: u32,
    stream: &mut impl Write,
    table: &mut impl Write,
    qp: impl Fn(&E) -> Option<u32>,
) {
    const DEPTH: usize = 2;
    let reconfigure_every: usize = env("LOWLAT_RECONFIGURE_EVERY", 0);
    let (mut submitted, mut collected) = (0usize, 0usize);
    let mut unit = Vec::new();
    let mut total = 0usize;
    let mut largest = 0usize;
    writeln!(table, "index,bytes,keyframe,qp").unwrap();
    while collected < frames {
        if submitted < frames && submitted - collected < DEPTH {
            let force = submitted == 0 || (key_every > 0 && submitted % key_every == 0);
            encoder
                .submit(&clip.frame(submitted), force)
                .expect("submit");
            submitted += 1;
            if reconfigure_every > 0 && submitted % reconfigure_every == 0 {
                encoder.reconfigure(bps).expect("reconfigure");
            }
        }
        let keyframe = match encoder.poll().expect("poll") {
            Poll::Ready {
                bitstream,
                keyframe,
            } => {
                unit.clear();
                unit.extend_from_slice(bitstream);
                keyframe
            }
            Poll::Pending => {
                std::hint::spin_loop();
                continue;
            }
        };
        stream.write_all(&unit).unwrap();
        let qp = qp(encoder).map_or(String::new(), |q| q.to_string());
        writeln!(
            table,
            "{collected},{},{},{qp}",
            unit.len(),
            u8::from(keyframe)
        )
        .unwrap();
        total += unit.len();
        largest = largest.max(unit.len());
        collected += 1;
    }
    println!(
        "{frames} pictures, {total} bytes, mean {} bytes, largest {largest}",
        total / frames.max(1)
    );
}

fn main() {
    let stem = std::env::args()
        .nth(1)
        .unwrap_or_else(|| "/tmp/quality".into());
    let width: u32 = env("LOWLAT_W", 1920);
    let height: u32 = env("LOWLAT_H", 1080);
    let fps: u32 = env("LOWLAT_FPS", 60);
    let bps: u32 = env("LOWLAT_BPS", 30_000_000);
    let key_every: usize = env("LOWLAT_KEY_EVERY", 0);
    let hevc = std::env::var("LOWLAT_CODEC").is_ok_and(|c| c == "h265" || c == "hevc");
    let backend = std::env::var("LOWLAT_BACKEND").unwrap_or_else(|_| "nvenc".into());
    let quality = match std::env::var("LOWLAT_QUALITY").as_deref() {
        Ok("balanced") => Quality::Balanced,
        Ok("highest" | "quality") => Quality::Highest,
        _ => Quality::LowestLatency,
    };
    let source = std::env::var("LOWLAT_SOURCE").expect("LOWLAT_SOURCE names a raw NV12 clip");
    let clip = Clip {
        bytes: std::fs::read(source).expect("source clip"),
        width,
        height,
    };
    let frames: usize = env(
        "LOWLAT_FRAMES",
        if backend == "vulkan" {
            clip.bytes.len() / (width as usize * height as usize * 4)
        } else {
            clip.len()
        },
    );

    let ext = if hevc { "265" } else { "264" };
    let mut stream =
        std::io::BufWriter::new(std::fs::File::create(format!("{stem}.{ext}")).expect("stream"));
    let mut table =
        std::io::BufWriter::new(std::fs::File::create(format!("{stem}.csv")).expect("table"));
    println!(
        "{backend} {} {width}x{height}@{fps} {bps} bps {quality:?}",
        if hevc { "h265" } else { "h264" }
    );

    match backend.as_str() {
        "nvenc" => {
            let cuda = lowlat_encode::cuda::Cuda::load().expect("compute runtime");
            let device = cuda.any_device().expect("a device");
            let context = cuda.retain_primary(&device).expect("context");
            let api = nvenc::Api::load().expect("encoder runtime");
            let session = api.open_session(context).expect("session");
            let mut encoder = session
                .initialize(
                    &cuda,
                    nvenc::Config {
                        codec: if hevc {
                            nvenc::Codec::H265
                        } else {
                            nvenc::Codec::H264
                        },
                        width,
                        height,
                        fps,
                        bitrate_bps: bps,
                        min_qp: quality.min_qp(),
                        thorough: quality.thorough(),
                        chroma: nvenc::Chroma::default(),
                        depth: nvenc::Depth::Eight,
                    },
                )
                .expect("initialize");
            encoder.set_quality_setting(quality);
            // Through the trait, the way the host's rate loop reaches it, so
            // the reconfigure path is the one measured from here on.
            Encoder::reconfigure(&mut encoder, bps).expect("reconfigure");
            run(
                &mut encoder,
                &clip,
                frames,
                key_every,
                bps,
                &mut stream,
                &mut table,
                |e| e.last_lock().map(|r| r.frame_avg_qp),
            );
        }
        "vaapi" => {
            let node = std::env::var("LOWLAT_VAAPI_NODE").unwrap_or("/dev/dri/renderD128".into());
            let va = vaapi::Vaapi::load().expect("no open-stack runtime");
            let display = lowlat_encode::vaapi::Display::open(&va, &CString::new(node).unwrap())
                .expect("render node");
            let codec = if hevc {
                vaapi::Codec::H265
            } else {
                vaapi::Codec::H264
            };
            let caps = display.caps_at(codec, false).expect("caps");
            let context = display
                .create_context(caps, width, height, 4)
                .expect("context");
            let params = if hevc {
                vaapi::Params::H265(lowlat_encode::h265::Params {
                    width,
                    height,
                    fps,
                    level_idc: 123,
                    log2_max_poc_lsb_minus4: 4,
                    max_num_ref_frames: 1,
                    transform_depth: lowlat_encode::h265::TRANSFORM_HIERARCHY_DEPTH,
                    bit_depth_minus8: 0,
                    chroma_444: false,
                })
            } else {
                vaapi::Params::H264(lowlat_encode::h264::Params {
                    width,
                    height,
                    fps,
                    level_idc: 42,
                    log2_max_frame_num_minus4: 4,
                    log2_max_poc_lsb_minus4: 4,
                    max_num_ref_frames: 1,
                })
            };
            let mut encoder = context.encoder(params, bps).expect("encoder");
            encoder.set_quality_setting(quality);
            println!(
                "device offers {} effort level(s), asking for {}",
                caps.quality_range,
                encoder.quality()
            );
            run(
                &mut encoder,
                &clip,
                frames,
                key_every,
                bps,
                &mut stream,
                &mut table,
                |_| None,
            );
        }
        "vulkan" => run_vulkan(
            &clip.bytes,
            width,
            height,
            fps,
            bps,
            hevc,
            quality,
            key_every,
            &mut stream,
            &mut table,
        ),
        other => panic!("no backend called {other}"),
    }
    stream.flush().unwrap();
    table.flush().unwrap();
    println!("wrote {stem}.{ext} and {stem}.csv");
}

/// The third backend, whose pictures are written on the device by the capture
/// side's conversion. The clip is RGBA, uploaded and converted per picture,
/// which is the path a captured frame takes.
#[allow(
    clippy::too_many_arguments,
    reason = "a probe's one branch, lifted out of main for legibility"
)]
fn run_vulkan(
    rgba: &[u8],
    width: u32,
    height: u32,
    fps: u32,
    bps: u32,
    hevc: bool,
    quality: Quality,
    key_every: usize,
    stream: &mut impl Write,
    table: &mut impl Write,
) {
    use lowlat_capture::convert::Converter;
    use lowlat_capture::vulkan::Device as Capture;
    use lowlat_encode::vulkan;

    let node = std::env::var("LOWLAT_VULKAN_NODE").unwrap_or("/dev/dri/card1".into());
    let capture = Capture::for_display_and_encode(std::path::Path::new(&node)).expect("device");
    let (queue, family) = capture.encode_queue().expect("an encode queue");
    let device = vulkan::Device::shared(capture.clone(), queue, family).expect("encoder device");
    let codec = if hevc {
        vulkan::Codec::H265
    } else {
        vulkan::Codec::H264
    };
    let caps = device.caps(codec).expect("caps");
    assert!(
        caps.shared_picture,
        "this device needs a copy between conversion and encode"
    );
    let mut encoder = device
        .encoder(&caps, width, height, bps, fps, 2)
        .expect("encoder");
    encoder.set_quality_setting(quality);
    let mut converter = Converter::new(&capture).expect("converter");
    let frame_bytes = width as usize * height as usize * 4;
    let frames = rgba.len() / frame_bytes;
    let (mut total, mut largest) = (0usize, 0usize);
    writeln!(table, "index,bytes,keyframe,qp").unwrap();
    for at in 0..frames {
        let pixels = &rgba[at * frame_bytes..(at + 1) * frame_bytes];
        let source = capture.upload_rgba(width, height, pixels).expect("upload");
        let slot = at % 2;
        let (Some(planes), Some(image)) = (encoder.planes(slot), encoder.source(slot)) else {
            panic!("the encoder lends no planes");
        };
        let target = lowlat_capture::convert::TargetRef {
            luma_image: image,
            chroma_image: image,
            cr_image: image,
            planes: [planes[0], planes[1], ash::vk::ImageView::null()],
            final_layout: ash::vk::ImageLayout::VIDEO_ENCODE_SRC_KHR,
            kind: lowlat_capture::convert::Layout::SemiPlanar420,
            depth: lowlat_capture::convert::Depth::Eight,
        };
        converter
            .run(&capture, &source, &target, false)
            .expect("convert");
        let force = at == 0 || (key_every > 0 && at % key_every == 0);
        encoder.submit_written(slot, force).expect("submit");
        encoder.wait().expect("wait");
        match encoder.poll().expect("poll") {
            Poll::Ready {
                bitstream,
                keyframe,
            } => {
                stream.write_all(bitstream).unwrap();
                writeln!(table, "{at},{},{},", bitstream.len(), u8::from(keyframe)).unwrap();
                total += bitstream.len();
                largest = largest.max(bitstream.len());
            }
            Poll::Pending => panic!("picture {at} finished and reported nothing"),
        }
        capture.release(source);
    }
    converter.destroy(&capture);
    println!(
        "{frames} pictures, {total} bytes, mean {} bytes, largest {largest}",
        total / frames.max(1)
    );
}
