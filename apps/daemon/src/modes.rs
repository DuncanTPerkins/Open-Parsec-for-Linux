//! Temporary Plasma modes for the native session helper.
use lowlat::capture::mode::{self, Output};
use std::collections::HashMap;

type Timing = (u32, u32, u32);

struct Saved {
    uuid: String,
    original: Timing,
    applied: Timing,
}

#[derive(Default)]
pub(crate) struct Temporary(HashMap<String, Saved>);

fn choose(output: &Output, original: Timing, (w, h): (u32, u32)) -> Option<Timing> {
    let size = if output.transform % 2 == 1 {
        (h, w)
    } else {
        (w, h)
    };
    output
        .modes
        .iter()
        .copied()
        .filter(|m| (m.0, m.1) == size)
        .max_by_key(|m| (m.2 == original.2, m.2))
}

impl Temporary {
    pub(crate) fn set(&mut self, connector: &str, size: (u32, u32)) -> Result<(), String> {
        let out = mode::outputs()?
            .into_iter()
            .find(|o| o.name == connector)
            .ok_or_else(|| format!("No active output named {connector}"))?;
        let original = self
            .0
            .get(connector)
            .filter(|s| s.uuid == out.uuid && s.applied == out.current)
            .map_or(out.current, |s| s.original);
        let wanted = choose(&out, original, size)
            .ok_or_else(|| format!("{connector} has no {}x{} mode", size.0, size.1))?;
        if wanted == out.current {
            return Ok(());
        }
        mode::set_exact(connector, &out.uuid, out.current, wanted)?;
        if wanted == original {
            self.0.remove(connector);
        } else {
            self.0.insert(
                out.name,
                Saved {
                    uuid: out.uuid,
                    original,
                    applied: wanted,
                },
            );
        }
        Ok(())
    }

    pub(crate) fn restore(&mut self) {
        if std::env::var("XDG_CURRENT_DESKTOP")
            .unwrap_or_default()
            .contains("GNOME")
        {
            crate::gnome::restore();
        }
        for (name, saved) in self.0.drain() {
            // set_exact compares the monitor and active timing before writing.
            // Do not overwrite a local change made while the guest was connected.
            if let Err(reason) = mode::set_exact(&name, &saved.uuid, saved.applied, saved.original)
            {
                lowlat_common::log_warn!("session: {name} could not be restored: {reason}");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn size_is_in_desktop_coordinates_and_keeps_refresh_when_possible() {
        let original = (3440, 1440, 240085);
        let mut out = Output {
            name: "HDMI-A-1".into(),
            uuid: "screen".into(),
            position: (0, 0),
            transform: 0,
            scale: 1.15,
            current: original,
            modes: vec![
                original,
                (1920, 1080, 60000),
                (1920, 1080, 119879),
                (3440, 1440, 120042),
            ],
        };
        assert_eq!(
            choose(&out, original, (1920, 1080)),
            Some((1920, 1080, 119879))
        );
        assert_eq!(choose(&out, original, (800, 600)), None);
        out.transform = 1;
        assert_eq!(choose(&out, original, (1440, 3440)), Some(original));
        assert_eq!(
            choose(&out, (1920, 1080, 60000), (1080, 1920)),
            Some((1920, 1080, 60000))
        );
    }
}
