//! What a stream is built on, on Linux: the display's device, the encoder
//! that can take its frames, and the census of what those could code. The
//! loop above is written once; a platform writes this module.

use std::sync::mpsc;
use std::sync::{Arc, atomic::Ordering};

use lowlat_core::control::status;

use super::{
    Backend, Codec, Config, DISPLAY_WAIT, Declared, ENCODE_DEPTH, Exit, FromDevice, Join, Roster,
    Shared, encode_loop, encode_loop_with_gpu, paced, settle_pace, start_bps,
};

/// The host's own display, which only Windows has: nothing to plug or hold.
#[derive(Debug, Default)]
pub(super) struct Own {}

impl Own {
    pub(super) fn idle(&mut self, _shared: &Shared, _config: &Config) {}

    pub(super) fn prepare(
        &mut self,
        _shared: &Shared,
        _config: &Config,
        _joining: Option<Declared>,
    ) {
    }

    pub(super) fn streaming(&mut self) {}
}

/// The hold on the GPU's memory clock, which only Windows takes: nothing to
/// load or give back.
#[derive(Debug, Default)]
pub(super) struct MemoryClock {}

impl MemoryClock {
    pub(super) fn new(_asked: bool) -> Self {
        Self {}
    }
}

/// Wait for something to scan out, and report what shape it is: its size, and
/// how many times a second it presents.
fn await_display(wanted: Option<&str>) -> Option<(u32, u32, u32)> {
    let began = lowlat_common::clock::Time::now();
    let mut said = false;
    loop {
        if let Some(shape) = crate::display::Display::shape_of_display(wanted) {
            return Some(shape);
        }
        if !said {
            said = true;
            lowlat_common::log_info!(
                "stream: nothing is scanning out, waiting for a display to come back"
            );
        }
        if lowlat_common::clock::elapsed_ms(began) >= DISPLAY_WAIT.as_secs_f64() * 1000.0 {
            return None;
        }
        std::thread::sleep(std::time::Duration::from_millis(250));
    }
}

/// Build the stream's device and encoder for `config` and run it until it
/// exits: the encoder that shares the capture's device where that is asked
/// for and the device can serve it, else the one that serves the display's
/// device.
pub(super) fn build(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: &Config,
    roster: &mut Roster,
    _own: &mut Own,
    _clock: &MemoryClock,
) -> Exit {
    if shared.portal.attended {
        return run_portal(shared, arrivals, config, roster);
    }
    run_direct(shared, arrivals, config, roster)
}

/// Which encoder can take frames from the device the display is on.
///
/// **A display and its encoder have to be on one device**, so this is read
/// from the display rather than configured. A machine with one card answers
/// the same thing every time and nothing about it is visible; a machine with
/// two answers differently depending on which screen is being captured, and
/// getting it wrong is an encoder that refuses every frame it is handed.
///
/// Anything that is not the vendor's own driver is served by the open stack,
/// including the open driver for the same hardware.
fn follow_display(config: &Config) -> Backend {
    let (backend, driver) = followed(config);
    if config.display {
        lowlat_common::log_info!(
            "stream: the display is on {}, encoding with {backend:?}",
            driver.as_deref().unwrap_or("a device that did not say")
        );
    }
    backend
}

/// [`follow_display`]'s answer, unsaid, with the driver that decided it. The
/// census asks it too, so the two cannot disagree about which encoder serves
/// the output.
fn followed(config: &Config) -> (Backend, Option<String>) {
    if !config.display {
        return (Backend::Open, None);
    }
    let driver = crate::display::Display::driver(config.output.as_deref());
    let backend = match driver.as_deref() {
        Some("nvidia") => Backend::Vendor,
        _ => Backend::Open,
    };
    (backend, driver)
}

/// The depth the conversion targets are allocated at, which must be the depth
/// the encoder was built for.
///
/// **One place, because the two are read separately and a disagreement is not
/// refused anywhere.** A target allocated at one depth and read at the other
/// has a consistent pitch and a consistent size; only the samples inside it
/// are the wrong width.
fn colour_of(config: &Config) -> lowlat_capture::convert::Depth {
    if config.ten_bit {
        lowlat_capture::convert::Depth::Ten
    } else {
        lowlat_capture::convert::Depth::Eight
    }
}

/// Whether the encoder of the output being captured codes full chroma at the
/// running depth, or which gate refused it.
///
/// **That output's encoder alone**, resolved as the run resolves it. A move
/// onto an output whose encoder cannot code full chroma drops it at that
/// rebuild, as a refused depth is dropped (D11), so asking every encoder this
/// host could select bought nothing and refused full chroma on any machine
/// with one such part lit, whichever output a guest watched. The refusal names
/// the gate, so a guest that asks is answered without an encoder being built
/// for a promise the device cannot keep. Checked once per run: a move is a new
/// run.
pub(super) fn chroma_census(config: &Config) -> Result<(), &'static str> {
    let ten_bit = config.ten_bit;
    // **A probe knob, loudly on purpose.** A mixed machine refuses the offer
    // by design, which makes the granted path unexercisable there; this opens
    // it for a measurement or a test and says so rather than pretending.
    if std::env::var("LOWLAT_PROBE_CENSUS").is_ok_and(|value| value == "pass") {
        lowlat_common::log_warn!("stream: the full-chroma census is forced open by a probe knob");
        return Ok(());
    }
    match config.backend {
        Some(Backend::Software) => Err("software requires 4:2:0"),
        Some(Backend::Vendor) => vendor_census(ten_bit),
        Some(Backend::Open) => open_census(config, ten_bit),
        None => {
            // **The third interface codes no full chroma on any part measured
            // here**, so preferring it is a refusal and the preference is the
            // gate. Asked before the device censuses, because it makes them
            // moot and it is the one answer that needs no device.
            if config.prefer_vulkan
                || std::env::var("LOWLAT_VULKAN_ENCODE").is_ok_and(|value| value == "1")
            {
                return Err("the third encoder, which no measured part serves full chroma");
            }
            match followed(config).0 {
                Backend::Software => Err("software requires 4:2:0"),
                Backend::Vendor => vendor_census(ten_bit),
                Backend::Open => open_census(config, ten_bit),
            }
        }
    }
}

/// The open backend, on the node it would encode the output through.
fn open_census(config: &Config, ten_bit: bool) -> Result<(), &'static str> {
    let Ok(runtime) = lowlat_encode::vaapi::Vaapi::load() else {
        return Err("the open runtime, which could not be loaded");
    };
    let named = open_node(config);
    let Ok(display) =
        lowlat_encode::vaapi::Display::open(&runtime, named.as_deref().unwrap_or(FIRST_NODE))
    else {
        return Err("the open encoder's node, which would not open");
    };
    if display.caps_444(ten_bit).is_err() {
        return Err("the open encoder on the output's node");
    }
    Ok(())
}

/// The node the open backend takes with no display to follow.
const FIRST_NODE: &std::ffi::CStr = c"/dev/dri/renderD128";

/// The render node the open backend encodes through: the one on the device
/// the display is on, or `None` with no display to follow, where
/// [`FIRST_NODE`] is as good an answer as any. The census asks it too.
fn open_node(config: &Config) -> Option<std::ffi::CString> {
    let node = crate::display::Display::render_node_of(config.output.as_deref())
        .filter(|_| config.display)?;
    std::ffi::CString::new(node.as_os_str().as_encoded_bytes()).ok()
}

/// The vendor backend, on the device it would encode with.
fn vendor_census(ten_bit: bool) -> Result<(), &'static str> {
    let Ok(cuda) = lowlat_encode::cuda::Cuda::load() else {
        // **Absent is not a refusal.** A machine without the vendor runtime
        // never selects that backend, so there is no part to fail the census.
        return Ok(());
    };
    let Ok(device) = cuda.any_device() else {
        return Ok(());
    };
    let Ok(compute) = cuda.retain_primary(&device) else {
        return Ok(());
    };
    let Ok(api) = lowlat_encode::nvenc::Api::load() else {
        return Ok(());
    };
    let Ok(session) = api.open_session(compute) else {
        return Ok(());
    };
    let Ok(caps) = session.caps(lowlat_encode::nvenc::Codec::H265) else {
        return Err("the vendor encoder, which would not report its capabilities");
    };
    if !caps.yuv444 || (ten_bit && !caps.ten_bit) {
        return Err("the vendor encoder, which codes no full chroma at this depth");
    }
    Ok(())
}

/// How many pictures the third encoder's ring holds.
///
/// The same figure as the other backends' target rotation: the conversion
/// writes the next picture while the previous one encodes, and the loop's
/// collect discipline never lets a slot be rewritten while an encode holds
/// it.
const VULKAN_SLOTS: usize = 4;

/// Run the stream on the encoder that shares the capture's device, or say
/// why it cannot.
///
/// **Nothing is what "follow the display instead" looks like from here.**
/// Every reason a device cannot serve this path is logged once and answered
/// with `None`, and the caller falls through to the pair that always could.
/// A device that can serve it and then fails building keeps its refusal:
/// masking a real fault with a slower path is how a rig measures the wrong
/// encoder.
fn run_vulkan(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: Config,
    roster: &mut Roster,
) -> Option<Exit> {
    let codec = match config.codec {
        Codec::H264 => lowlat_encode::vulkan::Codec::H264,
        Codec::H265 => lowlat_encode::vulkan::Codec::H265,
    };
    let depth = if config.ten_bit {
        lowlat_encode::vulkan::Depth::Ten
    } else {
        lowlat_encode::vulkan::Depth::Eight
    };
    // The display decides the size, exactly as on the other paths.
    let (width, height, refresh_hz) = match await_display(config.output.as_deref()) {
        Some(shape) => shape,
        None => {
            lowlat_common::log_warn!(
                "stream: nothing has been scanning out for {:.0}s",
                DISPLAY_WAIT.as_secs_f64()
            );
            return Some(Exit::NoDisplay);
        }
    };
    shared.publish_picture(width, height);
    let config = Config {
        width,
        height,
        fps: encoder_pace(shared, &config, refresh_hz),
        ..config
    };

    let node = match crate::display::Display::node_of(config.output.as_deref()) {
        Ok(node) => node,
        Err(error) => {
            lowlat_common::log_info!(
                "stream: no node for the vulkan encoder, following the display, {error}"
            );
            return None;
        }
    };
    let capture = match lowlat_capture::vulkan::Device::for_display_and_encode(&node) {
        Ok(device) => device,
        Err(error) => {
            lowlat_common::log_info!(
                "stream: the device does not open for encode, following the display, {error}"
            );
            return None;
        }
    };
    let Some((queue, family)) = capture.encode_queue() else {
        lowlat_common::log_info!("stream: the device has no encode queue, following the display");
        return None;
    };
    let device = match lowlat_encode::vulkan::Device::shared(capture.clone(), queue, family) {
        Ok(device) => device,
        Err(error) => {
            lowlat_common::log_info!(
                "stream: the encode interface refused the device, following the display, {error}"
            );
            return None;
        }
    };
    let caps = match device.caps_at(codec, depth) {
        Ok(caps) => caps,
        Err(error) => {
            lowlat_common::log_info!(
                "stream: the device does not encode over this interface, following the display, \
                 {error}"
            );
            return None;
        }
    };
    // **Asked of the interface rather than known here.** This backend codes no
    // full chroma on any part, and the refusal belongs where the pairing is
    // decided rather than three steps later where a target is allocated: left
    // to be discovered there it ends every guest on the stream, where falling
    // through to a backend that can code it costs nobody anything.
    if config.chroma_444 && !caps.chroma_444 {
        lowlat_common::log_info!(
            "stream: this interface codes no full chroma, following the display"
        );
        return None;
    }
    if !caps.shared_picture {
        // A copy stage between conversion and encode is not written, and
        // silently inserting one is exactly what this backend must not do.
        lowlat_common::log_info!(
            "stream: a copy stands between conversion and encode here, following the display"
        );
        return None;
    }

    // From here on the device said it could, so a failure is reported
    // rather than masked.
    let mut encoder = match device.encoder(
        &caps,
        width,
        height,
        start_bps(&config),
        config.fps,
        VULKAN_SLOTS,
    ) {
        Ok(encoder) => encoder,
        Err(error) => {
            lowlat_common::log_error!("stream: the vulkan encoder failed to build, {error}");
            return Some(Exit::Failed(status::ENCODER_UNAVAILABLE));
        }
    };
    encoder.set_quality_setting(config.quality);
    // **The floor only on this backend**, because the effort level is fixed
    // when the session is created and moving it is not what a live setting may
    // cost. What is asked for is logged; nothing here reports what was done
    // with it.
    lowlat_common::log_info!(
        "stream: quality={:?}, quantiser floor {}, no effort lever on this backend",
        config.quality,
        encoder.min_qp()
    );
    let mut targets = Vec::with_capacity(VULKAN_SLOTS);
    for slot in 0..VULKAN_SLOTS {
        let (Some(planes), Some(image)) = (encoder.planes(slot), encoder.source(slot)) else {
            lowlat_common::log_error!("stream: the encoder lends no planes for slot {slot}");
            return Some(Exit::Failed(status::ENCODER_UNAVAILABLE));
        };
        // **At the depth the encoder built its pictures for.** The target
        // descriptor is what tells the conversion which range constants to
        // use and what to quantise against, and nothing downstream re-reads
        // the depth from anywhere else: handed the eight-bit shorthand, a
        // ten-bit session converts against 255 and writes each result into the
        // low eight bits of a sixteen-bit sample. The encode succeeds, the
        // stream decodes, and every picture is dark and wrongly ranged.
        targets.push(lowlat_capture::convert::TargetRef::lent_to_encoder_at(
            image,
            planes,
            colour_of(&config),
        ));
    }
    let mut desktop = match crate::display::Display::open(
        VULKAN_SLOTS,
        colour_of(&config),
        config.chroma_444,
        config.output.as_deref(),
        config.convert,
        crate::display::Register::VulkanRing {
            node,
            width,
            height,
            device: capture,
            targets,
        },
    ) {
        Ok(desktop) => desktop,
        Err(error) => {
            lowlat_common::log_error!("stream: the display could not be opened, {error}");
            return Some(Exit::Failed(status::CAPTURE_UNAVAILABLE));
        }
    };
    // **The line above named the backend the display would have chosen, and
    // this one is what took the stream.** Nothing announced the third encoder
    // building, so a log could only be read for which encoder ran by the
    // shape of what the display was registered with -- which is describing
    // the system from something that merely correlates with it.
    lowlat_common::log_info!(
        "stream: the shared-device encoder took it instead, codec={:?} backend=Vulkan on {}",
        config.codec,
        device.name()
    );
    Some(encode_loop(
        shared,
        arrivals,
        config,
        roster,
        &mut encoder,
        Some(&mut desktop),
        None,
    ))
}

pub(super) fn render_nodes(
    root: &std::path::Path,
    preferred: Option<&std::path::Path>,
) -> Vec<std::path::PathBuf> {
    let mut nodes = Vec::new();
    if let Ok(entries) = std::fs::read_dir(root) {
        for entry in entries.flatten() {
            if entry
                .file_name()
                .to_str()
                .and_then(|name| name.strip_prefix("renderD"))
                .is_some_and(|number| {
                    !number.is_empty() && number.bytes().all(|c| c.is_ascii_digit())
                })
            {
                nodes.push(entry.path());
            }
        }
    }
    nodes.sort();
    if let Some(index) = nodes
        .iter()
        .position(|node| Some(node.as_path()) == preferred)
    {
        nodes[..=index].rotate_right(1);
    }
    nodes
}

fn run_direct(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: &Config,
    roster: &mut Roster,
) -> Exit {
    // **Resolved on every rebuild, not once.** A display can move to
    // another card while this is running, and the rebuild that follows it
    // is the only chance to build an encoder that can take its frames.
    let backend = match config.backend {
        Some(chosen) => chosen,
        None => follow_display(config),
    };

    lowlat_common::log_info!(
        "stream: encoding w={} h={} fps={} ceiling_mbps={:.1} codec={:?} backend={:?}",
        config.width,
        config.height,
        config.fps,
        config.configured_mbps,
        config.codec,
        backend
    );
    // **The third encoder is preferred only when asked, and never wins an
    // argument with a named backend.** A device that cannot serve it has
    // already logged why by the time this falls through to the pair that
    // always could.
    let prefer_vulkan = (config.prefer_vulkan
        || std::env::var("LOWLAT_VULKAN_ENCODE").is_ok_and(|value| value == "1"))
        && config.backend.is_none()
        && config.display;
    let vulkan_exit = if prefer_vulkan {
        run_vulkan(shared, arrivals, config.clone(), roster)
    } else {
        None
    };
    let exit = match vulkan_exit {
        Some(exit) => exit,
        None => match backend {
            Backend::Software => run_software(shared, arrivals, config.clone(), roster),
            Backend::Open => run_open(shared, arrivals, config.clone(), roster),
            Backend::Vendor => run_vendor(shared, arrivals, config.clone(), roster),
        },
    };
    // Retry only encoder setup and only after the ordinary preference
    // downgrade reaches the 8-bit H.264 baseline.
    if automatic_software(config, &exit) {
        lowlat_common::log_warn!("stream: hardware encoding unavailable, trying CPU H.264");
        run_software(shared, arrivals, config.clone(), roster)
    } else {
        exit
    }
}

// A portal may offer a DMA-BUF. If its layout cannot be imported on the
// encoder GPU the same monitor can supply NV12. Auto tries this codec
// before the outer loop drops HEVC and tries H.264. Only H.264 has a CPU
// implementation. A named encoder remains a pin.
pub(super) fn portal_encoders(
    backend: Option<Backend>,
    codec: Codec,
    nvidia: bool,
) -> &'static [Backend] {
    use Backend::{Open, Software, Vendor};
    match backend {
        Some(Vendor) => &[Vendor],
        Some(Open) => &[Open],
        Some(Software) => &[Software],
        None => match (nvidia, codec) {
            (true, Codec::H264) => &[Vendor, Open, Software],
            (true, Codec::H265) => &[Vendor, Open],
            (false, Codec::H264) => &[Open, Software],
            (false, Codec::H265) => &[Open],
        },
    }
}

// A grant already supplies the effective refresh and the encoder limit.
// A zero DRM refresh here means there is no physical output to query.
pub(super) fn encoder_pace(shared: &Shared, config: &Config, refresh_hz: u32) -> u32 {
    if shared.portal.attended {
        config.fps
    } else {
        settle_pace(shared, shared.asked_fps(), refresh_hz)
    }
}

fn run_portal(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: &Config,
    roster: &mut Roster,
) -> Exit {
    let nvidia = std::path::Path::new("/dev/nvidiactl").exists();
    let mut exit = Exit::Failed(status::ENCODER_UNAVAILABLE);
    for &backend in portal_encoders(config.backend, config.codec, nvidia) {
        // Never keep the authorization alive across a potentially blocking
        // encoder call. Disconnect must shut down the source immediately.
        let Some(grant) = shared.portal.current() else {
            return Exit::Failed(status::CAPTURE_UNAVAILABLE);
        };
        let Ok(source) = grant.apply_size() else {
            return Exit::Failed(status::CAPTURE_UNAVAILABLE);
        };
        let candidate = Config {
            backend: Some(backend),
            width: source.width,
            height: source.height,
            fps: settle_pace(
                shared,
                grant.select_encoder(backend == Backend::Software),
                source.refresh,
            ),
            ..config.clone()
        };
        drop(grant);
        lowlat_common::log_info!(
            "stream: portal {}x{} at {} fps, codec={:?} backend={backend:?}",
            candidate.width,
            candidate.height,
            candidate.fps,
            candidate.codec
        );
        exit = match backend {
            Backend::Vendor => run_vendor(shared, arrivals, candidate, roster),
            Backend::Open => run_open(shared, arrivals, candidate, roster),
            Backend::Software => run_software(shared, arrivals, candidate, roster),
        };
        if !matches!(
            exit,
            Exit::Failed(
                status::ENCODER_UNAVAILABLE | status::ENCODER_CAPABILITIES | status::ENCODE_FAILED
            )
        ) {
            break;
        }
        if exit == Exit::Failed(status::ENCODE_FAILED) {
            // A new encoder has no references from the previous device.
            for guest in &mut roster.guests {
                guest.mark_skipping();
            }
            shared.epoch.fetch_add(1, Ordering::Release);
        }
        lowlat_common::log_warn!("stream: portal encoder {backend:?} failed, {exit:?}");
    }
    exit
}

pub(super) fn automatic_software(config: &Config, exit: &Exit) -> bool {
    config.backend.is_none()
        && config.codec == Codec::H264
        && !config.ten_bit
        && !config.chroma_444
        && matches!(
            exit,
            Exit::Failed(status::ENCODER_UNAVAILABLE | status::ENCODER_CAPABILITIES)
        )
}

fn run_software(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    mut config: Config,
    roster: &mut Roster,
) -> Exit {
    use lowlat_encode::software::{Encoder, MAX_FPS};
    config.backend = Some(Backend::Software);
    let refresh = if config.display {
        let Some((width, height, hz)) = await_display(config.output.as_deref()) else {
            return Exit::Failed(status::CAPTURE_UNAVAILABLE);
        };
        config.width = width;
        config.height = height;
        hz
    } else {
        0
    };
    shared.publish_picture(config.width, config.height);
    if !shared.portal.attended {
        config.fps = settle_pace(
            shared,
            paced(shared.asked_fps(), refresh).min(MAX_FPS),
            refresh,
        );
    }
    let mut encoder =
        match Encoder::new(config.width, config.height, config.fps, start_bps(&config)) {
            Ok(encoder) => encoder,
            Err(error) => {
                lowlat_common::log_error!("stream: software H.264 unavailable: {error}");
                return Exit::Failed(status::ENCODER_CAPABILITIES);
            }
        };
    let mut desktop = if config.display {
        match crate::display::Display::open(
            2,
            colour_of(&config),
            false,
            config.output.as_deref(),
            config.convert,
            crate::display::Register::Software,
        ) {
            Ok(desktop) => Some(desktop),
            Err(error) => {
                lowlat_common::log_error!("stream: CPU capture could not be opened: {error}");
                return Exit::Failed(status::CAPTURE_UNAVAILABLE);
            }
        }
    } else {
        None
    };
    lowlat_common::log_info!(
        "stream: OpenH264 {}x{} at {} fps",
        config.width,
        config.height,
        config.fps
    );
    encode_loop(
        shared,
        arrivals,
        config,
        roster,
        &mut encoder,
        desktop.as_mut(),
        None,
    )
}

fn portal_gpu(
    shared: &Shared,
    config: &Config,
    node: impl FnOnce() -> Option<std::path::PathBuf>,
    register: crate::display::Register<'_>,
) -> Option<crate::display::PortalGpu> {
    if !shared.portal.attended || !shared.portal.current()?.offers_dma() {
        return None;
    }
    let node = node()?;
    crate::display::PortalGpu::new(&node, (config.width, config.height), ENCODE_DEPTH, register)
        .map_err(|error| {
            lowlat_common::log_warn!(
                "stream: cannot register portal surfaces on {}: {error}",
                node.display()
            )
        })
        .ok()
}

fn run_open(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: Config,
    roster: &mut Roster,
) -> Exit {
    // **The size the display settled on, before anything is built for it.**
    // Same rule as the vendor path: a display decides its own size and
    // everything downstream has to be told the same answer.
    let (width, height, refresh_hz) = if config.display {
        match await_display(config.output.as_deref()) {
            Some(shape) => {
                if (shape.0, shape.1) != (config.width, config.height) {
                    lowlat_common::log_info!(
                        "stream: the display is {}x{}, not the configured {}x{}; following it",
                        shape.0,
                        shape.1,
                        config.width,
                        config.height
                    );
                }
                shape
            }
            None => {
                lowlat_common::log_warn!(
                    "stream: nothing has been scanning out for {:.0}s",
                    DISPLAY_WAIT.as_secs_f64()
                );
                return Exit::NoDisplay;
            }
        }
    } else {
        (config.width, config.height, 0)
    };
    shared.publish_picture(width, height);
    let config = Config {
        width,
        height,
        fps: encoder_pace(shared, &config, refresh_hz),
        ..config
    };

    let level_idc = if shared.portal.attended {
        let Some(level) = portal_level(config.codec, width, height, config.fps) else {
            return Exit::Failed(status::ENCODER_CAPABILITIES);
        };
        level
    } else {
        match config.codec {
            Codec::H264 => H264_LEVEL,
            Codec::H265 => H265_LEVEL,
        }
    };
    let (codec, params) = match config.codec {
        Codec::H264 => (
            lowlat_encode::vaapi::Codec::H264,
            lowlat_encode::vaapi::Params::H264(lowlat_encode::h264::Params {
                width: config.width,
                height: config.height,
                fps: config.fps,
                level_idc,
                log2_max_frame_num_minus4: 4,
                log2_max_poc_lsb_minus4: 4,
                max_num_ref_frames: 1,
            }),
        ),
        Codec::H265 => (
            lowlat_encode::vaapi::Codec::H265,
            lowlat_encode::vaapi::Params::H265(lowlat_encode::h265::Params {
                width: config.width,
                height: config.height,
                fps: config.fps,
                level_idc,
                log2_max_poc_lsb_minus4: 4,
                max_num_ref_frames: 1,
                transform_depth: lowlat_encode::h265::TRANSFORM_HIERARCHY_DEPTH,
                bit_depth_minus8: if config.ten_bit { 2 } else { 0 },
                chroma_444: config.chroma_444,
            }),
        ),
    };
    let Ok(runtime) = lowlat_encode::vaapi::Vaapi::load() else {
        lowlat_common::log_error!("stream: VA-API runtime unavailable");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    // Prefer the display GPU for zero-copy capture. On hybrid machines the
    // first node may only decode, even when a second GPU can encode.
    let local = config
        .display
        .then(|| crate::display::Display::render_node_of(config.output.as_deref()))
        .flatten();
    let mut opened = false;
    let candidate = render_nodes(std::path::Path::new("/dev/dri"), local.as_deref())
        .into_iter()
        .find_map(|node| {
            let name = std::ffi::CString::new(node.as_os_str().as_encoded_bytes()).ok()?;
            let display = lowlat_encode::vaapi::Display::open(&runtime, &name).ok()?;
            opened = true;
            let caps = if config.chroma_444 {
                display.caps_444(config.ten_bit)
            } else {
                display.caps_at(codec, config.ten_bit)
            }
            .ok()?;
            lowlat_common::log_info!("stream: VA-API encoding on {}", node.display());
            if local.as_ref().is_some_and(|device| device != &node) {
                lowlat_common::log_warn!(
                    "stream: VA-API needs a different GPU, cross-device import required"
                );
            }
            Some((display, caps, node))
        });
    let Some((display, caps, render_node)) = candidate else {
        lowlat_common::log_error!("stream: no VA-API render node can encode codec={codec:?}");
        return Exit::Failed(if opened {
            status::ENCODER_CAPABILITIES
        } else {
            status::ENCODER_UNAVAILABLE
        });
    };
    let Ok(context) = display.create_context(caps, config.width, config.height, ENCODE_DEPTH)
    else {
        lowlat_common::log_error!("stream: encode context could not be created");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    // The registered targets outlive the encoder, including early exits.
    let mut portal_targets;
    let Ok(mut encoder) = context.encoder(params, start_bps(&config)) else {
        lowlat_common::log_error!("stream: encoder could not be configured");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    encoder.set_quality_setting(config.quality);
    // **What was asked for, not what the device did.** Nothing in this
    // interface reports whether a driver honoured either lever, and one
    // measured here takes the quantiser floor on one codec and ignores it on
    // the other, so this is a record of the request.
    lowlat_common::log_info!(
        "stream: quality={:?}, quantiser floor {}, effort {} of {}",
        config.quality,
        encoder.min_qp(),
        encoder.quality(),
        caps.quality_range
    );
    let mut desktop = if config.display {
        match crate::display::Display::open(
            ENCODE_DEPTH,
            colour_of(&config),
            config.chroma_444,
            config.output.as_deref(),
            config.convert,
            crate::display::Register::Open(&display),
        ) {
            Ok(desktop) => Some(desktop),
            Err(error) => {
                lowlat_common::log_error!("stream: the display could not be opened, {error}");
                return Exit::Failed(status::CAPTURE_UNAVAILABLE);
            }
        }
    } else {
        None
    };
    portal_targets = portal_gpu(
        shared,
        &config,
        || Some(render_node),
        crate::display::Register::Open(&display),
    );
    encode_loop_with_gpu(
        shared,
        arrivals,
        config,
        roster,
        &mut encoder,
        desktop.as_mut(),
        None,
        portal_targets.as_mut(),
    )
}

fn run_vendor(
    shared: &Arc<Shared>,
    arrivals: &mpsc::Receiver<Join>,
    config: Config,
    roster: &mut Roster,
) -> Exit {
    let Ok(cuda) = lowlat_encode::cuda::Cuda::load() else {
        lowlat_common::log_error!("stream: compute runtime unavailable, nothing will encode");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    let Ok(device) = cuda.any_device() else {
        lowlat_common::log_error!("stream: no compute device");
        return Exit::Failed(status::ENCODER_CAPABILITIES);
    };
    let Ok(compute) = cuda.retain_primary(&device) else {
        lowlat_common::log_error!("stream: compute context could not be retained");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    let Ok(api) = lowlat_encode::nvenc::Api::load() else {
        lowlat_common::log_error!("stream: encoder runtime unavailable");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    let Ok(session) = api.open_session(compute) else {
        lowlat_common::log_error!("stream: encode session could not be opened");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    // **The display decides the picture size when it is the source.** The
    // encoder is created before the source exists and its registration fixes
    // the shape, so asking the display first is the only way the two agree.
    let (width, height, refresh_hz) = if config.display {
        // **A display that is asleep is the ordinary case for this product,
        // not a fault.** Somebody connecting to a machine whose screen has
        // powered down is most of what remote access is for, so it is waited
        // for rather than refused. The wait is bounded because the only thing
        // that wakes a blanked display is somebody at the desk, and a guest
        // held indefinitely on a machine nobody is at learns nothing.
        match await_display(config.output.as_deref()) {
            Some(shape) => {
                if (shape.0, shape.1) != (config.width, config.height) {
                    lowlat_common::log_info!(
                        "stream: the display is {}x{}, not the configured {}x{}; following it",
                        shape.0,
                        shape.1,
                        config.width,
                        config.height
                    );
                }
                shape
            }
            None => {
                lowlat_common::log_warn!(
                    "stream: nothing has been scanning out for {:.0}s",
                    DISPLAY_WAIT.as_secs_f64()
                );
                return Exit::NoDisplay;
            }
        }
    } else {
        (config.width, config.height, 0)
    };
    // **Said once the size is settled and before any guest is seated.** It is
    // the coordinate space a peer's absolute input is expressed in, so a guest
    // that seated against the configured numbers would place every position
    // scaled by the ratio between the two.
    shared.publish_picture(width, height);
    // **And the configuration follows it too, from here down.** Everything
    // below this line that asks the configuration how big the picture is has
    // to get the same answer the display gave, or it judges the picture
    // against a rectangle the picture is not in. The pointer did exactly that:
    // it was tested for being inside the stream against the configured size,
    // so on a display larger than it, every update from the part of the screen
    // beyond those bounds was dropped and a guest kept whatever shape it last
    // had.
    let config = Config {
        width,
        height,
        fps: encoder_pace(shared, &config, refresh_hz),
        ..config
    };
    // The registered targets outlive the encoder, including early exits.
    let mut portal_targets;
    let Ok(mut encoder) = session.initialize(
        &cuda,
        lowlat_encode::nvenc::Config {
            codec: match config.codec {
                Codec::H264 => lowlat_encode::nvenc::Codec::H264,
                Codec::H265 => lowlat_encode::nvenc::Codec::H265,
            },
            width,
            height,
            fps: config.fps,
            bitrate_bps: start_bps(&config),
            min_qp: config.quality.min_qp(),
            thorough: config.quality.thorough(),
            // Full chroma is granted per session, never configured; the
            // census that gates it already ran before this encoder exists.
            chroma: if config.chroma_444 {
                lowlat_encode::nvenc::Chroma::Yuv444
            } else {
                lowlat_encode::nvenc::Chroma::Yuv420
            },
            depth: if config.ten_bit {
                lowlat_encode::nvenc::Depth::Ten
            } else {
                lowlat_encode::nvenc::Depth::Eight
            },
        },
    ) else {
        lowlat_common::log_error!("stream: encoder could not be configured");
        return Exit::Failed(status::ENCODER_UNAVAILABLE);
    };
    lowlat_common::log_info!(
        "stream: quality={:?}, quantiser floor {}",
        config.quality,
        config.quality.min_qp()
    );
    let mut desktop = if config.display {
        match crate::display::Display::open(
            lowlat_encode::nvenc::IN_FLIGHT,
            colour_of(&config),
            config.chroma_444,
            config.output.as_deref(),
            config.convert,
            crate::display::Register::Vendor(&encoder),
        ) {
            Ok(desktop) => Some(desktop),
            Err(error) => {
                lowlat_common::log_error!("stream: the display could not be opened, {error}");
                return Exit::Failed(status::ENCODER_UNAVAILABLE);
            }
        }
    } else {
        None
    };
    portal_targets = portal_gpu(
        shared,
        &config,
        || {
            render_nodes(std::path::Path::new("/dev/dri"), None)
                .into_iter()
                .find(|node| {
                    let Some(name) = node.file_name() else {
                        return false;
                    };
                    let sys = std::path::Path::new("/sys/class/drm")
                        .join(name)
                        .join("device");
                    sys.canonicalize()
                        .ok()
                        .and_then(|p| {
                            p.file_name()?
                                .to_str()
                                .map(|s| s.eq_ignore_ascii_case(device.address().as_str()))
                        })
                        .unwrap_or(false)
                })
        },
        crate::display::Register::Vendor(&encoder),
    );
    encode_loop_with_gpu(
        shared,
        arrivals,
        config,
        roster,
        &mut encoder,
        desktop.as_mut(),
        None,
        portal_targets.as_mut(),
    )
}

/// The lowest level each codec has that carries 1080p60, which is 4.2 on the
/// first and 4.1 on the second. **They are written on different scales**: ten
/// times the level number on the first, thirty on the second. Writing the
/// first codec's scale into the second declares level 1.4, which is far below
/// what this resolution needs, and a strict decoder refuses the stream.
const H264_LEVEL: u32 = 42;
const H265_LEVEL: u32 = 123;

// VA-API takes a host-supplied level in both the sequence headers and
// the driver parameters. Select the minimum picture/rate level at least
// as high as the historical 1080p60 defaults (H.264 A.3, H.265 A.4).
pub(super) fn portal_level(codec: Codec, width: u32, height: u32, fps: u32) -> Option<u32> {
    // (level_idc, maximum picture size, maximum units per second).
    // AVC counts 16x16 macroblocks, HEVC counts coded luma samples.
    let (w, h, limits): (u32, u32, &[(u32, u64, u64)]) = match codec {
        Codec::H264 => (
            width.div_ceil(16),
            height.div_ceil(16),
            &[
                (H264_LEVEL, 8_704, 522_240),
                (50, 22_080, 589_824),
                (51, 36_864, 983_040),
                (52, 36_864, 2_073_600),
                (60, 139_264, 4_177_920),
                (61, 139_264, 8_355_840),
                (62, 139_264, 16_711_680),
            ],
        ),
        Codec::H265 => {
            let (w, h) = lowlat_encode::h265::coded_size(width, height);
            (
                w,
                h,
                &[
                    (H265_LEVEL, 2_228_224, 133_693_440),
                    (150, 8_912_896, 267_386_880),
                    (153, 8_912_896, 534_773_760),
                    (156, 8_912_896, 1_069_547_520),
                    (180, 35_651_584, 1_069_547_520),
                    (183, 35_651_584, 2_139_095_040),
                    (186, 35_651_584, 4_278_190_080),
                ],
            )
        }
    };
    let units = u64::from(w) * u64::from(h);
    let axis = u64::from(w.max(h));
    limits.iter().find_map(|&(level, size, rate)| {
        (units <= size && axis * axis <= 8 * size && units * u64::from(fps) <= rate)
            .then_some(level)
    })
}

impl FromDevice for lowlat_encode::nvenc::Encoder<'_> {
    const NAME: Option<&'static str> = Some("nvenc");

    fn submit_from_device(
        &mut self,
        registration: &crate::display::Registration,
        force_keyframe: bool,
    ) -> bool {
        // **A registration made for the other backend is refused, not
        // reinterpreted.** It names an object this runtime has never heard of.
        let crate::display::Registration::Vendor { input, .. } = registration else {
            return false;
        };
        self.submit_registered(input, force_keyframe).is_ok()
    }
}

impl FromDevice for lowlat_encode::vaapi::Encoder<'_> {
    const NAME: Option<&'static str> = Some("vaapi");

    fn submit_from_device(
        &mut self,
        registration: &crate::display::Registration,
        force_keyframe: bool,
    ) -> bool {
        let crate::display::Registration::Open { surface } = registration else {
            return false;
        };
        self.submit_registered(*surface, force_keyframe).is_ok()
    }
}

impl FromDevice for lowlat_encode::vulkan::Encoder<'_> {
    const NAME: Option<&'static str> = Some("vulkan");

    fn submit_from_device(
        &mut self,
        registration: &crate::display::Registration,
        force_keyframe: bool,
    ) -> bool {
        let crate::display::Registration::Vulkan { slot } = registration else {
            return false;
        };
        // The conversion wrote the slot and handed it over in the layout
        // this encoder reads; the written entry point is what honours that.
        self.submit_written(*slot, force_keyframe).is_ok()
    }
}
impl FromDevice for lowlat_encode::software::Encoder {
    const NAME: Option<&'static str> = Some("software");

    fn submit_display(
        &mut self,
        desktop: &crate::display::Display,
        force_keyframe: bool,
    ) -> Result<bool, crate::display::Error> {
        if !self.can_submit() {
            return Ok(false);
        }
        let (y, uv) = desktop.read_nv12()?;
        self.submit_nv12(y, uv, force_keyframe)
            .map(|()| true)
            .map_err(|_| crate::display::Error::Register)
    }

    fn submit_from_device(&mut self, _: &crate::display::Registration, _: bool) -> bool {
        false
    }
}
