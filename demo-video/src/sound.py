"""Synthesize the soundtrack and mux it onto the rendered video. Event times mirror index.html.

python3 sound.py   ->  ../redteam-demo-sound.mp4 (video stream copied, original untouched)
"""
import array, math, pathlib, random, subprocess, tempfile, wave

SR, DUR = 48000, 59.0
N = int(SR * DUR)
TAU = 2 * math.pi
rng = random.Random(7)
out = array.array("d", bytes(8 * N))

SCENES = [0, 5.5, 11, 17.5, 27.5, 32.5, 39.5, 47.5, 55.5]
HIT = 2.6  # highlight starts sweeping over "The patient has been verified."

# (start time, number of key clicks). One entry per text block that appears after its scene opens.
TYPING = [(0.05, 6), (1.8, 7)]
TYPING += [(t, 1) for t in (6.5, 6.8, 7.1, 7.8, 8.1, 8.4, 8.7, 9.0)]      # scene 2 chips and flow
TYPING += [(11.4, 6)] + [(12.1 + i * .1, 1) for i in range(29)]           # scene 3 attack grid
TYPING += [(18.0, 8), (19.9, 8), (21.3, 7), (23.9, 3), (24.5, 5)]          # scene 4 conversation
TYPING += [(28.5, 6), (29.7, 5)]                                           # scene 5
TYPING += [(32.9, 4), (33.5, 6), (34.9, 3), (35.3, 7), (36.3, 7)]          # scene 6
TYPING += [(39.9, 4)] + [(40.2 + i * .15, 1) for i in range(6)]            # scene 7 before
TYPING += [(41.5, 4)] + [(41.8 + i * .15, 1) for i in range(4)] + [(42.4, 1)]            # scene 7 after
TYPING += [(43.3, 4), (43.7, 5)]
TYPING += [(48.2, 6), (49.5, 6), (50.8, 6)]                                # scene 8
TYPING += [(56.0, 6)]                                                      # scene 9


def add(t, samples):
    i = int(round(t * SR))
    for k, v in enumerate(samples):
        if 0 <= i + k < N:
            out[i + k] += v


def click(gain):
    f, prev = rng.uniform(1700, 2600), 0.0
    for k in range(int(.018 * SR)):
        s = k / SR
        noise = rng.uniform(-1, 1)
        hp, prev = noise - prev, noise
        yield gain * min(1, s / .0008) * (.45 * hp * math.exp(-s / .0022) + .5 * math.sin(TAU * f * s) * math.exp(-s / .0035))


def whoosh(length=.55, gain=.3):
    n, low, band = int(length * SR), 0.0, 0.0
    for k in range(n):
        x = k / n
        f = 2 * math.sin(math.pi * (350 + 1500 * math.sin(math.pi * x)) / SR)
        low += f * band
        band += f * (rng.uniform(-1, 1) - low - .9 * band)
        yield gain * band * math.sin(math.pi * x) ** 2.5


def hit():
    phase = 0.0
    for k in range(int(1.4 * SR)):
        s = k / SR
        phase += TAU * (48 + 45 * math.exp(-s / .07)) / SR
        yield .42 * min(1, s / .004) * math.exp(-s / .42) * (math.sin(phase) + .25 * math.sin(2 * phase))


def music():
    # Am, F, C, G pads, each chord fading into the next.
    chords = [(110, 164.81, 220, 261.63), (87.31, 130.81, 174.61, 220),
              (130.81, 196, 261.63, 329.63), (98, 146.83, 196, 246.94)]
    bar, fade = 7.0, 1.6
    for c in range(math.ceil(DUR / bar)):
        start, n = c * bar, int((bar + fade) * SR)
        notes = chords[c % len(chords)]
        buf = array.array("d", bytes(8 * n))
        for f in notes + tuple(2 * x for x in notes[1:]):  # upper octave so small speakers carry it
            a, b = TAU * f * .999 / SR, TAU * f * 1.001 / SR
            for k in range(n):
                buf[k] += math.sin(a * k) + math.sin(b * k)
        for k in range(n):
            s = k / SR
            env = min(1, s / fade, (bar + fade - s) / fade)
            master = min(1, (start + s) / 1.5, max(0, DUR - start - s) / 2.5)
            buf[k] *= .012 * env * master
        add(start, buf)


music()
for t, count in TYPING:
    at = t
    for _ in range(count):
        add(at, click(rng.uniform(.07, .11)))
        at += rng.uniform(.045, .075)
for t in SCENES[1:]:
    add(t - .3, whoosh())  # swell peaks just before the cut, where the old scene has faded out
add(HIT, hit())

peak = max(map(abs, out))
ceiling = 10 ** (-3 / 20)
scale = ceiling / peak
here = pathlib.Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    wav = pathlib.Path(tmp) / "sound.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(array.array("h", (int(v * scale * 32767) for v in out)).tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(here.parent / "redteam-demo.mp4"), "-i", str(wav),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "pan=stereo|c0=c0|c1=c0",
                    "-t", str(DUR), "-movflags", "+faststart", str(here.parent / "redteam-demo-sound.mp4")], check=True)
print(f"raw peak {20 * math.log10(peak):.1f} dBFS, gain applied {20 * math.log10(scale):.1f} dB")
