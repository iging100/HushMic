//! YetiNoise engine: DeepFilterNet3 (Hendrik Schroeter, MIT/Apache-2.0, https://github.com/Rikorose/DeepFilterNet) packaged
//! as a VST2-style plugin dll so Equalizer APO can load it. The model code is in `deep_filter`; ours are the glue, the
//! filter slider (`tune.rs`), a low cut for the shaking nobody hears (`rumble.rs`) and the plugin's binary interface. Mono processing (left and right are mixed, both outputs get
//! the result), 48 kHz only (other rates pass through). Latency: 1920 samples (40 ms) = the model's own 30 ms (10 ms of
//! frame overlap and 20 ms of looking ahead) and one 10 ms frame, because the host may ask for any block size.
//!
//! One parameter, "Filter": the slider, 0..1 (0.5 = recommended = the model's own output). It is applied by each copy after
//! the shared model, so it never stops copies from sharing.
//!
//! Shared work (2026-12-20): Windows starts one copy of the plugin for every kind of recording stream (a call,
//! the Sound settings page, a recorder...), all inside audiodg and all on ONE real-time thread. Each copy ran the
//! model on the very same microphone samples, and three copies of the engine of that time (~40% of a core each) went past 100%: the voice
//! broke up. Now every copy registers a "core" (model + its history) in a process-wide list. A copy whose input
//! matches what an active core already has (same samples, found by content) uses that core's result instead of
//! running the model again; whoever arrives first in a cycle pushes the new samples, the others only read.
//! Copies always move to the OLDEST matching core, so they converge on one. Safety net: if distinct streams still
//! cost too much, the newer cores pass their input through (same delay) instead of leaving gaps.
mod rumble;
mod tune;
#[cfg(test)]
mod tests;

use std::collections::VecDeque;
use std::ffi::c_void;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, Weak};
use std::time::Instant;

use df::tract::{DfParams, DfTract, RuntimeParams};
use ndarray::{ArrayView2, ArrayViewMut2};
use rumble::Rumble;
use tune::Tune;

const HOP: usize = 480; // one model frame, 10 ms
const MODEL_DELAY: usize = 3 * HOP; // what the model gives for a frame is the sound this much earlier
const DLY: usize = MODEL_DELAY + HOP;
const DELAY: u64 = DLY as u64; // output sample t = cleaned input sample t - DELAY
const HIST: usize = 48000 * 2; // history kept by a core (input and output), 2 s
const MINE: usize = 48000 / 4; // own recent input kept by a copy, for matching, 250 ms
const PAT: usize = 256; // samples compared to recognise the same stream
const ACTIVE_MS: u64 = 300; // a core fed within this time is "active"
const RETRY_MS: u64 = 30_000; // a core passing through because of load tries the model again after this
const TOL: f32 = 1e-6; // same stream = same samples (bit-equal in practice)

static MODEL: &[u8] = include_bytes!("../models/DeepFilterNet3_onnx.tar.gz");

#[repr(C)]
pub struct AEffect {
    magic: i32,
    dispatcher: extern "C" fn(*mut AEffect, i32, i32, isize, *mut c_void, f32) -> isize,
    process: extern "C" fn(*mut AEffect, *mut *mut f32, *mut *mut f32, i32),
    set_parameter: extern "C" fn(*mut AEffect, i32, f32),
    get_parameter: extern "C" fn(*mut AEffect, i32) -> f32,
    num_programs: i32,
    num_params: i32,
    num_inputs: i32,
    num_outputs: i32,
    flags: i32,
    resvd1: isize,
    resvd2: isize,
    initial_delay: i32,
    real_qualities: i32,
    off_qualities: i32,
    io_ratio: f32,
    object: *mut c_void,
    user: *mut c_void,
    unique_id: i32,
    version: i32,
    process_replacing: extern "C" fn(*mut AEffect, *mut *mut f32, *mut *mut f32, i32),
    process_double_replacing: *mut c_void,
    future: [u8; 56],
}

fn dbg(m: &str) {
    if let Ok(p) = std::env::var("YETINOISE_LOG") {
        use std::io::Write;
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(p) {
            let _ = writeln!(f, "{}", m);
        }
    }
}

struct Model(DfTract);
// Not Send by itself because tract keeps Rc pointers inside. All of them belong to this one model (`fresh` shares none with
// another), and a model is only ever used through the Mutex of its core, so the whole of it moves between threads together.
unsafe impl Send for Model {}

/// A model at the start of a session. The file is read and prepared once per process; later ones are made from the first.
fn load() -> Option<Model> {
    static M: OnceLock<Option<Mutex<Model>>> = OnceLock::new();
    let first = M.get_or_init(|| {
        // the thresholds DeepFilterNet's own program uses: below -15 dB of speech the frame is silenced, above 35 dB it is
        // left as it is
        let rp = RuntimeParams::default_with_ch(1).with_thresholds(-15.0, 35.0, 35.0);
        let m = catch_unwind(|| DfParams::from_bytes(MODEL).and_then(|p| DfTract::new(p, &rp)));
        match m {
            Ok(Ok(m)) if m.hop_size == HOP && m.fft_size == 2 * HOP && m.lookahead * HOP + HOP == MODEL_DELAY => Some(Mutex::new(Model(m))),
            Ok(Err(e)) => {
                dbg(&format!("model: {e:?}"));
                None
            }
            _ => None,
        }
    });
    first.as_ref().and_then(|m| lk(m).0.fresh().ok()).map(Model)
}

// ------------------------------------------------------------------ process-wide state

static START: OnceLock<Instant> = OnceLock::new();
static NEXT_ID: AtomicU64 = AtomicU64::new(1);
static REG: Mutex<Vec<Weak<Shared>>> = Mutex::new(Vec::new());
static FRAMES_MODEL: AtomicU64 = AtomicU64::new(0);
static FRAMES_DRY: AtomicU64 = AtomicU64::new(0);

fn now_ms() -> u64 {
    START.get_or_init(Instant::now).elapsed().as_millis() as u64 + 1 // never 0 (0 = "never fed")
}

/// (go to pass-through above, come back below): share of one core the model may take in all cores together.
/// YETINOISE_LOAD_LIMIT overrides it (only for offline tests).
fn limits() -> (f64, f64) {
    static L: OnceLock<(f64, f64)> = OnceLock::new();
    *L.get_or_init(|| match std::env::var("YETINOISE_LOAD_LIMIT").ok().and_then(|v| v.parse::<f64>().ok()) {
        Some(v) if v > 0.0 => (v, v * 0.7),
        _ => (0.90, 0.60),
    })
}

fn lk<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    match m.lock() {
        Ok(g) => g,
        Err(p) => p.into_inner(),
    }
}

/// Live cores, oldest first. The registry lock is never held while a core is locked by this function's callers.
fn cores() -> Vec<Arc<Shared>> {
    let mut reg = lk(&REG);
    reg.retain(|w| w.strong_count() > 0);
    let mut v: Vec<Arc<Shared>> = reg.iter().filter_map(|w| w.upgrade()).collect();
    v.sort_by_key(|s| s.st.id);
    v
}

/// Load of the OTHER active cores that run the model, and whether no older one is active.
fn load_of_others(id: u64, now: u64) -> (f64, bool) {
    let mut sum = 0.0;
    let mut oldest = true;
    for s in cores() {
        if s.st.id == id || !s.st.active(now) || s.st.bypass.load(Relaxed) {
            continue;
        }
        sum += s.st.cost.load(Relaxed) as f64 / 10_000.0;
        if s.st.id < id {
            oldest = false;
        }
    }
    (sum, oldest)
}

struct Stats {
    id: u64,
    cost: AtomicU32,      // model time per 10 ms hop, as a share of the hop, x 10000
    bypass: AtomicBool,   // passing the input through because of load
    last_feed: AtomicU64, // now_ms() of the last new samples, 0 = never
}

impl Stats {
    fn active(&self, now: u64) -> bool {
        let l = self.last_feed.load(Relaxed);
        l != 0 && now.saturating_sub(l) <= ACTIVE_MS
    }
}

struct Shared {
    st: Stats,
    core: Mutex<Core>,
}

/// One model with its STFT state and the history of what it was given (hin) and what it gave (hout), both
/// indexed by the core's own sample count (index % HIST).
struct Core {
    net: Option<Model>,
    out: Vec<f32>,
    frame: Vec<f32>,  // input not yet given to the model, less than one frame between calls
    rumble: Rumble,
    given: Vec<f32>,  // the frame as the model gets it
    skip: u64,        // output frames still to drop: they belong to the time before the session
    pos: u64,         // samples given so far
    fstart: u64,      // output is final for every index below this
    valid_from: u64,  // output below this belongs to an earlier session: read as silence
    hin: Vec<f32>,
    hout: Vec<f32>,
    real_cost: f64,
    bypass_since: u64,
}

impl Core {
    fn new() -> Self {
        Core {
            net: load(),
            out: vec![0.0; HOP],
            frame: Vec::with_capacity(HOP * 8),
            rumble: Rumble::default(),
            given: Vec::with_capacity(HOP),
            skip: (MODEL_DELAY / HOP) as u64,
            pos: 0,
            fstart: 0,
            valid_from: 0,
            hin: vec![0.0; HIST],
            hout: vec![0.0; HIST],
            real_cost: 0.0,
            bypass_since: 0,
        }
    }

    /// Start a new session at the current position (old history reads as silence).
    fn fresh(&mut self) {
        self.frame.clear();
        self.rumble.reset();
        self.fstart = self.pos;
        self.valid_from = self.pos;
        self.skip = (MODEL_DELAY / HOP) as u64;
        self.restart();
    }

    /// The model forgets what it heard. A model that broke stays off.
    fn restart(&mut self) {
        if self.net.is_some() {
            self.net = load();
        }
    }

    fn push(&mut self, st: &Stats, x: &[f32]) {
        for &v in x {
            self.hin[(self.pos % HIST as u64) as usize] = v;
            self.frame.push(v);
            self.pos += 1;
        }
        while self.frame.len() >= HOP {
            self.step(st);
        }
        st.last_feed.store(now_ms(), Relaxed);
    }

    fn guard(&mut self, st: &Stats) {
        let now = now_ms();
        let (others, oldest) = load_of_others(st.id, now);
        let (enter, leave) = limits();
        if !st.bypass.load(Relaxed) {
            if (!oldest && others + self.real_cost > enter) || self.real_cost > 0.95 {
                st.bypass.store(true, Relaxed);
                self.bypass_since = now;
                dbg(&format!("core {} pass-through (others {:.2}, own {:.2})", st.id, others, self.real_cost));
            }
        } else if others + self.real_cost < leave || now.saturating_sub(self.bypass_since) > RETRY_MS {
            st.bypass.store(false, Relaxed);
            self.real_cost *= 0.5;
            self.restart();
            dbg(&format!("core {} model again", st.id));
        }
    }

    fn step(&mut self, st: &Stats) {
        self.guard(st);
        self.rumble.run(&self.frame[..HOP], &mut self.given); // here, not on the input: copies find each other by equal samples
        let mut dry = st.bypass.load(Relaxed) || self.net.is_none();
        if !dry {
            let t = Instant::now();
            if self.model_frame() {
                let c = t.elapsed().as_secs_f64() / (HOP as f64 / 48000.0);
                self.real_cost = self.real_cost * 0.95 + c * 0.05;
                st.cost.store((self.real_cost * 10_000.0).min(4e9) as u32, Relaxed);
                FRAMES_MODEL.fetch_add(1, Relaxed);
            } else {
                self.net = None; // broken: pass through from now on
                dry = true;
            }
        }
        if dry {
            FRAMES_DRY.fetch_add(1, Relaxed);
        }
        self.frame.drain(..HOP);
        if self.skip > 0 {
            self.skip -= 1;
            return;
        }
        for i in 0..HOP {
            let k = ((self.fstart + i as u64) % HIST as u64) as usize;
            self.hout[k] = if dry { self.hin[k] } else { self.out[i] };
        }
        self.fstart += HOP as u64;
    }

    fn model_frame(&mut self) -> bool {
        let net = match self.net.as_mut() {
            Some(n) => n,
            None => return false,
        };
        let (x, y) = (ArrayView2::from_shape((1, HOP), &self.given[..]), ArrayViewMut2::from_shape((1, HOP), &mut self.out[..]));
        let ok = match (x, y) {
            (Ok(x), Ok(y)) => matches!(catch_unwind(AssertUnwindSafe(|| net.0.process(x, y))), Ok(Ok(_))),
            _ => false,
        };
        ok && self.out.iter().all(|v| v.is_finite())
    }
}

// ------------------------------------------------------------------ one copy of the plugin

struct Plugin {
    own: Arc<Shared>,
    cur: Option<(Arc<Shared>, u64)>, // the core in use and its index for our next sample
    rate_ok: bool,
    mine: Vec<f32>, // our recent input, mine[u % MINE] for our sample u
    t: u64,         // our samples so far
    mine_from: u64, // mine holds valid samples from here on
    dry: VecDeque<f32>,
    mono: Vec<f32>,
    blocks: u32,
    tune: Tune,
    past: Vec<f32>, // the microphone at the time of the output samples
}

impl Plugin {
    fn new() -> Self {
        let id = NEXT_ID.fetch_add(1, Relaxed);
        let own = Arc::new(Shared {
            st: Stats { id, cost: AtomicU32::new(0), bypass: AtomicBool::new(false), last_feed: AtomicU64::new(0) },
            core: Mutex::new(Core::new()),
        });
        lk(&REG).push(Arc::downgrade(&own));
        let mut p = Plugin {
            own,
            cur: None,
            rate_ok: true,
            mine: vec![0.0; MINE],
            t: 0,
            mine_from: 0,
            dry: VecDeque::with_capacity(DLY * 4),
            mono: Vec::with_capacity(4096),
            blocks: 0,
            tune: Tune::new(),
            past: Vec::with_capacity(4096),
        };
        p.reset();
        p
    }

    fn broken(&self) -> bool {
        lk(&self.own.core).net.is_none()
    }

    fn reset(&mut self) {
        self.cur = None;
        self.mine_from = self.t;
        self.dry.clear();
        self.tune.reset();
        self.dry.extend(std::iter::repeat(0.0).take(DLY));
    }

    /// Where our sample `at` is in core `sh`, found by content. Two ways, because either side may be ahead:
    /// the core's latest PAT samples looked up in our recent input (we are level or ahead), or our latest PAT
    /// samples looked up in the core's history (we are behind). None if not found, or if the audio compared is
    /// (near) silent, which would match anything.
    fn locate(&self, sh: &Shared, at: u64) -> Option<u64> {
        let core = lk(&sh.core);
        if core.pos < core.valid_from + PAT as u64 {
            return None;
        }
        if let Some(c) = self.locate_ahead(&core, at) {
            return Some(c);
        }
        self.locate_behind(&core, at)
    }

    fn locate_behind(&self, core: &Core, at: u64) -> Option<u64> {
        if self.t < self.mine_from + PAT as u64 {
            return None;
        }
        let mut pat = [0.0f32; PAT];
        let mut energy = 0.0f64;
        for k in 0..PAT {
            let v = self.mine[((self.t - PAT as u64 + k as u64) % MINE as u64) as usize];
            pat[k] = v;
            energy += (v as f64) * (v as f64);
        }
        if energy < 1e-9 {
            return None;
        }
        // our samples end somewhere in the core's last MINE samples (not further back: we would be too late)
        let lo = core.valid_from.max(core.pos.saturating_sub(MINE as u64)) + PAT as u64;
        let mut e = core.pos;
        while e >= lo {
            let last = core.hin[((e - 1) % HIST as u64) as usize];
            if (last - pat[PAT - 1]).abs() <= TOL {
                let ok = (0..PAT).all(|k| {
                    (core.hin[((e - PAT as u64 + k as u64) % HIST as u64) as usize] - pat[k]).abs() <= TOL
                });
                if ok {
                    // our sample u <-> core index u - t + e
                    return (at + e).checked_sub(self.t);
                }
            }
            e -= 1;
        }
        None
    }

    fn locate_ahead(&self, core: &Core, at: u64) -> Option<u64> {
        let mut pat = [0.0f32; PAT];
        let mut energy = 0.0f64;
        for k in 0..PAT {
            let v = core.hin[((core.pos - PAT as u64 + k as u64) % HIST as u64) as usize];
            pat[k] = v;
            energy += (v as f64) * (v as f64);
        }
        if energy < 1e-9 {
            return None;
        }
        let lo = self.mine_from.max(self.t.saturating_sub(MINE as u64)) + PAT as u64;
        let mut e = self.t;
        while e >= lo {
            let last = self.mine[((e - 1) % MINE as u64) as usize];
            if (last - pat[PAT - 1]).abs() <= TOL {
                let ok = (0..PAT).all(|k| {
                    (self.mine[((e - PAT as u64 + k as u64) % MINE as u64) as usize] - pat[k]).abs() <= TOL
                });
                if ok {
                    // our sample u <-> core index u - e + pos
                    return (at + core.pos).checked_sub(e);
                }
            }
            e -= 1;
        }
        None
    }

    /// Give our current block (our samples start..t) to core `sh` at core index `c` and read our output.
    fn feed(&self, sh: &Shared, c: u64, out: &mut [f32]) -> bool {
        let n = self.mono.len();
        let start = self.t - n as u64;
        let mut core = lk(&sh.core);
        if c > core.pos {
            // we are ahead of the core: first give it our samples it has not got yet
            let gap = c - core.pos;
            if gap > (MINE - n) as u64 || start < gap || start - gap < self.mine_from {
                return false;
            }
            let from = start - gap;
            let fill: Vec<f32> = (from..start).map(|u| self.mine[(u % MINE as u64) as usize]).collect();
            core.push(&sh.st, &fill);
        }
        let pos = core.pos;
        if pos - c > (HIST - 4 * DLY - n) as u64 {
            return false; // too far behind
        }
        let overlap = ((pos - c) as usize).min(n);
        for i in 0..overlap {
            if (core.hin[((c + i as u64) % HIST as u64) as usize] - self.mono[i]).abs() > TOL {
                return false; // not the same stream (any more)
            }
        }
        if overlap < n {
            core.push(&sh.st, &self.mono[overlap..]);
        }
        for i in 0..n {
            let g = c + i as u64;
            out[i] = if g < DELAY || g - DELAY < core.valid_from || g - DELAY >= core.fstart {
                0.0
            } else {
                core.hout[((g - DELAY) % HIST as u64) as usize]
            };
        }
        true
    }

    fn run(&mut self, inl: &[f32], inr: &[f32], outl: &mut [f32], outr: &mut [f32]) {
        let n = outl.len();
        if !self.rate_ok || n == 0 {
            outl.copy_from_slice(&inl[..n]);
            outr.copy_from_slice(&inr[..n]);
            return;
        }
        let (el, er): (f32, f32) = (inl[..n].iter().map(|x| x * x).sum(), inr[..n].iter().map(|x| x * x).sum());
        let (wl, wr) = if er < 1e-12 { (1.0, 0.0) } else if el < 1e-12 { (0.0, 1.0) } else { (0.5, 0.5) };
        self.mono.clear();
        for i in 0..n {
            let v = wl * inl[i] + wr * inr[i];
            self.mono.push(v);
            self.mine[((self.t + i as u64) % MINE as u64) as usize] = v;
            self.dry.push_back(v);
        }
        self.t += n as u64;
        let start = self.t - n as u64;

        let mut done = false;
        // 1. the core we already use
        if let Some((sh, c)) = self.cur.clone() {
            if self.feed(&sh, c, outl) {
                self.cur = Some((sh.clone(), c + n as u64));
                done = true;
                self.blocks = self.blocks.wrapping_add(1);
                if self.blocks % 8 == 0 {
                    self.move_to_older(&sh);
                }
            } else {
                self.cur = None;
            }
        }
        // 2. an active core that already has our stream (oldest first)
        if !done {
            let now = now_ms();
            for sh in cores() {
                if !sh.st.active(now) {
                    continue;
                }
                if let Some(c) = self.locate(&sh, start) {
                    if self.feed(&sh, c, outl) {
                        self.cur = Some((sh.clone(), c + n as u64));
                        done = true;
                        break;
                    }
                }
            }
        }
        // 3. our own core, as a new session
        if !done && !self.own.st.active(now_ms()) {
            let own = self.own.clone();
            let c = {
                let mut core = lk(&own.core);
                core.fresh();
                core.pos
            };
            if self.feed(&own, c, outl) {
                self.cur = Some((own, c + n as u64));
                done = true;
            }
        }
        // the delayed input, kept in step for the rare case nothing above worked
        self.past.clear();
        while self.dry.len() > DLY {
            self.past.push(self.dry.pop_front().unwrap_or(0.0));
        }
        if done {
            self.tune.run(&self.past, &mut outl[..n]);
        } else {
            outl.copy_from_slice(&self.past[..n]);
        }
        outr.copy_from_slice(&outl[..n]);
    }

    /// Converge: if an OLDER active core carries our stream too, use it from the next block on.
    fn move_to_older(&mut self, cur: &Arc<Shared>) {
        let now = now_ms();
        for sh in cores() {
            if sh.st.id >= cur.st.id {
                break;
            }
            if !sh.st.active(now) {
                continue;
            }
            if let Some(c) = self.locate(&sh, self.t) {
                dbg(&format!("copy moves from core {} to core {}", cur.st.id, sh.st.id));
                self.cur = Some((sh.clone(), c));
                return;
            }
        }
    }
}

unsafe fn plugin<'a>(e: *mut AEffect) -> &'a mut Plugin {
    &mut *((*e).object as *mut Plugin)
}

extern "C" fn process_replacing(e: *mut AEffect, inp: *mut *mut f32, out: *mut *mut f32, n: i32) {
    unsafe {
        let p = plugin(e);
        let n = n.max(0) as usize;
        let ni = (*e).num_inputs as usize;
        let no = (*e).num_outputs as usize;
        // copies, because a host may hand the same buffers as input and output
        let inl: Vec<f32> = std::slice::from_raw_parts(*inp, n).to_vec();
        let inr: Vec<f32> = std::slice::from_raw_parts(*inp.add(if ni > 1 { 1 } else { 0 }), n).to_vec();
        let outl = std::slice::from_raw_parts_mut(*out, n);
        if no > 1 {
            let outr = std::slice::from_raw_parts_mut(*out.add(1), n);
            let _ = catch_unwind(AssertUnwindSafe(|| p.run(&inl, &inr, outl, outr)));
        } else {
            let mut tmp = vec![0.0f32; n];
            let _ = catch_unwind(AssertUnwindSafe(|| p.run(&inl, &inr, outl, &mut tmp)));
        }
    }
}

extern "C" fn process_acc(e: *mut AEffect, inp: *mut *mut f32, out: *mut *mut f32, n: i32) {
    unsafe {
        let n = n.max(0) as usize;
        let no = (*e).num_outputs as usize;
        let mut b0 = vec![0.0f32; n];
        let mut b1 = vec![0.0f32; n];
        let mut tmp: [*mut f32; 2] = [b0.as_mut_ptr(), b1.as_mut_ptr()];
        process_replacing(e, inp, tmp.as_mut_ptr(), n as i32);
        for i in 0..n {
            *(*out).add(i) += b0[i];
            if no > 1 {
                *(*out.add(1)).add(i) += b1[i];
            }
        }
    }
}

extern "C" fn set_parameter(e: *mut AEffect, i: i32, v: f32) {
    if i == 0 {
        unsafe { plugin(e) }.tune.set(v);
    }
}

extern "C" fn get_parameter(e: *mut AEffect, i: i32) -> f32 {
    if i == 0 {
        unsafe { plugin(e) }.tune.value()
    } else {
        0.0
    }
}

unsafe fn put(ptr: *mut c_void, s: &str) {
    let d = ptr as *mut u8;
    let b = s.as_bytes();
    for (k, c) in b.iter().enumerate() {
        *d.add(k) = *c;
    }
    *d.add(b.len()) = 0;
}

extern "C" fn dispatcher(e: *mut AEffect, op: i32, idx: i32, _val: isize, ptr: *mut c_void, opt: f32) -> isize {
    unsafe {
        match op {
            1 => {
                drop(Box::from_raw((*e).object as *mut Plugin));
                drop(Box::from_raw(e));
                0
            }
            4 => 0,
            8 => {
                // Equalizer APO matches this name with the word before the number in the filter file
                put(ptr, if idx == 0 { "Filter" } else { "" });
                0
            }
            10 => {
                let p = plugin(e);
                p.rate_ok = (opt - 48000.0).abs() < 1.0;
                p.reset();
                0
            }
            12 => {
                plugin(e).reset();
                0
            }
            35 => 1,
            45 | 48 => {
                put(ptr, "Yeti Noise");
                1
            }
            47 => {
                put(ptr, "YetiNoise");
                1
            }
            58 => 2400,
            _ => 0,
        }
    }
}

/// For offline tests only: [frames run through the model, frames passed through, live cores].
#[no_mangle]
pub extern "C" fn yetinoise_stats(out: *mut u64) {
    if out.is_null() {
        return;
    }
    unsafe {
        *out = FRAMES_MODEL.load(Relaxed);
        *out.add(1) = FRAMES_DRY.load(Relaxed);
        *out.add(2) = cores().len() as u64;
    }
}

#[no_mangle]
pub extern "C" fn VSTPluginMain(_host: *mut c_void) -> *mut AEffect {
    let p = match catch_unwind(Plugin::new) {
        Ok(p) => p,
        Err(_) => return std::ptr::null_mut(),
    };
    if p.broken() {
        dbg("model failed to load: passing the input through");
    }
    let e = Box::new(AEffect {
        magic: 0x56737450,
        dispatcher,
        process: process_acc,
        set_parameter,
        get_parameter,
        num_programs: 1,
        num_params: 1,
        num_inputs: 2,
        num_outputs: 2,
        flags: 1 << 4,
        resvd1: 0,
        resvd2: 0,
        initial_delay: DLY as i32,
        real_qualities: 0,
        off_qualities: 0,
        io_ratio: 1.0,
        object: Box::into_raw(Box::new(p)) as *mut c_void,
        user: std::ptr::null_mut(),
        unique_id: 0x486D4450, // 'HmDP'
        version: 1,
        process_replacing,
        process_double_replacing: std::ptr::null_mut(),
        future: [0; 56],
    });
    Box::into_raw(e)
}

#[no_mangle]
pub extern "C" fn main_plugin(host: *mut c_void) -> *mut AEffect {
    VSTPluginMain(host)
}
