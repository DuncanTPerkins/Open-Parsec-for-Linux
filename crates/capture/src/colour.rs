//! What the framebuffer's numbers mean, when they are not plain SDR.
//!
//! **An HDR desktop is not stored the way it is sent.** A compositor may draw
//! the finished signal, or draw something in between and leave the display
//! engine to finish it on the way to the connector: a curve and a matrix on
//! the plane, another curve on the controller. The capture reads the picture
//! before any of that, so the same desktop can sit in the framebuffer in more
//! than one encoding and nothing about the buffer says which. Read as plain
//! SDR, every one of them looks washed out.
//!
//! So the display engine's own steps are read from the kernel and replayed.
//! What comes out is the signal the connector carries, whose encoding *is*
//! stated, by the connector's properties; from there one conversion gives the
//! SDR picture a peer expects. A desktop that is not HDR has no steps, and
//! its picture is passed through untouched.

use std::collections::HashMap;
use std::os::fd::AsFd;

use crate::scanout::Card;

/// The words the shader reads: a count, the steps, then their tables.
pub(crate) const WORDS: usize = 64 * 1024;
/// How many words describe one step.
const STEP_WORDS: usize = 16;
/// More steps than any display engine here has.
const STEPS: usize = 32;

/// SDR white and black where no session says: the broadcast reference in nits,
/// and zero.
const LEVELS: (u32, u32) = (203, 0);

/// The brightest the HDR curve can say, in nits.
const PQ_PEAK: f32 = 10_000.0;
/// Linear light relative to the compositor's SDR reference white.
/// At this knee reference white maps to 0.8, leaving room for specular detail.
const HDR_KNEE: f32 = 0.6;
/// What the kernel's HDR curves come to at their top: one is eighty nits.
const KMS_PQ_PEAK: f32 = 125.0;

/// BT.2020 to BT.709 primaries, in linear light, as rows.
const BT2020_TO_BT709: [f32; 12] = [
    1.660_491,
    -0.587_641_1,
    -0.072_849_9,
    0.0, //
    -0.124_550_5,
    1.132_899_9,
    -0.008_349_4,
    0.0, //
    -0.018_150_8,
    -0.100_578_9,
    1.118_729_7,
    0.0,
];

const IDENTITY: [f32; 12] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0];

/// The curves, numbered as the shader numbers them.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
enum Curve {
    PqDecode = 3,
    PqEncode = 4,
    SrgbDecode = 5,
    SrgbEncode = 6,
    Gamma22Decode = 7,
    Gamma22Encode = 8,
    Bt2020Decode = 9,
    Bt2020Encode = 10,
}

/// One step between the framebuffer and the picture.
#[derive(Debug, Clone, PartialEq)]
enum Step {
    /// Three rows of four, the last column an offset.
    Matrix([f32; 12]),
    /// Evenly spaced entries over zero to one, a curve per channel.
    Table(Vec<[f32; 3]>),
    /// A named curve. A decode is multiplied by the scale afterwards, an
    /// encode before.
    Curve(Curve, f32),
    /// Scale linear RGB together above the knee. A knee of one clips at white.
    Peak { knee: f32 },
}

/// Every step from a framebuffer to the SDR picture. Empty for a desktop
/// that is SDR already.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Colour {
    steps: Vec<Step>,
}

impl Colour {
    /// Whether the framebuffer is the picture as it stands.
    pub fn is_plain(&self) -> bool {
        self.steps.is_empty()
    }

    /// The steps as the shader reads them.
    pub(crate) fn words(&self) -> Vec<u32> {
        let mut words = vec![0u32; 1 + self.steps.len() * STEP_WORDS];
        words[0] = u32::try_from(self.steps.len()).unwrap_or(0);
        for (at, step) in self.steps.iter().enumerate() {
            let base = 1 + at * STEP_WORDS;
            match step {
                Step::Matrix(rows) => {
                    words[base] = 1;
                    for (slot, value) in words[base + 4..].iter_mut().zip(rows) {
                        *slot = value.to_bits();
                    }
                }
                Step::Table(entries) => {
                    words[base] = 2;
                    words[base + 1] = u32::try_from(words.len()).unwrap_or(0);
                    words[base + 2] = u32::try_from(entries.len()).unwrap_or(0);
                    words.extend(entries.iter().flatten().map(|value| value.to_bits()));
                }
                Step::Curve(curve, scale) => {
                    words[base] = *curve as u32;
                    words[base + 3] = scale.to_bits();
                }
                Step::Peak { knee } => {
                    words[base] = 11;
                    words[base + 3] = knee.to_bits();
                }
            }
        }
        words
    }

    /// One colour through every step, as the shader does it.
    pub fn apply(&self, mut c: [f32; 3]) -> [f32; 3] {
        for step in &self.steps {
            c = match step {
                Step::Matrix(m) => core::array::from_fn(|row| {
                    m[row * 4] * c[0]
                        + m[row * 4 + 1] * c[1]
                        + m[row * 4 + 2] * c[2]
                        + m[row * 4 + 3]
                }),
                Step::Table(entries) => {
                    core::array::from_fn(|channel| look_up(entries, channel, c[channel]))
                }
                Step::Curve(curve, scale) => c.map(|value| bend(*curve, *scale, value)),
                Step::Peak { knee } => {
                    let rgb = c.map(|value| value.max(0.0));
                    let peak = rgb[0].max(rgb[1]).max(rgb[2]);
                    if peak > *knee {
                        // Match convert.comp. The slope is one at the knee
                        // and the output approaches one as highlights brighten.
                        let room = 1.0 - knee;
                        let excess = peak - knee;
                        let mapped = knee + room * excess / (room + excess);
                        rgb.map(|value| value * (mapped / peak))
                    } else {
                        rgb
                    }
                }
            };
        }
        c
    }

    /// A pointer's picture through every step: red, green, blue, and alpha
    /// the colours are already multiplied by.
    pub(crate) fn apply_rgba(&self, pixels: &mut [u8]) {
        if self.is_plain() {
            return;
        }
        for pixel in pixels.chunks_exact_mut(4) {
            let alpha = f32::from(pixel[3]) / 255.0;
            if alpha <= 0.0 {
                continue;
            }
            let straight =
                core::array::from_fn(|at| (f32::from(pixel[at]) / 255.0 / alpha).min(1.0));
            for (slot, value) in pixel.iter_mut().zip(self.apply(straight)) {
                #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
                let byte = (value.clamp(0.0, 1.0) * alpha * 255.0 + 0.5) as u8;
                *slot = byte;
            }
        }
    }

    /// From the signal on the connector to the SDR picture.
    fn finish(
        mut steps: Vec<Step>,
        signal: Signal,
        (white, black): (u32, u32),
        tone_map: bool,
    ) -> Self {
        let white = white.max(1) as f32;
        steps.push(match signal.hdr {
            true => Step::Curve(Curve::PqDecode, PQ_PEAK / white),
            false => Step::Curve(Curve::Gamma22Decode, 1.0),
        });
        // **Black is not zero in HDR.** A compositor draws it at the darkest
        // the screen is said to show, and that much light on every pixel turns
        // black into grey here.
        let lift = match signal.hdr {
            true => (black as f32 / 10_000.0 / white).min(0.5),
            false => 0.0,
        };
        let mut rows = match signal.wide {
            true => BT2020_TO_BT709,
            false => IDENTITY,
        };
        for (at, value) in rows.iter_mut().enumerate() {
            *value = match at % 4 {
                3 => -lift,
                _ => *value,
            } / (1.0 - lift);
        }
        if rows != IDENTITY {
            steps.push(Step::Matrix(rows));
        }
        let knee = if signal.hdr && tone_map {
            HDR_KNEE
        } else {
            1.0
        };
        steps.push(Step::Peak { knee });
        // **The plain power curve, not the piecewise one**, because that is
        // what compositors decode an SDR window with; encoding with the other
        // would lift every shadow.
        steps.push(Step::Curve(Curve::Gamma22Encode, 1.0));
        Self { steps }
    }
}

fn look_up(entries: &[[f32; 3]], channel: usize, value: f32) -> f32 {
    let Some(last) = entries.len().checked_sub(1) else {
        return value;
    };
    let at = value.clamp(0.0, 1.0) * last as f32;
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
    let below = (at as usize).min(last);
    let above = (below + 1).min(last);
    let (a, b) = (entries[below][channel], entries[above][channel]);
    a + (b - a) * (at - below as f32)
}

fn bend(curve: Curve, scale: f32, value: f32) -> f32 {
    const M1: f32 = 0.159_301_76;
    const M2: f32 = 78.843_75;
    const C1: f32 = 0.835_937_5;
    const C2: f32 = 18.851_563;
    const C3: f32 = 18.6875;
    let v = value.max(0.0);
    match curve {
        Curve::PqDecode => {
            let p = v.min(1.0).powf(1.0 / M2);
            ((p - C1).max(0.0) / (C2 - C3 * p)).powf(1.0 / M1) * scale
        }
        Curve::PqEncode => {
            let p = (v * scale).min(1.0).powf(M1);
            ((C1 + C2 * p) / (1.0 + C3 * p)).powf(M2)
        }
        Curve::SrgbDecode if v <= 0.040_45 => v / 12.92 * scale,
        Curve::SrgbDecode => ((v + 0.055) / 1.055).powf(2.4) * scale,
        Curve::SrgbEncode if v * scale <= 0.003_130_8 => v * scale * 12.92,
        Curve::SrgbEncode => 1.055 * (v * scale).powf(1.0 / 2.4) - 0.055,
        Curve::Gamma22Decode => v.powf(2.2) * scale,
        Curve::Gamma22Encode => (v * scale).powf(1.0 / 2.2),
        Curve::Bt2020Decode if v < 0.081_242_86 => v / 4.5 * scale,
        Curve::Bt2020Decode => ((v + 0.099_296_83) / 1.099_296_8).powf(1.0 / 0.45) * scale,
        Curve::Bt2020Encode if v * scale < 0.018_053_97 => v * scale * 4.5,
        Curve::Bt2020Encode => 1.099_296_8 * (v * scale).powf(0.45) - 0.099_296_83,
    }
}

/// What the connector says it is sending.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Signal {
    /// The HDR curve, rather than an ordinary one.
    hdr: bool,
    /// BT.2020 primaries, rather than BT.709.
    wide: bool,
}

/// Object classes, as the kernel numbers them.
const CRTC: u32 = 0xcccc_cccc;
const CONNECTOR: u32 = 0xc0c0_c0c0;
const PLANE: u32 = 0xeeee_eeee;
const COLOROP: u32 = 0xfafa_fafa;

/// Reads between two looks at the tables behind unchanged identifiers. The
/// kernel reuses an identifier once its table is gone.
const REFRESH: u32 = 60;

/// One plane's way to the connector, watched for changes.
#[derive(Debug)]
pub struct Reader {
    plane: u32,
    crtc: u32,
    connector: u32,
    /// Property names, asked for once: an identifier keeps its meaning.
    names: HashMap<u32, String>,
    /// The kernel's values when the colour below was built.
    seen: Vec<u64>,
    since: u32,
    colour: Colour,
    tone_map: bool,
    /// The last thing that could not be read, so it is logged once.
    refused: Option<String>,
}

type Props = Vec<(u32, u64)>;

impl Reader {
    /// Watch a plane feeding the controller that `primary` is on.
    pub fn new(
        card: &Card,
        plane: drm::control::plane::Handle,
        primary: drm::control::plane::Handle,
    ) -> Option<Self> {
        let mut reader = Self {
            plane: u32::from(plane),
            crtc: 0,
            connector: 0,
            names: HashMap::new(),
            seen: Vec::new(),
            since: 0,
            colour: Colour::default(),
            // Existing installs with no setting also get automatic tone mapping.
            tone_map: !std::env::var("LOWLAT_HDR_TONEMAP").is_ok_and(|v| v == "0"),
            refused: None,
        };
        let on = reader.properties(card, u32::from(primary), PLANE)?;
        reader.crtc = u32::try_from(reader.value(&on, "CRTC_ID")).ok()?;
        for connector in drm::control::Device::resource_handles(card)
            .ok()?
            .connectors()
        {
            let id = u32::from(*connector);
            let Some(held) = reader.properties(card, id, CONNECTOR) else {
                continue;
            };
            if reader.crtc != 0 && reader.value(&held, "CRTC_ID") == u64::from(reader.crtc) {
                reader.connector = id;
                return Some(reader);
            }
        }
        None
    }

    /// What this plane's pixels go through now.
    pub fn colour(&self) -> &Colour {
        &self.colour
    }

    /// Look again, and say whether the answer changed.
    ///
    /// **Cheap when nothing did**: a handful of small reads. It runs with
    /// every picture because a window going fullscreen moves work between the
    /// compositor and the display engine from one picture to the next.
    pub fn refresh(&mut self, card: &Card, levels: Option<(u32, u32)>) -> bool {
        let levels = levels.unwrap_or(LEVELS);
        let Some((seen, signal, plane, crtc)) = self.state(card, levels) else {
            return false;
        };
        self.since = self.since.saturating_add(1);
        if seen == self.seen && (self.since < REFRESH || signal.is_none()) {
            return false;
        }
        self.since = 0;
        let built = match signal {
            None => Colour::default(),
            Some(signal) => match self.steps(card, &plane, &crtc) {
                Ok(steps) => {
                    self.refused = None;
                    Colour::finish(steps, signal, levels, self.tone_map)
                }
                Err(what) => {
                    if self.refused.as_ref() != Some(&what) {
                        lowlat_common::log_warn!(
                            "display: colours may be wrong, the display engine uses {what}"
                        );
                        self.refused = Some(what);
                    }
                    Colour::finish(Vec::new(), signal, levels, self.tone_map)
                }
            },
        };
        self.seen = seen;
        if built == self.colour {
            return false;
        }
        lowlat_common::log_info!(
            "display: {}, white {} nits, black {} nits, {} step(s) to SDR",
            match signal {
                None => "SDR",
                Some(Signal { hdr: true, .. }) if self.tone_map => "HDR (tone mapped)",
                Some(Signal { hdr: true, .. }) => "HDR (clip at SDR white)",
                Some(_) => "wide gamut",
            },
            levels.0,
            f64::from(levels.1) / 10_000.0,
            built.steps.len()
        );
        self.colour = built;
        true
    }

    /// Everything the answer depends on.
    #[allow(clippy::type_complexity)]
    fn state(
        &mut self,
        card: &Card,
        (white, black): (u32, u32),
    ) -> Option<(Vec<u64>, Option<Signal>, Props, Props)> {
        let connector = self.properties(card, self.connector, CONNECTOR)?;
        let metadata = self.value(&connector, "HDR_OUTPUT_METADATA");
        let space = connector
            .iter()
            .find(|(id, _)| self.names.get(id).is_some_and(|name| name == "Colorspace"))
            .copied();
        let wide = space.is_some_and(|(id, value)| {
            value != 0 && enum_name(card, id, value).is_some_and(|name| name.contains("BT2020"))
        });
        // The curve's number sits after the block's own type, and two is PQ.
        let hdr = metadata != 0 && blob(card, metadata).is_some_and(|data| data.get(4) == Some(&2));
        if !hdr && !wide {
            return Some((vec![0], None, Vec::new(), Vec::new()));
        }
        let plane = self.properties(card, self.plane, PLANE)?;
        let crtc = self.properties(card, self.crtc, CRTC)?;
        let mut seen = vec![
            1,
            u64::from(hdr),
            u64::from(wide),
            u64::from(white),
            u64::from(black),
        ];
        for name in ["DEGAMMA_LUT", "CTM", "GAMMA_LUT"] {
            seen.push(self.value(&crtc, name));
        }
        let mut next = self.value(&plane, "COLOR_PIPELINE");
        for _ in 0..STEPS {
            let Ok(id) = u32::try_from(next) else { break };
            if id == 0 {
                break;
            }
            let step = self.properties(card, id, COLOROP)?;
            seen.extend(step.iter().map(|(_, value)| *value));
            next = self.value(&step, "NEXT");
        }
        Some((seen, Some(Signal { hdr, wide }), plane, crtc))
    }

    /// The display engine's steps, in the order a pixel meets them.
    fn steps(&mut self, card: &Card, plane: &Props, crtc: &Props) -> Result<Vec<Step>, String> {
        let mut steps = Vec::new();
        let mut next = self.value(plane, "COLOR_PIPELINE");
        for _ in 0..STEPS {
            let Ok(id) = u32::try_from(next) else { break };
            if id == 0 {
                break;
            }
            let held = self
                .properties(card, id, COLOROP)
                .ok_or("a step that cannot be read")?;
            next = self.value(&held, "NEXT");
            if self.value(&held, "BYPASS") != 0 {
                continue;
            }
            let named = |name: &str| {
                let (id, value) = held
                    .iter()
                    .find(|(id, _)| self.names.get(id).is_some_and(|known| known == name))?;
                enum_name(card, *id, *value)
            };
            let kind = named("TYPE").unwrap_or_default();
            let data = self.value(&held, "DATA");
            match kind.as_str() {
                "1D Curve" => {
                    let curve = named("CURVE_1D_TYPE").unwrap_or_default();
                    steps.push(match curve.as_str() {
                        "sRGB EOTF" => Step::Curve(Curve::SrgbDecode, 1.0),
                        "sRGB Inverse EOTF" => Step::Curve(Curve::SrgbEncode, 1.0),
                        "PQ 125 EOTF" => Step::Curve(Curve::PqDecode, KMS_PQ_PEAK),
                        "PQ 125 Inverse EOTF" => Step::Curve(Curve::PqEncode, 1.0 / KMS_PQ_PEAK),
                        "BT.2020 Inverse OETF" => Step::Curve(Curve::Bt2020Decode, 1.0),
                        "BT.2020 OETF" => Step::Curve(Curve::Bt2020Encode, 1.0),
                        "Gamma 2.2" => Step::Curve(Curve::Gamma22Decode, 1.0),
                        "Gamma 2.2 Inverse" => Step::Curve(Curve::Gamma22Encode, 1.0),
                        _ => return Err(format!("the curve {curve:?}")),
                    });
                }
                "1D LUT" => {
                    let data = blob(card, data).ok_or("a table that cannot be read")?;
                    steps.push(table32(&data).ok_or("an empty table")?);
                }
                "3x4 Matrix" => {
                    let data = blob(card, data).ok_or("a matrix that cannot be read")?;
                    steps.push(matrix(&data, 4).ok_or("a short matrix")?);
                }
                "Multiplier" => {
                    let by = fixed(self.value(&held, "MULTIPLIER"));
                    steps.push(Step::Matrix([
                        by, 0.0, 0.0, 0.0, 0.0, by, 0.0, 0.0, 0.0, 0.0, by, 0.0,
                    ]));
                }
                _ => return Err(format!("a step of the kind {kind:?}")),
            }
        }
        for name in ["DEGAMMA_LUT", "CTM", "GAMMA_LUT"] {
            let id = self.value(crtc, name);
            if id == 0 {
                continue;
            }
            let data = blob(card, id).ok_or("a table that cannot be read")?;
            steps.push(match name {
                "CTM" => matrix(&data, 3).ok_or("a short matrix")?,
                _ => table16(&data).ok_or("an empty table")?,
            });
        }
        let used: usize = steps
            .iter()
            .map(|step| match step {
                Step::Table(entries) => STEP_WORDS + entries.len() * 3,
                _ => STEP_WORDS,
            })
            .sum();
        // The conversion adds four of its own.
        if steps.len() + 4 > STEPS || 1 + used + 4 * STEP_WORDS > WORDS {
            return Err("more steps than there is room for".into());
        }
        Ok(steps)
    }

    fn properties(&mut self, card: &Card, object: u32, class: u32) -> Option<Props> {
        let (mut ids, mut values) = (Vec::new(), Vec::new());
        drm_ffi::mode::get_properties(
            card.as_fd(),
            object,
            class,
            Some(&mut ids),
            Some(&mut values),
        )
        .ok()?;
        for id in &ids {
            if !self.names.contains_key(id) {
                // **Both lists, wanted or not.** Without them the kernel is
                // handed no place to put what it was just told to fetch, and
                // the whole call fails.
                let info = drm_ffi::mode::get_property(
                    card.as_fd(),
                    *id,
                    Some(&mut Vec::new()),
                    Some(&mut Vec::new()),
                )
                .ok()?;
                self.names.insert(*id, text(&info.name));
            }
        }
        Some(ids.into_iter().zip(values).collect())
    }

    /// A property's value, or zero where the driver has no such property.
    fn value(&self, held: &Props, name: &str) -> u64 {
        held.iter()
            .find(|(id, _)| self.names.get(id).is_some_and(|known| known == name))
            .map_or(0, |(_, value)| *value)
    }
}

fn text(raw: &[core::ffi::c_char]) -> String {
    raw.iter()
        .take_while(|c| **c != 0)
        .map(|c| char::from(c.to_ne_bytes()[0]))
        .collect()
}

fn enum_name(card: &Card, property: u32, value: u64) -> Option<String> {
    let (mut values, mut enums) = (Vec::new(), Vec::new());
    drm_ffi::mode::get_property(card.as_fd(), property, Some(&mut values), Some(&mut enums))
        .ok()?;
    enums
        .iter()
        .find(|entry| entry.value == value)
        .map(|entry| text(&entry.name))
}

fn blob(card: &Card, id: u64) -> Option<Vec<u8>> {
    let mut data = Vec::new();
    drm_ffi::mode::get_property_blob(card.as_fd(), u32::try_from(id).ok()?, Some(&mut data))
        .ok()?;
    Some(data)
}

/// Sixteen bits a channel, and a fourth that is padding.
fn table16(data: &[u8]) -> Option<Step> {
    let entries: Vec<[f32; 3]> = data
        .chunks_exact(8)
        .map(|entry| {
            core::array::from_fn(|at| {
                f32::from(u16::from_ne_bytes([entry[at * 2], entry[at * 2 + 1]])) / 65_535.0
            })
        })
        .collect();
    (!entries.is_empty()).then_some(Step::Table(entries))
}

/// The same at thirty-two bits.
#[allow(clippy::cast_possible_truncation)]
fn table32(data: &[u8]) -> Option<Step> {
    let entries: Vec<[f32; 3]> = data
        .chunks_exact(16)
        .map(|entry| {
            core::array::from_fn(|at| {
                let raw: [u8; 4] = core::array::from_fn(|byte| entry[at * 4 + byte]);
                (f64::from(u32::from_ne_bytes(raw)) / f64::from(u32::MAX)) as f32
            })
        })
        .collect();
    (!entries.is_empty()).then_some(Step::Table(entries))
}

/// The kernel's fixed point: a sign bit, then thirty-one bits and thirty-two.
#[allow(clippy::cast_possible_truncation)]
fn fixed(raw: u64) -> f32 {
    let size = (raw & !(1 << 63)) as f64 / 4_294_967_296.0;
    (if raw >> 63 == 1 { -size } else { size }) as f32
}

fn matrix(data: &[u8], columns: usize) -> Option<Step> {
    let mut rows = [0.0; 12];
    for row in 0..3 {
        for column in 0..columns {
            let at = (row * columns + column) * 8;
            let raw: [u8; 8] = data.get(at..at + 8)?.try_into().ok()?;
            rows[row * 4 + column] = fixed(u64::from_ne_bytes(raw));
        }
    }
    Some(Step::Matrix(rows))
}

#[cfg(test)]
mod tests {
    use super::*;

    const HDR: Signal = Signal {
        hdr: true,
        wide: true,
    };

    /// An SDR colour as an HDR desktop sends it, white at `white` nits.
    fn sent(rgb: [f32; 3], white: f32) -> [f32; 3] {
        const TO_BT2020: [f32; 9] = [
            0.627_403_9,
            0.329_283,
            0.043_313_1,
            0.069_097_3,
            0.919_540_4,
            0.011_362_3,
            0.016_391_4,
            0.088_013_3,
            0.895_595_3,
        ];
        let linear = rgb.map(|v| v.powf(2.2) * white / PQ_PEAK);
        core::array::from_fn(|row| {
            let v: f32 = (0..3).map(|at| TO_BT2020[row * 3 + at] * linear[at]).sum();
            bend(Curve::PqEncode, 1.0, v)
        })
    }

    fn close(a: [f32; 3], b: [f32; 3]) {
        for (a, b) in a.iter().zip(b) {
            assert!((a - b).abs() < 1.5 / 255.0, "{a} is not {b}");
        }
    }

    const COLOURS: [[f32; 3]; 5] = [
        [1.0, 1.0, 1.0],
        [0.5, 0.5, 0.5],
        [0.05, 0.05, 0.05],
        [0.9, 0.4, 0.1],
        [0.0, 0.0, 1.0],
    ];

    /// The optional clipping mode reproduces SDR windows up to reference white.
    #[test]
    fn clipping_mode_preserves_sdr_reference_white() {
        for white in [100, 203, 480] {
            let colour = Colour::finish(Vec::new(), HDR, (white, 0), false);
            for rgb in COLOURS {
                close(colour.apply(sent(rgb, white as f32)), rgb);
            }
        }
    }

    /// Remove the display black level before tone mapping or clipping.
    #[test]
    fn the_screens_black_is_taken_off() {
        for (white, black) in [(100, 50), (203, 2_000), (250, 10_000)] {
            let floor = black as f32 / 10_000.0;
            let lifted = |rgb: [f32; 3]| {
                sent(rgb, white as f32).map(|v| {
                    let nits = bend(Curve::PqDecode, PQ_PEAK, v);
                    let up = floor + nits * (white as f32 - floor) / white as f32;
                    bend(Curve::PqEncode, 1.0 / PQ_PEAK, up)
                })
            };
            let colour = Colour::finish(Vec::new(), HDR, (white, black), false);
            for rgb in COLOURS {
                close(colour.apply(lifted(rgb)), rgb);
            }
            for tone_map in [true, false] {
                let dark = Colour::finish(Vec::new(), HDR, (white, black), tone_map)
                    .apply(lifted([0.0; 3]));
                assert!(dark.iter().all(|v| *v < 0.6 / 255.0), "{dark:?}");
            }
            let grey = Colour::finish(Vec::new(), HDR, (white, 0), false).apply(lifted([0.0; 3]));
            assert!(grey[0] > 2.0 / 255.0, "{grey:?}");
        }
    }

    /// The same desktop left half encoded, with the controller's table making
    /// the signal, which is how a compositor saves itself a pass.
    #[test]
    fn a_controller_table_is_replayed() {
        let (white, peak) = (200.0, 600.0);
        let table = (0..4096)
            .map(|at| {
                let nits = (at as f32 / 4095.0).powf(2.2) * peak;
                [bend(Curve::PqEncode, 1.0 / PQ_PEAK, nits); 3]
            })
            .collect();
        let colour = Colour::finish(vec![Step::Table(table)], HDR, (200, 0), false);
        for rgb in COLOURS {
            let nits = sent(rgb, white).map(|v| bend(Curve::PqDecode, PQ_PEAK, v));
            close(colour.apply(nits.map(|v| (v / peak).powf(1.0 / 2.2))), rgb);
        }
    }

    #[test]
    fn highlights_keep_their_hue() {
        let colour = Colour::finish(Vec::new(), HDR, (200, 0), false);
        let [r, g, b] = colour.apply(sent([1.0, 0.5, 0.25], 800.0));
        assert!((r - 1.0).abs() < 0.01 && (g - 0.5).abs() < 0.01 && (b - 0.25).abs() < 0.01);
    }

    #[test]
    fn tone_mapping_keeps_mids_and_separates_highlights() {
        for white in [86, 100, 203, 276, 480] {
            let map = Colour::finish(Vec::new(), HDR, (white, 0), true);
            let white = white as f32;
            for rgb in [[0.0; 3], [0.05; 3], [0.5; 3], [0.75, 0.4, 0.15]] {
                close(map.apply(sent(rgb, white)), rgb);
            }
            let ramp = [0.6, 1.0, 2.0, 4.0, 8.0].map(|x| map.apply(sent([1.0; 3], white * x))[0]);
            assert!(ramp.windows(2).all(|v| v[1] > v[0]), "{ramp:?}");
            assert!((ramp[1] - 0.8_f32.powf(1.0 / 2.2)).abs() < 0.001);
            let [r, g, b] = map.apply(sent([1.0, 0.5, 0.25], white * 2.0));
            close([1.0, g / r, b / r], [1.0, 0.5, 0.25]);
            assert!(r < 1.0);
            let mut previous = 0.0;
            for code in 0..=1023 {
                let sample = map.apply([code as f32 / 1023.0; 3])[0];
                assert!(
                    (previous..=1.0).contains(&sample),
                    "PQ code {code}: {sample}"
                );
                previous = sample;
            }
        }
    }

    #[test]
    fn wide_gamut_sdr_never_uses_the_hdr_shoulder() {
        let wide = Signal {
            hdr: false,
            wide: true,
        };
        let map = Colour::finish(Vec::new(), wide, LEVELS, true);
        assert_eq!(map, Colour::finish(Vec::new(), wide, LEVELS, false));
        close(map.apply([1.0; 3]), [1.0; 3]);
    }

    #[test]
    fn hdr_gpu_ramp_matches_the_reference_at_both_depths_and_on_gl() {
        use crate::convert::{Converter, Depth};
        let map = Colour::finish(Vec::new(), HDR, (203, 0), true);
        // Each neutral patch fills a 2x2 block. The final four PQ codes
        // would all be white under the old peak limiter.
        let codes = [0u8, 64, 96, 128, 150, 166, 192, 218];
        let row: Vec<u8> = codes
            .iter()
            .flat_map(|&c| [c, c, c, 255, c, c, c, 255])
            .collect();
        let pixels = row.repeat(2);
        let (width, height) = (16, 2);
        let check = |samples: Vec<u16>, ten: bool| {
            let (offset, range) = match (ten, lowlat_common::full_range()) {
                (false, false) => (16.0, 219.0),
                (false, true) => (0.0, 255.0),
                (true, false) => (64.0, 876.0),
                (true, true) => (0.0, 1023.0),
            };
            for (at, code) in codes.iter().enumerate() {
                let rgb = map.apply([f32::from(*code) / 255.0; 3]);
                let expected = offset + range * rgb[0];
                assert!(
                    (f32::from(samples[2 * at]) - expected).abs() < 2.0,
                    "code={code} expected={expected} got={samples:?}"
                );
            }
            assert!(
                samples[8..16]
                    .chunks_exact(2)
                    .map(|pair| pair[0])
                    .is_sorted_by(|a, b| a < b),
                "{samples:?}"
            );
        };

        let vk = crate::vulkan::Device::any().unwrap();
        let source = vk.upload_rgba(width, height, &pixels).unwrap();
        let mut converter = Converter::new(&vk).unwrap();
        converter.set_colour(&map);
        for depth in [Depth::Eight, Depth::Ten] {
            let target = vk.allocate_planar(width, height, depth).unwrap();
            converter
                .run(&vk, &source, &target.target(), false)
                .unwrap();
            let (y, _) = vk.read_nv12(&target).unwrap();
            match depth {
                Depth::Eight => check(y.into_iter().map(u16::from).collect(), false),
                Depth::Ten => check(
                    y.chunks_exact(2)
                        .map(|p| u16::from_le_bytes([p[0], p[1]]) >> 6)
                        .collect(),
                    true,
                ),
            }
            vk.release_nv12(target);
        }
        vk.release(source);
        converter.destroy(&vk);

        let gl = crate::gl::Device::any().unwrap();
        let source = gl.upload_rgba(width, height, &pixels).unwrap();
        let target = gl.allocate_nv12(width, height).unwrap();
        let converter = crate::gl::Converter::new(&gl).unwrap();
        converter.set_colour(&gl, &map);
        converter.run(&gl, &source, &target, false).unwrap();
        let (y, _) = gl.read_nv12(&target).unwrap();
        check(y.into_iter().map(u16::from).collect(), false);
        gl.release_nv12(target);
        gl.release(source);
        converter.destroy(&gl);
    }

    #[test]
    fn curves_undo_each_other() {
        for (decode, encode) in [
            (Curve::PqDecode, Curve::PqEncode),
            (Curve::SrgbDecode, Curve::SrgbEncode),
            (Curve::Gamma22Decode, Curve::Gamma22Encode),
            (Curve::Bt2020Decode, Curve::Bt2020Encode),
        ] {
            for value in [0.02, 0.2, 0.7, 1.0] {
                let back = bend(encode, 0.5, bend(decode, 2.0, value));
                assert!((back - value).abs() < 1e-3, "{decode:?} {value} {back}");
            }
        }
    }

    #[test]
    fn a_pointer_keeps_its_transparency() {
        let mut pixels = [128, 128, 128, 128, 9, 9, 9, 0];
        Colour::default().apply_rgba(&mut pixels);
        assert_eq!(pixels, [128, 128, 128, 128, 9, 9, 9, 0]);
        // HDR white at half cover stays white at half cover.
        let white = (sent([1.0; 3], 203.0)[0] * 128.0).round() as u8;
        let mut pixels = [white, white, white, 128];
        Colour::finish(Vec::new(), HDR, (203, 0), false).apply_rgba(&mut pixels);
        assert!(pixels[0] >= 124 && pixels[3] == 128, "{pixels:?}");
    }

    #[test]
    fn the_kernels_fixed_point_has_a_sign_bit() {
        assert_eq!(fixed(1 << 32), 1.0);
        assert_eq!(fixed((1 << 63) | (1 << 31)), -0.5);
    }
}
