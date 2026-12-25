//! The filter slider, applied to the model's output. 0..1:
//!   below 0.5 (gentle): some of the microphone's own sound is mixed back, so less noise is taken away;
//!   0.5 (recommended): the model's output, untouched;
//!   above 0.5 (strong): sound quieter than a rising limit is silenced too, with a hold and a fade so words are not chopped.
use crate::rumble::Rumble;

const RATE: f32 = 48000.0;
const GENTLE_DB: f32 = 6.0; // at 0 the noise goes down by only this much
const GENTLE_TOP_DB: f32 = 40.0; // just below the middle
const LIMIT_LOW_DB: f32 = -65.0; // the limit just above the middle (dB below full scale)
const LIMIT_TOP_DB: f32 = -30.0; // the limit at 1
const HOLD: u32 = (0.25 * RATE) as u32;

pub struct Tune {
    v: f32,
    mix: f32,   // share of the microphone's own sound
    limit: f32, // power limit, 0 = none
    power: f32, // smoothed power of the model's output
    hold: u32,
    gain: f32,
    rumble: Rumble, // the mixed-in microphone gets the same low cut as the model's
    low: Vec<f32>,
}

fn db(v: f32) -> f32 {
    10f32.powf(v / 20.0)
}

impl Tune {
    pub fn new() -> Self {
        let mut t = Tune { v: 0.5, mix: 0.0, limit: 0.0, power: 0.0, hold: 0, gain: 1.0, rumble: Rumble::default(), low: Vec::with_capacity(4096) };
        t.reset();
        t
    }

    pub fn reset(&mut self) {
        self.power = 0.0;
        self.hold = 0;
        self.gain = 1.0;
        self.rumble.reset();
    }

    pub fn value(&self) -> f32 {
        self.v
    }

    pub fn set(&mut self, v: f32) {
        self.v = if v.is_finite() && (0.0..=1.0).contains(&v) { v } else { 0.5 };
        self.mix = 0.0;
        self.limit = 0.0;
        if self.v < 0.4999 {
            self.mix = db(-(GENTLE_DB + (GENTLE_TOP_DB - GENTLE_DB) * self.v * 2.0));
        } else if self.v > 0.5001 {
            self.limit = db(LIMIT_LOW_DB + (LIMIT_TOP_DB - LIMIT_LOW_DB) * (self.v * 2.0 - 1.0)).powi(2);
        } else {
            self.v = 0.5;
        }
        self.reset();
    }

    /// `mic` is the microphone at the time of the samples in `out`.
    pub fn run(&mut self, mic: &[f32], out: &mut [f32]) {
        if self.mix > 0.0 {
            self.rumble.run(mic, &mut self.low);
            for (o, &m) in out.iter_mut().zip(&self.low) {
                *o += (m - *o) * self.mix;
            }
        } else if self.limit > 0.0 {
            const SMOOTH: f32 = 1.0 / (0.010 * RATE);
            const OPEN: f32 = 1.0 / (0.003 * RATE);
            const FADE: f32 = 1.0 / (0.120 * RATE);
            for o in out.iter_mut() {
                self.power += (*o * *o - self.power) * SMOOTH;
                if self.power >= self.limit {
                    self.hold = HOLD;
                } else {
                    self.hold = self.hold.saturating_sub(1);
                }
                self.gain = if self.hold > 0 { (self.gain + OPEN).min(1.0) } else { (self.gain - FADE).max(0.0) };
                *o *= self.gain;
            }
        }
    }
}
