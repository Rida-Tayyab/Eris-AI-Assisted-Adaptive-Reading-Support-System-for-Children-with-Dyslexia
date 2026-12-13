# Sound clips for 1A

1A plays these recordings in order ("listen to the sounds, then say the word"). The backend sends
their URLs in `prompt.audio.clips` and serves them at `/item-sounds/<sound>.wav`.

One file per sound of every served (core) 1A item, named after the sound as it appears in its `sounds` list
(`backend/app/seed/content/items.json`): `m.wav`, `a.wav`, `n.wav`, `s.wav`, `i.wav`, `t.wav`.

- The sound, not the letter name: "mmm", not "em"; "a" as in "man".
- WAV, mono, about half a second, with no silence before or after.
- A quiet room and the same voice for every clip.

Seeding refuses a 1A item whose sounds have no clip here.
