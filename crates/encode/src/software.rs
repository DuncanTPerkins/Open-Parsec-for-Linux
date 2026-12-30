//! H.264 fallback. A single worker owns the codec and accepts at most two
//! outstanding pictures. The capture thread never waits for the CPU encoder.
use crate::Poll;
use lowlat_capture::{Frame, Plane};
use openh264::encoder::{
    BitRate, Complexity, Encoder as Codec, EncoderConfig, FrameRate, FrameType, RateControlMode,
    UsageType, VuiConfig,
};
use openh264::formats::YUVSlices;
use openh264::{OpenH264API, Timestamp};
use std::io::{self, Error, ErrorKind};
use std::sync::mpsc::{self, Receiver, SyncSender, TryRecvError};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

pub const MAX_FPS: u32 = 60;
const DEPTH: usize = 2;
const TIMEOUT: Duration = Duration::from_secs(3);

#[derive(Debug)]
struct Picture {
    y: Vec<u8>,
    uv: Vec<u8>,
    idr: bool,
    bps: u32,
}

type Unit = (Vec<u8>, bool);

#[derive(Debug)]
pub struct Encoder {
    width: usize,
    height: usize,
    bps: u32,
    input: Option<SyncSender<Picture>>,
    output: Receiver<io::Result<Unit>>,
    worker: Option<JoinHandle<()>>,
    pending: usize,
    last_progress: Instant,
    bytes: Vec<u8>,
}

fn invalid() -> Error {
    Error::new(
        ErrorKind::InvalidInput,
        "invalid software H.264 frame or configuration",
    )
}

fn rate(bps: u32) -> u32 {
    // Bound arithmetic inside OpenH264 even for a large hardware preset.
    bps.clamp(64_000, 100_000_000)
}

fn set_rate(codec: &mut Codec, previous: u32, bps: u32) -> io::Result<()> {
    use openh264_sys2::{
        ENCODER_OPTION_BITRATE, ENCODER_OPTION_MAX_BITRATE, SBitrateInfo, SPATIAL_LAYER_0,
        SPATIAL_LAYER_ALL,
    };
    let target = (ENCODER_OPTION_BITRATE, SPATIAL_LAYER_ALL);
    let ceiling = (ENCODER_OPTION_MAX_BITRATE, SPATIAL_LAYER_0);
    // SetOption checks the target against the per-layer ceiling at each
    // step. Raise the ceiling first on recovery, lower the target first on loss.
    let changes = if bps > previous {
        [ceiling, target]
    } else {
        [target, ceiling]
    };
    for (option, layer) in changes {
        let mut setting = SBitrateInfo {
            iLayer: layer,
            iBitrate: i32::try_from(bps).map_err(|_| invalid())?,
        };
        // SAFETY: only the worker accesses this initialized codec. Both
        // bitrate options read SBitrateInfo synchronously and retain no pointer.
        let code = unsafe {
            codec
                .raw_api()
                .set_option(option, (&raw mut setting).cast())
        };
        if code != 0 {
            return Err(Error::other("OpenH264 refused the bitrate"));
        }
    }
    Ok(())
}

fn worker(
    mut codec: Codec,
    (w, h): (usize, usize),
    mut rate: u32,
    input: Receiver<Picture>,
    output: SyncSender<io::Result<Unit>>,
) -> io::Result<()> {
    let mut u = vec![0; w * h / 4];
    let mut v = vec![0; u.len()];
    let started = Instant::now();
    let mut initialized = false;
    for next in input {
        if initialized && rate != next.bps {
            set_rate(&mut codec, rate, next.bps)?;
            rate = next.bps;
        }
        if initialized && next.idr {
            codec.force_intra_frame();
        }
        for ((blue, red), pair) in u.iter_mut().zip(&mut v).zip(next.uv.chunks_exact(2)) {
            *blue = pair[0];
            *red = pair[1];
        }
        let yuv = YUVSlices::new((&next.y, &u, &v), (w, h), (w, w / 2, w / 2));
        let stamp = Timestamp::from_millis(started.elapsed().as_millis().try_into().unwrap_or(0));
        let unit = codec.encode_at(&yuv, stamp).map_err(Error::other)?;
        let idr = unit.frame_type() == FrameType::IDR;
        let data = if unit.frame_type() == FrameType::Skip {
            Vec::new()
        } else {
            unit.to_vec()
        };
        if (data.is_empty() && unit.frame_type() != FrameType::Skip)
            || ((!initialized || next.idr) && !idr)
        {
            return Err(Error::other("OpenH264 produced no usable access unit"));
        }
        initialized = true;
        if output.send(Ok((data, idr))).is_err() {
            break;
        }
    }
    Ok(())
}

impl Encoder {
    pub fn new(width: u32, height: u32, fps: u32, bitrate_bps: u32) -> io::Result<Self> {
        if width.min(height) < 16
            || width.max(height) > 3840
            || width.min(height) > 2160
            || (width | height) & 1 != 0
            || !(1..=MAX_FPS).contains(&fps)
        {
            return Err(invalid());
        }
        let (width, height) = (width as usize, height as usize);
        let bps = rate(bitrate_bps);
        let config = EncoderConfig::new()
            .usage_type(UsageType::ScreenContentRealTime)
            .complexity(Complexity::Low)
            .adaptive_quantization(false)
            .background_detection(false)
            .skip_frames(true)
            .rate_control_mode(RateControlMode::Bitrate)
            .bitrate(BitRate::from_bps(bps))
            .max_frame_rate(FrameRate::from_hz(fps as f32))
            .vui(if lowlat_common::full_range() {
                VuiConfig::bt709_full()
            } else {
                VuiConfig::bt709()
            });
        let codec =
            Codec::with_api_config(OpenH264API::from_source(), config).map_err(Error::other)?;
        let (input, frames) = mpsc::sync_channel(DEPTH);
        let (results, output) = mpsc::sync_channel(DEPTH);
        let thread = thread::Builder::new()
            .name("cpu-h264".into())
            .spawn(move || {
                if let Err(error) = worker(codec, (width, height), bps, frames, results.clone()) {
                    let _ = results.try_send(Err(error));
                }
            })?;
        Ok(Self {
            width,
            height,
            bps,
            input: Some(input),
            output,
            worker: Some(thread),
            pending: 0,
            last_progress: Instant::now(),
            bytes: Vec::new(),
        })
    }

    pub fn can_submit(&self) -> bool {
        self.pending < DEPTH
    }

    /// Accept the tightly packed planes returned by Vulkan or GL readback.
    pub fn submit_nv12(&mut self, y: Vec<u8>, uv: Vec<u8>, idr: bool) -> io::Result<()> {
        if y.len() != self.width * self.height || uv.len() != y.len() / 2 {
            return Err(invalid());
        }
        if !self.can_submit() {
            return Err(ErrorKind::WouldBlock.into());
        }
        self.input
            .as_ref()
            .ok_or(ErrorKind::BrokenPipe)?
            .try_send(Picture {
                y,
                uv,
                idr,
                bps: self.bps,
            })
            .map_err(|_| Error::from(ErrorKind::BrokenPipe))?;
        if self.pending == 0 {
            self.last_progress = Instant::now();
        }
        self.pending += 1;
        Ok(())
    }
}

impl crate::Encoder for Encoder {
    type Error = Error;

    fn submit(&mut self, frame: &Frame<'_>, idr: bool) -> io::Result<()> {
        if (frame.width as usize, frame.height as usize) != (self.width, self.height) {
            return Err(invalid());
        }
        // Back pressure can last several ticks on a high-resolution share.
        // Avoid copying both planes if the worker cannot take a picture.
        if !self.can_submit() {
            return Err(ErrorKind::WouldBlock.into());
        }
        let copy = |plane: Plane<'_>, rows: usize| {
            let mut packed = Vec::with_capacity(self.width * rows);
            if plane.stride < self.width || plane.bytes.len() / plane.stride < rows {
                return Err(invalid());
            }
            for row in plane.bytes.chunks_exact(plane.stride).take(rows) {
                packed.extend_from_slice(&row[..self.width]);
            }
            Ok(packed)
        };
        self.submit_nv12(
            copy(frame.luma, self.height)?,
            copy(frame.chroma, self.height / 2)?,
            idr,
        )
    }

    fn poll(&mut self) -> io::Result<Poll<'_>> {
        match self.output.try_recv() {
            Ok(unit) => {
                let (bytes, keyframe) = unit?;
                self.bytes = bytes;
                self.pending -= 1;
                self.last_progress = Instant::now();
                Ok(Poll::Ready {
                    bitstream: &self.bytes,
                    keyframe,
                })
            }
            Err(TryRecvError::Disconnected) => Err(ErrorKind::BrokenPipe.into()),
            Err(TryRecvError::Empty)
                if self.pending > 0 && self.last_progress.elapsed() >= TIMEOUT =>
            {
                Err(ErrorKind::TimedOut.into())
            }
            Err(TryRecvError::Empty) => Ok(Poll::Pending),
        }
    }

    fn reconfigure(&mut self, bitrate_bps: u32) -> io::Result<()> {
        self.bps = rate(bitrate_bps);
        Ok(())
    }
}

impl Drop for Encoder {
    fn drop(&mut self) {
        // Close the input before waiting. A hung native call cannot be forcibly
        // cancelled safely. Its thread owns all data and may finish independently.
        self.input.take();
        if let Some(worker) = self.worker.take() {
            let until = Instant::now() + Duration::from_millis(250);
            while !worker.is_finished() && Instant::now() < until {
                thread::sleep(Duration::from_millis(1));
            }
            if worker.is_finished() {
                let _ = worker.join();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Encoder as _;
    use lowlat_capture::synthetic::Synthetic;
    use openh264::{decoder::Decoder, formats::YUVSource};

    fn collect(encoder: &mut Encoder) -> Unit {
        let start = Instant::now();
        loop {
            match encoder.poll().unwrap() {
                Poll::Ready {
                    bitstream,
                    keyframe,
                } => return (bitstream.to_vec(), keyframe),
                Poll::Pending => {
                    assert!(start.elapsed() < TIMEOUT);
                    thread::yield_now();
                }
            }
        }
    }

    #[test]
    fn synthetic_roundtrip_refresh_and_bitrate_change() {
        let mut encoder = Encoder::new(320, 240, 30, 1_200_000).unwrap();
        let mut decoder = Decoder::new().unwrap();
        let mut source = Synthetic::new(320, 240);
        for index in 0..6 {
            if index == 2 {
                encoder.reconfigure(750_000).unwrap();
            }
            encoder.submit(&source.acquire(), index == 4).unwrap();
            let (bytes, idr) = collect(&mut encoder);
            assert_eq!(idr, index == 0 || index == 4);
            if index == 4 {
                // A new client can start decoding at this requested refresh.
                decoder = Decoder::new().unwrap();
            }
            let decoded = decoder
                .decode(&bytes)
                .unwrap()
                .expect("decodable access unit");
            assert_eq!(decoded.dimensions(), (320, 240));
        }
    }

    #[test]
    fn rate_pressure_allows_a_fresh_decoder_to_join() {
        let mut encoder = Encoder::new(640, 360, 60, 64_000).unwrap();
        let mut source = Synthetic::with_detail(640, 360, 256);
        for index in 0..24 {
            encoder.submit(&source.acquire(), false).unwrap();
            let (bytes, _) = collect(&mut encoder);
            if index == 0 {
                assert!(!bytes.is_empty());
            }
        }
        encoder.reconfigure(8_000_000).unwrap();
        encoder.submit(&source.acquire(), true).unwrap();
        let (bytes, idr) = collect(&mut encoder);
        assert!(idr);
        let mut decoder = Decoder::new().unwrap();
        assert!(decoder.decode(&bytes).unwrap().is_some());
    }

    #[test]
    fn bounded_nv12_readback_and_drop_with_queued_frames() {
        let mut encoder = Encoder::new(320, 240, 60, 2_000_000).unwrap();
        assert!(
            encoder
                .submit_nv12(vec![0; 320 * 240], Vec::new(), true)
                .is_err()
        );
        for index in 0..DEPTH {
            encoder
                .submit_nv12(vec![64; 320 * 240], vec![128; 320 * 120], index == 0)
                .unwrap();
        }
        assert!(!encoder.can_submit());
        assert_eq!(
            encoder
                .submit_nv12(vec![0; 320 * 240], vec![128; 320 * 120], false)
                .unwrap_err()
                .kind(),
            ErrorKind::WouldBlock
        );
        let (bytes, idr) = collect(&mut encoder);
        assert!(idr && !bytes.is_empty());
        assert!(encoder.can_submit());
        drop(encoder);
    }

    #[test]
    fn refuses_invalid_shapes_and_rate() {
        for (w, h, fps) in [
            (0, 0, 30),
            (321, 240, 30),
            (3840, 2162, 60),
            (320, 240, 0),
            (320, 240, 61),
        ] {
            assert!(Encoder::new(w, h, fps, 1_000_000).is_err());
        }
    }

    #[test]
    fn stalled_worker_times_out() {
        let mut encoder = Encoder::new(320, 240, 30, 1_000_000).unwrap();
        encoder.pending = 1;
        encoder.last_progress = Instant::now() - TIMEOUT;
        assert_eq!(encoder.poll().unwrap_err().kind(), ErrorKind::TimedOut);
    }
}
