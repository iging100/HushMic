//! Takes out what a microphone picks up below 60 Hz: the shaking of the desk and the building. Nobody hears it and no voice is
//! there, but it can be stronger than everything else in a quiet room. Then the model took the room for a voice and let more
//! through, and the strong half of the slider never found it quiet. A Butterworth low cut, 24 dB per octave, no delay.
const CUT: f64 = 60.0;
const RATE: f64 = 48000.0;
const Q: [f64; 2] = [0.541_196_1, 1.306_563];

#[derive(Default)]
pub struct Rumble {
    s: [[f64; 2]; 2],
}

impl Rumble {
    pub fn reset(&mut self) {
        *self = Self::default();
    }

    pub fn run(&mut self, x: &[f32], out: &mut Vec<f32>) {
        out.clear();
        let w = 2.0 * std::f64::consts::PI * CUT / RATE;
        let c = Q.map(|q| {
            let (alpha, cos) = (w.sin() / (2.0 * q), w.cos());
            let a0 = 1.0 + alpha;
            ((1.0 + cos) / 2.0 / a0, -2.0 * cos / a0, (1.0 - alpha) / a0)
        });
        for &v in x {
            let mut v = if v.is_finite() { v as f64 } else { 0.0 };
            for (s, (b, a1, a2)) in self.s.iter_mut().zip(c) {
                let y = b * v + s[0];
                s[0] = s[1] - 2.0 * b * v - a1 * y;
                s[1] = b * v - a2 * y;
                v = y;
            }
            out.push(v as f32);
        }
        for s in self.s.iter_mut().flatten() {
            if s.abs() < 1e-30 {
                *s = 0.0; // after a long silence: such tiny numbers are slow to work with
            }
        }
    }
}
