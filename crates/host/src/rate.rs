//! What bitrate the one encoder runs at, across every guest sharing it.
//!
//! Two aggregations compose here and they do different jobs. See
//! docs/05-host.md section 5.
//!
//! **The configured rate is a ceiling divided by the guests on the stream.**
//! Every guest receives the same encoded bytes, so N guests cost N times the
//! encoded rate on the way out; skipping the division does not oversubscribe
//! one guest, it oversubscribes the host by a factor of N and the loss lands
//! on all of them at once.
//!
//! **The rate applied is the minimum of what the controllers return.** A
//! chronically slow guest does pull everyone down, and that is intended rather
//! than a flaw in the aggregation: the rate is what the transport can actually
//! carry, and sending a guest more than that produces loss, not quality. What
//! the slow guest must not do is break the others' streams, and it cannot,
//! because delivery is decided per guest by the gate.

use lowlat_core::congestion::Controller;

/// Decimal megabits per second, as the boundary speaks them, into the
/// mebibits per second the control path runs in.
///
/// **The control path's unit is the mebibit.** The throughput sample, the
/// sound cost and the controller's tuning constants all divide by 2^20, so a
/// configured rate fed in undivided overstates the budget by 4.66 percent,
/// and an actuator multiplying by 10^6 understates the encoder by the same
/// on the way out. Decimal megabits exist only at the public boundary; they
/// convert here on the way in and in [`to_encoder_bps`] or
/// [`to_decimal_mbps`] on the way out.
pub fn from_decimal_mbps(mbps: f64) -> f64 {
    mbps * (1_000_000.0 / 1_048_576.0)
}

/// A control-path rate, in mebibits per second, as decimal megabits for a
/// figure that leaves the boundary.
pub fn to_decimal_mbps(rate_mib: f64) -> f64 {
    rate_mib * (1_048_576.0 / 1_000_000.0)
}

/// A controller rate, in mebibits per second, as the bits per second an
/// encoder is configured with.
#[allow(
    clippy::cast_possible_truncation,
    clippy::cast_sign_loss,
    reason = "a rate the controller has already clamped to its bounds"
)]
pub fn to_encoder_bps(rate_mib: f64) -> u32 {
    (rate_mib * 1_048_576.0) as u32
}

/// How far the rate must move before the encoder is reconfigured.
///
/// **Without it the encoder is reconfigured every frame.** The controller's
/// output wanders by tiny amounts as the window does, and a reconfigure per
/// frame is work for a change nothing can see.
pub const DEADBAND_MBPS: f64 = 0.01;

/// One guest's transport state for a tick.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Sample {
    /// Fragments between the send base and the send next.
    pub window: u32,
    /// How many of them are stale.
    pub stale: u32,
    /// Throughput observed since the last increase.
    ///
    /// **Needs fractional-millisecond intervals.** Quantised to whole
    /// milliseconds the measurement is skipped whenever an interval rounds to
    /// zero, which at these frame rates is most of them.
    pub measured_mbps: f64,
}

/// The bitrate budget for one stream.
#[derive(Debug)]
pub struct Budget {
    configured_mbps: f64,
    min_mbps: f64,
    guests: u32,
    applied_mbps: f64,
    /// What the room's sound costs, across every guest, in the same unit.
    ///
    /// **Taken off the top rather than ignored.** The controllers measure the
    /// video channel and know nothing of it, so a host that did not subtract it
    /// would send the configured rate plus whatever sound costs -- which for a
    /// guest receiving the uncompressed form is five percent of a thirty
    /// megabit session, spent without anybody asking for it.
    audio_mbps: f64,
}

impl Budget {
    /// Rates are in mebibits per second, the control path's unit. A boundary
    /// value in decimal megabits converts through [`from_decimal_mbps`]
    /// before it reaches here.
    pub fn new(configured_mbps: f64, min_mbps: f64) -> Self {
        Self {
            configured_mbps,
            min_mbps,
            guests: 0,
            applied_mbps: 0.0,
            audio_mbps: 0.0,
        }
    }

    /// What the room's sound costs now.
    pub fn audio_mbps(&self) -> f64 {
        self.audio_mbps
    }

    /// Say what sound costs, and move every controller's ceiling with it.
    ///
    /// **A guest declaring the uncompressed form is the same event as a guest
    /// arriving**, because both change what is left for the picture.
    pub fn set_audio(&mut self, audio_mbps: f64, controllers: &mut [Controller]) {
        self.audio_mbps = audio_mbps.max(0.0);
        let guests = self.guests;
        self.rebound(guests, controllers);
    }

    /// The ceiling one guest's controller may climb to.
    ///
    /// A count of zero is treated as one rather than dividing by it, which is
    /// the same guard the reference carries: the stream is torn down when the
    /// last guest leaves, so a zero here is a race rather than a state.
    pub fn ceiling(&self) -> f64 {
        let left = (self.configured_mbps - self.audio_mbps).max(0.0);
        // **The floor still applies.** Sound costing more than the whole
        // configured rate is a configuration nobody can serve; pinning the
        // picture at its floor is the least surprising answer, and the
        // alternative is a stream that stops.
        (left / f64::from(self.guests.max(1))).max(self.min_mbps)
    }

    /// The rate last handed to the encoder.
    pub fn applied_mbps(&self) -> f64 {
        self.applied_mbps
    }

    pub fn guests(&self) -> u32 {
        self.guests
    }

    /// The configured rate changed, or a guest arrived or left.
    ///
    /// **Both are the same event to a controller**: its ceiling moved, and it
    /// has to be told rather than discovering it on a tick, because the rate it
    /// is currently holding may be above the new one.
    pub fn rebound(&mut self, guests: u32, controllers: &mut [Controller]) {
        self.guests = guests;
        let ceiling = self.ceiling();
        for controller in controllers.iter_mut() {
            controller.set_bounds(self.min_mbps, ceiling);
        }
    }

    /// Reconfigure the rate this stream runs at.
    ///
    /// **The floor moves with the ceiling.** A ceiling lowered under a floor
    /// that stayed leaves every controller pinned at a rate the operator just
    /// asked not to exceed, which reads as a bitrate setting that does nothing.
    pub fn reconfigure(
        &mut self,
        configured_mbps: f64,
        min_mbps: f64,
        controllers: &mut [Controller],
    ) {
        self.configured_mbps = configured_mbps;
        self.min_mbps = min_mbps.min(configured_mbps);
        let guests = self.guests;
        self.rebound(guests, controllers);
    }

    /// One pass, once per frame, over every guest on this stream.
    ///
    /// **The tick is the frame.** The controller's periods are counted in
    /// ticks, so at sixty a second its thirty clean ticks are half a second
    /// and its sixty congested ticks are one second. Ticking it from a timer
    /// instead would change what those numbers mean.
    ///
    /// Returns the new rate only when it moved past the deadband, so the
    /// caller reconfigures the encoder exactly when there is something to
    /// apply.
    pub fn tick(&mut self, controllers: &mut [Controller], samples: &[Sample]) -> Option<f64> {
        let mut best: Option<f64> = None;
        for (controller, sample) in controllers.iter_mut().zip(samples) {
            let rate = controller.tick(sample.window, sample.stale, sample.measured_mbps);
            best = Some(match best {
                Some(current) => current.min(rate),
                None => rate,
            });
        }

        let best = best?;
        if (best - self.applied_mbps).abs() <= DEADBAND_MBPS {
            return None;
        }
        self.applied_mbps = best;
        Some(best)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// **Sound comes off the top, before the division.** Every guest carries
    /// its own sound, so the room's total is what the picture cannot have --
    /// dividing the configured rate first and subtracting after would take it
    /// out once instead of once per guest.
    #[test]
    fn sound_is_taken_off_the_picture_ceiling() {
        let mut controllers = vec![Controller::new(1, 0.5, 30.0), Controller::new(1, 0.5, 30.0)];
        let mut budget = Budget::new(30.0, 0.5);
        budget.rebound(2, &mut controllers);
        assert!(
            (budget.ceiling() - 15.0).abs() < 1e-9,
            "no sound, no change"
        );

        // Two guests on the uncompressed form, near 1.5 Mibit/s each.
        budget.set_audio(3.0, &mut controllers);
        assert!(
            (budget.ceiling() - 13.5).abs() < 1e-9,
            "the ceiling was {}",
            budget.ceiling()
        );
    }

    /// A room whose sound costs more than the whole configured rate is a
    /// configuration nobody can serve. The picture goes to its floor rather
    /// than to nothing.
    #[test]
    fn sound_past_the_whole_budget_pins_the_picture_at_its_floor() {
        let mut controllers = vec![Controller::new(1, 0.5, 30.0)];
        let mut budget = Budget::new(2.0, 0.5);
        budget.rebound(1, &mut controllers);
        budget.set_audio(10.0, &mut controllers);
        assert!((budget.ceiling() - 0.5).abs() < 1e-9);
    }

    /// **The controllers are told, not left to find out.** A ceiling that
    /// moved without reaching them leaves every one of them holding a rate the
    /// operator has just said is too high -- and a test that only watches what
    /// a controller climbs to does not see it, because climbing is slow and
    /// the difference takes minutes of ticks to appear. **That version passed
    /// with the notification deleted.** This one asks the controller what
    /// ceiling it is under.
    #[test]
    fn the_controllers_learn_the_new_ceiling() {
        let mut controllers = vec![Controller::new(1, 0.5, 30.0)];
        let mut budget = Budget::new(30.0, 0.5);
        budget.rebound(1, &mut controllers);
        assert!((controllers[0].max_mbps() - 30.0).abs() < 1e-9);

        budget.set_audio(6.0, &mut controllers);
        assert!(
            (controllers[0].max_mbps() - 24.0).abs() < 1e-9,
            "the controller is still under {}",
            controllers[0].max_mbps()
        );
    }

    use lowlat_core::congestion::{DEFAULT_LEVEL, WINDOW_FLOOR};

    /// Below the window floor nothing is congestion, whatever the stale count.
    fn healthy() -> Sample {
        Sample {
            window: WINDOW_FLOOR,
            stale: 0,
            measured_mbps: 8.0,
        }
    }

    /// Well past the floor and almost entirely stale, which no level tolerates.
    fn congested() -> Sample {
        Sample {
            window: WINDOW_FLOOR * 10,
            stale: WINDOW_FLOOR * 9,
            measured_mbps: 1.0,
        }
    }

    fn controllers(count: usize, ceiling: f64) -> Vec<Controller> {
        (0..count)
            .map(|_| Controller::new(DEFAULT_LEVEL, 1.0, ceiling))
            .collect()
    }

    /// **The division is the whole point.** Four guests on one stream cost four
    /// times the encoded rate on the way out, so each one's ceiling is a
    /// quarter of the budget.
    #[test]
    fn the_ceiling_is_the_budget_divided_by_the_guests_on_the_stream() {
        let mut budget = Budget::new(20.0, 1.0);
        let mut guests = controllers(1, 20.0);

        budget.rebound(1, &mut guests);
        assert!((budget.ceiling() - 20.0).abs() < 1e-9);
        assert!((guests[0].max_mbps() - 20.0).abs() < 1e-9);

        let mut four = controllers(4, 20.0);
        budget.rebound(4, &mut four);
        assert!((budget.ceiling() - 5.0).abs() < 1e-9);
        assert!(
            four.iter().all(|c| (c.max_mbps() - 5.0).abs() < 1e-9),
            "a guest kept a ceiling the host cannot afford"
        );
    }

    /// A guest arriving lowers the ceiling for the guests already streaming,
    /// and one leaving raises it again.
    #[test]
    fn a_guest_arriving_or_leaving_moves_everyones_ceiling() {
        let mut budget = Budget::new(24.0, 1.0);
        let mut guests = controllers(3, 24.0);
        budget.rebound(3, &mut guests);
        assert!((budget.ceiling() - 8.0).abs() < 1e-9);
        budget.rebound(2, &mut guests);
        assert!((budget.ceiling() - 12.0).abs() < 1e-9);
        assert!(guests.iter().all(|c| (c.max_mbps() - 12.0).abs() < 1e-9));
    }

    /// A count of zero is a race rather than a state, and must not divide.
    #[test]
    fn no_guests_does_not_divide_by_zero() {
        let mut budget = Budget::new(20.0, 1.0);
        budget.rebound(0, &mut []);
        assert!(budget.ceiling().is_finite());
        assert!((budget.ceiling() - 20.0).abs() < 1e-9);
    }

    /// **The slowest guest sets the rate.** Not an average and not a majority:
    /// a rate above what a path carries produces loss, not quality.
    #[test]
    fn the_applied_rate_is_the_minimum_across_guests() {
        let mut budget = Budget::new(20.0, 1.0);
        let mut guests = controllers(2, 20.0);
        budget.rebound(2, &mut guests);

        // Drive one guest down and leave the other healthy.
        let mut applied = 0.0;
        for _ in 0..600 {
            if let Some(rate) = budget.tick(&mut guests, &[congested(), healthy()]) {
                applied = rate;
            }
        }
        let slow = guests[0].rate_mbps();
        let fast = guests[1].rate_mbps();
        assert!(
            slow < fast,
            "the congested guest did not fall below the healthy one: {slow} vs {fast}"
        );
        assert!(
            (applied - slow).abs() < 1e-9,
            "the applied rate {applied} is not the slowest guest's {slow}"
        );
    }

    /// One decimal megabit at the boundary is one million bits at the
    /// encoder: the two conversions are inverses through the control path's
    /// mebibit unit.
    #[test]
    fn the_boundary_megabit_reaches_the_encoder_as_itself() {
        let internal = from_decimal_mbps(10.0);
        assert!((internal - 9.536_743_164_062_5).abs() < 1e-12);
        assert_eq!(to_encoder_bps(internal), 10_000_000);
        assert!((to_decimal_mbps(internal) - 10.0).abs() < 1e-12);
    }

    /// A controller decision of N mebibits per second reaches the encoder as
    /// N x 1,048,576 bits, never N x 10^6.
    #[test]
    fn a_controller_mebibit_is_two_to_the_twenty_bits() {
        assert_eq!(to_encoder_bps(1.0), 1_048_576);
        assert_eq!(to_encoder_bps(4.0), 4 * 1_048_576);
    }

    /// The deadband is what stops a reconfigure per frame.
    #[test]
    fn a_rate_that_barely_moves_does_not_reconfigure() {
        let mut budget = Budget::new(20.0, 1.0);
        let mut guests = controllers(1, 20.0);
        budget.rebound(1, &mut guests);

        // The first pass settles a rate.
        let mut reconfigures = 0usize;
        for _ in 0..5 {
            if budget.tick(&mut guests, &[healthy()]).is_some() {
                reconfigures += 1;
            }
        }
        let settled = reconfigures;
        // Ticking a steady healthy guest must not keep reconfiguring.
        for _ in 0..20 {
            if budget.tick(&mut guests, &[healthy()]).is_some() {
                reconfigures += 1;
            }
        }
        assert!(
            reconfigures - settled <= 1,
            "{} reconfigures for a steady stream",
            reconfigures - settled
        );
    }

    #[test]
    fn a_stream_with_no_guests_produces_no_rate() {
        let mut budget = Budget::new(20.0, 1.0);
        assert_eq!(budget.tick(&mut [], &[]), None);
        assert!((budget.applied_mbps() - 0.0).abs() < 1e-9);
    }

    /// Lowering the configured rate must pull a guest already above it down,
    /// rather than leaving it there until congestion happens to act.
    #[test]
    fn lowering_the_budget_pulls_a_guest_down_at_once() {
        let mut budget = Budget::new(40.0, 1.0);
        let mut guests = controllers(1, 40.0);
        budget.rebound(1, &mut guests);
        for _ in 0..200 {
            budget.tick(&mut guests, &[healthy()]);
        }
        // Calibrated from where it actually got to, rather than from a guess
        // about how fast the controller climbs.
        let before = guests[0].rate_mbps();
        assert!(before > 1.0, "the guest never climbed at all: {before}");

        let lowered = before / 2.0;
        budget.reconfigure(lowered, 1.0, &mut guests);
        assert!(
            guests[0].rate_mbps() <= lowered + 1e-9,
            "a guest kept {} after the budget dropped to {lowered}",
            guests[0].rate_mbps()
        );
    }

    /// The loop's own shape around the controller: a guest seated against a
    /// configured rate, ticked once a frame at sixty, on a clean path whose
    /// measured throughput is what a mostly still desktop sends.
    ///
    /// **The measured figure is the one from the report that started this**:
    /// `mbps=0.09..1.10` on a stream suppressing 554 frames in 600. A stream
    /// that sends a picture only when one changes is limited by the picture,
    /// not by the path, and its throughput says nothing about what the path
    /// would carry.
    struct Seated {
        budget: Budget,
        guests: Vec<Controller>,
        applied: f64,
    }

    const STILL_DESKTOP: Sample = Sample {
        window: 2,
        stale: 0,
        measured_mbps: 0.5,
    };

    impl Seated {
        fn new(configured: f64) -> Self {
            let mut budget = Budget::new(from_decimal_mbps(configured), from_decimal_mbps(1.0));
            // As `admit_and_retire` builds it, then rebinds it.
            let mut guests = vec![Controller::new(
                lowlat_core::congestion::DEFAULT_LEVEL,
                1.0,
                configured,
            )];
            budget.rebound(1, &mut guests);
            Self {
                budget,
                guests,
                applied: 0.0,
            }
        }

        /// What the encoder is coded at, in decimal megabits, after `seconds`
        /// more of `sample`.
        fn run(&mut self, seconds: f64, sample: Sample) -> f64 {
            #[allow(
                clippy::cast_possible_truncation,
                clippy::cast_sign_loss,
                reason = "a test duration in frames"
            )]
            for _ in 0..(seconds * 60.0) as u32 {
                if let Some(rate) = self.budget.tick(&mut self.guests, &[sample]) {
                    self.applied = rate;
                }
            }
            to_decimal_mbps(self.applied)
        }

        /// The lowest rate the encoder is coded at over `seconds` of `sample`.
        fn lowest(&mut self, seconds: f64, sample: Sample) -> f64 {
            let mut lowest = f64::MAX;
            #[allow(
                clippy::cast_possible_truncation,
                clippy::cast_sign_loss,
                reason = "a test duration in frames"
            )]
            for _ in 0..(seconds * 60.0) as u32 {
                if let Some(rate) = self.budget.tick(&mut self.guests, &[sample]) {
                    self.applied = rate;
                }
                lowest = lowest.min(to_decimal_mbps(self.applied));
            }
            lowest
        }
    }

    /// **A clean path reaches the configured rate within three seconds.** The
    /// controller used to open every guest at the one-megabit floor and climb
    /// about one and a half megabits a second, so a thirty-megabit stream
    /// spent its first twenty seconds at a rate that codes a 1080p desktop at
    /// 25 to 30 dB.
    #[test]
    fn a_clean_path_reaches_the_configured_rate_within_three_seconds() {
        let mut seated = Seated::new(30.0);
        let at = seated.run(3.0, STILL_DESKTOP);
        assert!(
            at > 29.0,
            "a clean path was coded at {at:.2} Mbit/s three seconds in, against 30 configured"
        );
    }

    /// **Raising the bitrate never lowers it.** A live change re-bounds the
    /// controller, and re-bounding used to arm a snap to the floor, so asking
    /// for more put a thirty-megabit stream back at one megabit for the next
    /// twenty seconds -- which is why raising the bitrate made nothing better.
    #[test]
    fn raising_the_bitrate_never_lowers_the_rate() {
        let mut seated = Seated::new(30.0);
        seated.run(30.0, STILL_DESKTOP);
        seated.budget.reconfigure(
            from_decimal_mbps(50.0),
            from_decimal_mbps(1.0),
            &mut seated.guests,
        );
        let lowest = seated.lowest(30.0, STILL_DESKTOP);
        assert!(
            lowest > 29.0,
            "raising the bitrate to 50 dropped the stream to {lowest:.2} Mbit/s"
        );
        let at = seated.run(0.0, STILL_DESKTOP);
        assert!(at > 49.0, "the raise never arrived: {at:.2} Mbit/s");
    }

    /// **A guest arriving divides the rate; it does not reset it.** The
    /// stream is coded at the slowest guest's rate, so it follows the
    /// newcomer's own start for the moment that takes; the guest already
    /// seated keeps its rate, divided, rather than starting over.
    #[test]
    fn a_guest_arriving_halves_the_rate_rather_than_resetting_it() {
        let mut seated = Seated::new(30.0);
        seated.run(30.0, STILL_DESKTOP);
        seated.guests.push(Controller::new(
            lowlat_core::congestion::DEFAULT_LEVEL,
            1.0,
            30.0,
        ));
        seated.budget.rebound(2, &mut seated.guests);
        let mut lowest = f64::MAX;
        for _ in 0..(3 * 60) {
            if let Some(rate) = seated
                .budget
                .tick(&mut seated.guests, &[STILL_DESKTOP, STILL_DESKTOP])
            {
                seated.applied = rate;
            }
            lowest = lowest.min(to_decimal_mbps(seated.guests[0].rate_mbps()));
        }
        assert!(
            lowest > 14.0,
            "a second guest dropped the first one to {lowest:.2} Mbit/s, not to half of 30"
        );
        let at = to_decimal_mbps(seated.applied);
        assert!(
            at > 14.0,
            "three seconds after a second guest arrived the stream was at {at:.2} Mbit/s"
        );
    }

    /// **One congested moment on a still desktop costs a cut, not the
    /// stream.** The cut used to land on seven tenths of the measured peak,
    /// and a desktop that sends only what changes measures about a megabit,
    /// so a single congested tick put a thirty-megabit stream on the floor.
    /// The cut is now bounded below by the rate coded: about half of it.
    #[test]
    fn one_congested_moment_on_a_still_desktop_is_a_cut_and_not_the_floor() {
        let mut seated = Seated::new(30.0);
        seated.run(30.0, STILL_DESKTOP);
        let congested = Sample {
            window: 1000,
            stale: 900,
            measured_mbps: 0.5,
        };
        let after = seated.run(1.0 / 60.0, congested);
        assert!(
            (14.0..=22.0).contains(&after),
            "one congested tick took 30 Mbit/s to {after:.2}, where a cut is to about half"
        );
    }

    /// **And a path that stays congested is still backed off to the floor**,
    /// a cut a second, whatever the measured throughput says. That is the
    /// response the changes above must not weaken.
    #[test]
    fn a_path_that_stays_congested_is_backed_off_to_the_floor() {
        for measured_mbps in [0.5, 5.0, 40.0] {
            let mut seated = Seated::new(30.0);
            seated.run(5.0, STILL_DESKTOP);
            let congested = Sample {
                window: 1000,
                stale: 900,
                measured_mbps,
            };
            let mut at = 30.0;
            for second in 1..=10 {
                let next = seated.run(1.0, congested);
                assert!(
                    next < at || next <= 1.0 + 1e-6,
                    "second {second} of congestion did not lower {at:.2} (measured {measured_mbps})"
                );
                at = next;
            }
            assert!(
                at <= 1.0 + 1e-6,
                "ten seconds of congestion left the stream at {at:.2} Mbit/s (measured {measured_mbps})"
            );
        }
    }
}
