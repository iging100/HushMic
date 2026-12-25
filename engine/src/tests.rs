//! Checks of the plugin as a host sees it. Run with `cargo test --release` (the model is slow without optimizing).
use super::*;
use std::f32::consts::PI;

struct Host(*mut AEffect);

impl Host {
    fn new(filter: Option<f32>, rate: f32) -> Host {
        let e = VSTPluginMain(std::ptr::null_mut());
        assert!(!e.is_null());
        unsafe {
            assert!(!plugin(e).broken(), "the model must load");
            ((*e).dispatcher)(e, 10, 0, 0, std::ptr::null_mut(), rate);
            if let Some(v) = filter {
                ((*e).set_parameter)(e, 0, v);
            }
        }
        Host(e)
    }

    fn run(&self, x: &[f32], block: usize) -> Vec<f32> {
        let mut y = vec![0.0f32; x.len()];
        for (a, b) in x.chunks(block).zip(y.chunks_mut(block)) {
            let (mut l, mut r, mut o) = (a.to_vec(), a.to_vec(), vec![0.0f32; a.len()]);
            let mut i = [l.as_mut_ptr(), r.as_mut_ptr()];
            let mut q = [b.as_mut_ptr(), o.as_mut_ptr()];
            unsafe { ((*self.0).process_replacing)(self.0, i.as_mut_ptr(), q.as_mut_ptr(), a.len() as i32) };
            assert_eq!(b, &o[..], "both outputs are the same");
        }
        y
    }
}

impl Drop for Host {
    fn drop(&mut self) {
        unsafe { ((*self.0).dispatcher)(self.0, 1, 0, 0, std::ptr::null_mut(), 0.0) };
    }
}

/// The tests share the process-wide list of cores, so they run one at a time.
fn alone() -> MutexGuard<'static, ()> {
    static M: Mutex<()> = Mutex::new(());
    lk(&M)
}

fn noise(n: usize, level: f32, mut seed: u32) -> Vec<f32> {
    (0..n)
        .map(|_| {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            (seed as f32 / u32::MAX as f32 - 0.5) * 2.0 * level
        })
        .collect()
}

/// A voice-like sound: a buzz of many harmonics with a syllable rhythm.
fn voice(n: usize) -> Vec<f32> {
    let mut p = 0.0f32;
    (0..n)
        .map(|i| {
            let t = i as f32 / 48000.0;
            p += (130.0 + 25.0 * (2.0 * PI * 1.3 * t).sin()) / 48000.0;
            let s: f32 = (1..26).map(|k| (2.0 * PI * p * k as f32).sin() / (1.0 + (k as f32 - 5.0).abs() * 0.5)).sum();
            s * 0.05 * (PI * 3.0 * t).sin().powi(2)
        })
        .collect()
}

fn db(x: &[f32]) -> f32 {
    10.0 * (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32 + 1e-20).log10()
}

#[test]
fn noise_is_removed_at_recommended() {
    let _g = alone();
    let x = noise(48000 * 3, 0.03, 7);
    let y = Host::new(None, 48000.0).run(&x, 480);
    assert!(db(&y[96000..]) < db(&x[96000..]) - 25.0, "{} {}", db(&y[96000..]), db(&x[96000..]));
}

/// What a desk microphone picks up from the building: 8 to 34 Hz, louder than the rest of a quiet room.
fn shaking(n: usize) -> Vec<f32> {
    (0..n).map(|i| [8.0f32, 13.0, 21.0, 34.0].iter().map(|f| (2.0 * PI * f * i as f32 / 48000.0).sin() * 0.02).sum()).collect()
}

fn add(a: &[f32], b: &[f32]) -> Vec<f32> {
    a.iter().zip(b).map(|(p, q)| p + q).collect()
}

#[test]
fn shaking_nobody_hears_is_taken_out_and_the_voice_stays() {
    let _g = alone();
    let (n, rest) = (48000 * 4, 96000..192000);
    let room = noise(n, 0.0005, 13);
    // recommended: far weaker (what is left lies under 60 Hz); strong: the slider finds the room quiet and closes
    for (filter, most) in [(None, db(&shaking(n)) - 20.0), (Some(0.75), -100.0)] {
        let y = Host::new(filter, 48000.0).run(&add(&room, &shaking(n)), 480);
        assert!(db(&y[rest.clone()]) < most, "{filter:?}: {}", db(&y[rest.clone()]));
    }
    let v = add(&voice(n), &room);
    let (a, b) = (Host::new(None, 48000.0).run(&v, 480), Host::new(None, 48000.0).run(&add(&v, &shaking(n)), 480));
    let differ: Vec<f32> = a.iter().zip(&b).map(|(p, q)| p - q).collect();
    let (voice, shaken, differ) = (db(&a[rest.clone()]), db(&b[rest.clone()]), db(&differ[rest]));
    assert!((voice - shaken).abs() < 1.0 && differ < voice - 12.0, "{voice} {shaken} {differ}"); // without the low cut: as loud as the voice
}

#[test]
fn output_does_not_depend_on_the_block_size_and_middle_is_untouched() {
    let _g = alone();
    let x: Vec<f32> = voice(48000 * 2).iter().zip(noise(48000 * 2, 0.01, 3)).map(|(a, b)| a + b).collect();
    let a = Host::new(None, 48000.0).run(&x, 480);
    for (block, filter) in [(128, None), (441, Some(0.5)), (1500, Some(7.0)), (480, Some(f32::NAN))] {
        let b = Host::new(filter, 48000.0).run(&x, block);
        assert!(a.iter().zip(&b).all(|(p, q)| p == q), "block {block}, filter {filter:?}");
    }
}

#[test]
fn latency_is_what_the_plugin_declares() {
    let _g = alone();
    let x = voice(48000 * 3);
    let h = Host::new(None, 48000.0);
    let y = h.run(&x, 480);
    let d = unsafe { (*h.0).initial_delay } as i64;
    let at = |k: i64| -> f64 { (60000..120000).map(|i| y[i] as f64 * x[(i as i64 - k) as usize] as f64).sum() };
    let best = (d - 700..d + 700).max_by(|a, b| at(*a).total_cmp(&at(*b))).unwrap();
    assert!((best - d).abs() <= 2, "declared {d}, measured {best}");
}

#[test]
fn slider_ends() {
    let _g = alone();
    let n = noise(48000 * 3, 0.02, 9);
    let rest = 96000..144000;
    let gentle = Host::new(Some(0.0), 48000.0).run(&n, 480);
    let less = db(&n[rest.clone()]) - db(&gentle[rest.clone()]);
    assert!((5.0..8.0).contains(&less), "gentle takes about 6 dB, took {less}");
    // a loud voice comes out the same at strong
    let v = voice(48000 * 3);
    let (a, b) = (Host::new(None, 48000.0).run(&v, 480), Host::new(Some(1.0), 48000.0).run(&v, 480));
    assert!((db(&a[rest.clone()]) - db(&b[rest])).abs() < 1.0);
}

#[test]
fn strong_silences_what_is_under_the_limit_without_chopping_words() {
    let tone = |level: f32, n: usize| -> Vec<f32> { (0..n).map(|i| (i as f32 * 0.03).sin() * level).collect() };
    let mut t = Tune::new();
    t.set(1.0); // the limit is at -30 dB
    let mut quiet = tone(0.01, 48000); // -43 dB
    t.run(&quiet.clone(), &mut quiet);
    assert!(db(&quiet[24000..]) < -120.0);
    // a loud word, a pause shorter than the hold, a loud word: the pause is not cut; long after the word it is silent
    let mut word = [tone(0.3, 9600), tone(0.01, 9600), tone(0.3, 9600), tone(0.01, 48000)].concat();
    let before = word.clone();
    t.run(&before, &mut word);
    assert_eq!(word[2400..28800], before[2400..28800]);
    assert!(db(&word[57600..]) < -120.0);
    let mut same = tone(0.01, 4800);
    let kept = same.clone();
    t.set(0.5);
    t.run(&vec![1.0; 4800], &mut same);
    assert_eq!(same, kept);
}

#[test]
fn copies_on_one_microphone_run_the_model_once() {
    let _g = alone();
    let x = noise(48000, 0.05, 11);
    let hosts = [Host::new(None, 48000.0), Host::new(Some(0.2), 48000.0), Host::new(None, 48000.0)];
    let before = FRAMES_MODEL.load(Relaxed);
    for b in x.chunks(480) {
        for h in &hosts {
            h.run(b, 480);
        }
    }
    let frames = FRAMES_MODEL.load(Relaxed) - before;
    assert!(frames < 130, "100 frames of sound, the model ran {frames} times");
}

#[test]
fn other_rates_pass_through_and_the_parameter_has_a_name() {
    let _g = alone();
    let x = noise(4410, 0.1, 5);
    let h = Host::new(None, 44100.0);
    assert_eq!(h.run(&x, 441), x);
    let mut name = [1u8; 64];
    unsafe {
        assert_eq!((*h.0).num_params, 1);
        ((*h.0).dispatcher)(h.0, 8, 0, 0, name.as_mut_ptr() as *mut c_void, 0.0);
        assert_eq!(&name[..7], b"Filter\0");
        ((*h.0).set_parameter)(h.0, 0, 0.25);
        assert_eq!(((*h.0).get_parameter)(h.0, 0), 0.25);
    }
}
