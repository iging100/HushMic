"""The automatic adjustment: three quiet seconds, then five of speech, and it knows how loud the microphone should be and where
the filter slider should stand. Only the listening and the decisions are here; core.py brings the sound and saves the result.

Everything is measured after the filter, because that is what other people hear. All loudness is in dB, 0 is the loudest there is."""
import math

# time, in milliseconds
COL = 20            # one column of live.py
SKIP = 600          # the first moment, with the click on the button in it, does not count
QUIET = 3000
TALK = 5000         # speech needed, short pauses between words included
LEAST = 3000        # enough if the person stops there, or after the volume had to be changed on the way
ENOUGH = 1000       # the least that can be judged, if no more comes: its loudness is less than 2 dB off
GAP = 300           # a pause up to this long belongs to the speech
PAUSE = 1500        # after one this long the person has finished
LATE = 3000         # nothing heard for this long: say so, or judge what there is
PATIENCE = 8000     # and for this long: give up
LIMIT = 16000       # the longest the speaking can take
SETTLE = 400        # after the volume changed, sound of the old one is still on its way

# loudness, in dB
AIM = -23           # a clear voice, with room for a louder word
NEAR = 3            # this close to it nothing is changed
HEAD = -6           # raising the volume leaves the tips of the voice below this
TIGHT = -2          # tips above this need more room, even if the voice is not too loud
WEAK = 5            # so far below AIM: tell the person to come closer. So far above it: to move away
FAR = 9             # so far below it: the microphone cannot help
TORN = 0.98         # the sound is cut off at the top
TORN_FOR = 160      # milliseconds of that, in all, and the volume goes down at once
DOWN = 12           # by this much
FLOOR = -60         # weaker than this is not speech
NOTHING = -80       # any microphone that is on gives more than this
EARLY = -35         # this loud in the quiet seconds: somebody spoke
APART = 10          # the person has to be this much louder than other voices in the room
OVER = 5            # the loudest moments of those voices, above what was measured
SPARE = 3           # the slider stays this far below the softest parts of the person's own speech
CLEAR = 14          # and this far below a clear voice, whatever was heard: nobody speaks like this all day
NOISY = 15          # noise this close to the voice is worth a word

LOWEST, HIGHEST = -65, -30   # what the slider silences just above its middle, and at its end (engine/src/tune.rs)
HOLD = 13                    # the columns it stays open after something louder than that


class Adjust:
    """hear() takes the columns one after the other. step: quiet, talk, then done or stop. In "stop" the volume is what it was before,
    and why says what happened: talked (other voices, or speech in the quiet seconds), silent, loud or far; core.py adds deaf."""

    def __init__(self, level, low, high, turn, room):
        """level, low, high: the microphone's volume now, its lowest and its highest. turn(level) sets it and returns where it really
        stands. room(up): the loudness after the filter of every column so far, had the microphone been that much louder."""
        self.home = self.level = level
        self._low, self._high, self._turn, self._room = low, high, turn, room
        self.step, self.part = "quiet", 0.0   # part: how much of this step is done, 0..1
        self.why = self.hint = self.tip = self.voices = ""
        self.filter = 50
        self._before, self._after = [], []
        self._raised, self._lowered, self._plan = False, 0, None

    def hear(self, before, after, top):
        """One column: the loudness before and after the filter, and its highest point, all 0..1."""
        if self.step == "quiet":
            self._quiet(before, after)
        elif self.step == "talk":
            self._talk(_db(before), _db(after), top)

    @property
    def busy(self):
        return self.step in ("quiet", "talk")

    def stop(self, why):
        self.step, self.why, self.hint = "stop", why, ""
        self.back()

    def back(self):
        """The volume as it was at the start."""
        if self.level != self.home:
            self.level = self._turn(self.home)

    def force(self):
        """Too far away, but the person wants what can be had."""
        if self.why == "far":
            self._finish()
            self.why = ""

    # ---------------------------------------------------------------- the quiet seconds

    def _quiet(self, before, after):
        self._before.append(_db(before))
        self._after.append(after)
        time = len(self._after) * COL - SKIP
        self.part = max(0, time) / QUIET
        if time < QUIET:
            return
        self._noise = _rank(self._before[SKIP // COL:], .5) - self.home   # with the volume at 0
        self._rest = self._what_is_left(self._after)
        if self._rest > EARLY:
            self.stop("talked")
            return
        self.step, self.part = "talk", 0.0
        self._time, self._need, self._settle = 0, TALK, 0
        self._listen()

    @staticmethod
    def _what_is_left(after):
        """The other voices in the room: noise does not get through the filter. A cough is too short to count."""
        return _rank([_db(a) for a in after[SKIP // COL:]], .9)

    # ---------------------------------------------------------------- the speech

    def _listen(self):
        self._before, self._after = [], []   # everything since then
        self._said, self._tops = [], []      # the columns with the person's voice
        self._heard, self._pause, self._torn = 0, PAUSE, 0

    def _talk(self, before, after, top):
        self._time += COL
        if self._settle > 0:
            self._settle -= COL
            return
        self._before.append(before)
        self._after.append(after)
        if after > max(FLOOR, self._rest + OVER):
            self._said.append(after)
            self._tops.append(top)
            self._pause = 0
        else:
            self._pause += COL
        if self._pause < GAP:
            self._heard += COL
            self._torn += COL * (top >= TORN)
        self.part = min(1, 1 - (self._need - self._heard) / TALK)
        said = len(self._said) * COL
        silence = self._time if said < GAP else self._pause
        if self.hint != "loud":
            self.hint = "wait" if silence >= LATE else ""
        if self._torn >= TORN_FOR:
            self._lower()
        elif self._time >= LATE and not self._raised and self.level < self._high - 9 and self._too_weak():
            self._raised = True
            self._move(self._high - 6)
        elif self._heard >= self._need or (self._heard >= LEAST and self._pause >= PAUSE):
            self._judge()
        elif self._time >= LIMIT or silence >= (LATE if said >= ENOUGH else PATIENCE):
            if said >= ENOUGH:
                self._judge()
            else:
                self.stop("talked" if self._rest > FLOOR else "silent")

    def _lower(self):
        if self._lowered == 2 or self.level <= self._low + .5:   # still torn: it is not the volume
            self.stop("loud")
            return
        self._lowered += 1
        self.hint = "loud"
        self._move(self.level - DOWN)

    def _too_weak(self):
        """The microphone hears something, but so weakly that the filter takes it for noise. Or its volume is all the way down."""
        sound = sum(b > self._noise + self.level + 8 for b in self._before) * COL
        return self._heard * 3 <= sound >= 1000 or max(self._before) < NOTHING

    def _move(self, level):
        """Another volume in the middle of the speech, and listen again. More of the room may come through the filter now."""
        self._set(level)
        self._need, self._settle = LEAST, SETTLE
        self._listen()

    def _set(self, level):
        self.level = self._turn(min(max(level, self._low), self._high))
        self._rest = self._what_is_left(self._room(self.level - self.home))

    # ---------------------------------------------------------------- the result

    def _judge(self):
        voice, top = _power(self._said), _db(_rank(self._tops, .98))
        up = AIM - voice if abs(AIM - voice) > NEAR else 0
        if up > 0:
            up = min(up, max(0, HEAD - top))
        elif top > TIGHT:
            up = min(up, HEAD - top)
        level = min(max(self.level + up, self._low), self._high)
        self._plan = level, voice - self.level, [a - self.level for a in self._after]   # the speech with the volume at 0
        if voice + level - self.level < AIM - FAR:
            self.stop("far")
        elif voice - self._rest < APART:
            self.stop("talked")
        else:
            self._finish()

    def _finish(self):
        level, voice, speech = self._plan
        if abs(level - self.level) > .05:
            self._set(level)
        if voice + self.level > AIM + WEAK:   # it does not go down, or not far enough
            self.stop("loud")
            return
        self._choose_filter([a + self.level for a in speech])
        noisy = self._noise + self.home > NOTHING and voice - self._noise < NOISY
        self.tip = "far" if voice + self.level < AIM - WEAK else "noisy" if noisy else ""
        self.step, self.hint, self.part = "done", "", 1

    def _choose_filter(self, speech):
        """The recommended place, unless other voices get through it. Then just above them, if that takes nothing from the person."""
        if self._rest + OVER <= LOWEST:
            return
        strong = _rank(speech, .9)
        own = [max(speech[max(0, i - HOLD + 1):i + 1]) for i, a in enumerate(speech) if a > max(-55, strong - 22)] or [strong]
        line = min(self._rest + OVER, _rank(own, .02) - SPARE, AIM - CLEAR)
        if line < self._rest + 2:
            self.voices = "loud"
        else:
            self.voices = "blocked"
            self.filter = math.ceil(50 + 50 * (line - LOWEST) / (HIGHEST - LOWEST))


def _db(a):
    return 20 * math.log10(a) if a > 1e-5 else -100.0


def _rank(values, part):
    """The value that this part of them stays below."""
    return sorted(values)[int((len(values) - 1) * part)]


def _power(values):
    """The loudness of all of them together."""
    return 10 * math.log10(sum(10 ** (v / 10) for v in values) / len(values))
