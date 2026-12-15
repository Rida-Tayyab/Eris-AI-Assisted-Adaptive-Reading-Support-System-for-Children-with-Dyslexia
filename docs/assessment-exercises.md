# Assessment exercise bank (draft, for pipeline testing)

Draft content for testing the `eris_assessment` engine and the `eris` pipeline. Word choices follow
common grade-band sight-word lists and need review by the remedial therapist before real use.
This is a reading-support screening activity, not a diagnostic tool.

## 0. How to use

There are two files with the same content:

| File | For | Use it to |
|---|---|---|
| `docs/assessment-exercises.md` (this file) | people | read the exercises, see what to say, plan recordings |
| `docs/assessment-exercises.json` | scripts | drive tests; one record per item, with every attempt and its expected result |

Workflow:
1. **List what to record.** `python scripts/run_exercises.py --list` (add `--stage 1`, `--task 1A` or `--ids 1A_01 P3A` to narrow it).
   Each speech attempt is one file name plus what to say, for example `1A_01_error.wav   say: men`.
2. **Record** each clip as a 16 kHz mono WAV with exactly that file name and put them all in one folder, for example `recordings/`.
   Tap attempts need no audio.
3. **Run them.** `python scripts/run_exercises.py --run --audio-dir recordings/` (same filters work). It sends each clip to the matching
   `eris_assessment` call and prints expected next to actual, with `OK` or `DIFF` for the correct/incorrect check.
   Run it from an environment where the `eris` dependencies (torch, NeMo) are installed; `--list` needs nothing.
4. **Read the output.** `OK` means the engine agrees with the exercise. `DIFF` is worth a look: either the recording or the pipeline is off.
   Lines starting `check against:` give values to compare by eye (accuracy, WPM, long-pause count), because those are approximate.
   Missing files are listed, not treated as failures.
5. **Your own scripts.** Load the JSON and loop over `items[*].attempts[*]`. Each attempt has `mode` (`speech` or `tap`), `file` or `tapped`,
   `engine_call` (the method to call on `AssessmentEngine`) and `expect`. Items carry `target` (the word, letter or full passage text) and, where
   needed, `level`, `passage`, `question_type` and `benchmark_wpm`. `scenarios` holds the end-to-end profile checks from section 6.

`pytest` includes `backend/tests/test_exercise_bank.py`, which fails if the JSON, this file, the seeded Stage 1 items or the runner drift apart.

Recording notes:

- Record one clip per item (16 kHz mono WAV). Passages are one clip each. Name clips `<item_id>_<variant>.wav`.
- Trim leading and trailing silence on passage clips: the fluency calculation divides by the whole clip length.
- Each exercise has a **correct** recording and at least one **error** recording, so you can check both
  directions. "Expect" columns describe what the pipeline should report; they are checks, not guarantees.
- 1B and 1C are spoken (config 1.12.0, following the assessment flow chart and the app): the child
  says the word's sounds one at a time (1B) or the sound of the letters shown (1C). 1E (hear a
  letter name, tap it) was removed in the same version, so all of Stage 1 is spoken.

| Task | Engine call |
|---|---|
| 1A | `administer_blending(audio, target, item_id)` |
| 1B | `administer_segmenting(audio, target_word, item_id)` |
| 1C | `administer_letter_sound(audio, letter, item_id)` |
| 1D | `administer_sight_word(audio, word, item_id, level=None)` |
| 2A-2D | `administer_sight_word(audio, word, item_id, level=1..4)` |
| 2E | `administer_nonword(audio, nonword, item_id)` |
| S3 | `administer_connected_text(audio, passage, item_id)` |
| S4 | `administer_fluency(audio, passage, item_id, grade_wpm_benchmark=60)` (same clip as S3) |
| S5 | `record_comprehension(question_type, correct, item_id)` |

---

## 1. Stage 1: foundational skills

Mic check (unscored): say "hello". Practice (unscored): read **pan**. Order (config 1.15.0):
1C letter sounds first, then 1A, 1B, the practice word and 1D.
Items marked core are the 12 scored items; reserve items are used for the borderline round.
These match the placeholder items in `backend/app/seed/stage1_items.py`.

### 1A Blend (speech): the child sees the sounds as letter tiles and says the word

Since config 1.15.0 the sounds are shown, one letter tile each, and nothing is played. Since
1.16.0 each tile is written as a sound: /m/ /a/ /n/. The child says the whole word. (Before, the app played a recorded clip for each sound; the clips are still
served under `/item-sounds` for when 1A plays its sounds again.)

| ID | Pool | Sounds shown | Target | Correct recording | Error recording | Expect |
|---|---|---|---|---|---|---|
| 1A_05 | core | m a n | man | "man" | "men" | correct / incorrect |
| 1A_06 | core | s i t | sit | "sit" | "sat" | correct / incorrect |
| 1A_03 | reserve | /p/ /e/ /n/ | pen | "pen" | "pin" | correct / incorrect |
| 1A_04 | reserve | /d/ /o/ /g/ | dog | "dog" | "dig" | correct / incorrect |

Also record two extra clips for 1A_01:
- **silent** (3 seconds of silence): the backend marks this `unscorable`, never wrong. The `eris_assessment` engine has no
  unscorable status and will report `correct = False`, so expect a difference here.
- **"umm... I don't know"**: the child responded but not with the target, so this is scored incorrect.

### 1B Segment: say each sound in the word

The word and its picture are shown and the app says "Say each sound in the word moon." The scorer
is right only when every one of the word's sounds was said (no phone judged an error candidate),
so another word or a wrong sound is wrong. Forced alignment has no idea of pauses, so "moon" said
as one word is also right: 1B checks that the word's sounds were said, not that they were said
apart (a known limit of `score_segmenting`).

| ID | Pool | Word | Sounds | Speech correct (say each sound) | Speech error |
|---|---|---|---|---|---|
| 1B_05 | core | moon | m-oo-n | "m ... oo ... n" | "m ... n" (a sound left out) |
| 1B_06 | core | fish | f-i-sh | "f ... i ... sh" | "f ... i ... s" (a different sound) |
| 1B_03 | reserve | me | m-ee | "m ... ee" | "m ... ee ... e" |
| 1B_04 | reserve | frog | f-r-o-g | "f ... r ... o ... g" | "f ... o ... g" (3 sounds) |

### 1C Letter-sound: say the sound of the letters shown

The letters are shown; nothing is played (the sound is the answer). Say the sound, not the letter
name. Correct when the sound was heard with at most one vowel before and one after it, and no other
consonant: "tuh", and also a letter name ("em", "tee"), which keeps the sound, are accepted because
children and accents add a vowel; a word ("moon") or a different sound ("ch" for sh) is wrong
(config 1.13.0, `letter_sound`). So 1C does not tell a letter name from a letter sound.

| ID | Pool | Shown | Speech correct | Speech error |
|---|---|---|---|---|
| 1C_01 | core | m | "mmm" (also "em") | "moon" (a word) |
| 1C_02 | core | sh | "shh" | "ch" |
| 1C_06 | core | p | "p" (also "puh", "pee") | "pot" (a word) |
| 1C_04 | reserve | ch | "ch" | "sh" |
| 1C_05 | reserve | s | "sss" | "zzz" |

### 1D Simple decoding: read the word aloud

| ID | Pool | Word | Correct recording | Error recording | Expect on error |
|---|---|---|---|---|---|
| 1D_01 | core | sun | "sun" | "sin" | substitution, close to target |
| 1D_02 | core | bed | "bed" | "bad" | substitution, close to target |
| 1D_03 | core | map | "map" | "mop" | substitution, close to target |
| 1D_04 | reserve | cup | "cup" | "pup" | substitution |
| 1D_05 | reserve | pig | "pig" | "dog" | substitution, not close (whole word) |

Add one **slow-start** variant of 1D_01: wait about 3 seconds, then say "sun". Expect correct, with a late first-word time (hesitation signal).

---

## 2. Stage 2: decoding

### 2A-2D Word ladder (3 words per level, 1 spare per level)

Since config 1.15.0 only the first word is served at levels 1-3 (and, from, found)
and the first two at level 4 (together, laugh); one correct word passes a level. The other words
are spares.

Level bands follow common grade-band sight-word lists. Homophones are avoided so the
word ASR has one right answer.

| Level | Task | Band | Word 1 | Word 2 | Word 3 | Spare |
|---|---|---|---|---|---|---|
| 1 | 2A | pre-primer / primer | and | she | play | with |
| 2 | 2B | grade 1 | from | stop | think | them |
| 3 | 2C | grade 2 | found | sleep | because | which |
| 4 | 2D | grade 3 / multi-syllable | together | laugh | carry | myself |

Record every word once correctly. Then record these error variants:

| Word | Error recording | Expect |
|---|---|---|
| and | "an" | incorrect |
| she | "see" | incorrect, substitution |
| play | "plan" | incorrect, substitution |
| with | "wit" | incorrect |
| from | "form" | incorrect |
| stop | "step" | incorrect, substitution |
| think | "sink" | incorrect, substitution |
| them | "then" | incorrect, substitution |
| found | "fond" | incorrect, substitution |
| sleep | "slip" | incorrect, substitution |
| because | "be... cuz" (stops after "be") | incorrect or partial |
| which | "wish" | incorrect, substitution |
| together | "to... get" (stops, never finishes) | incorrect |
| laugh | "lag" | incorrect |
| carry | "cherry" | incorrect |
| myself | "himself" | incorrect |

### 2E Nonwords (4 items, 2 spares)

Since config 1.16.0 three nonwords are served, zib, shup and fimpa (1 of 3 right passes); lumfin
is a spare.

Pronounce as the respelling shows. Score only through the phone branch.

Changed in config 1.14.0: 1B cat and ship became moon and fish, 1C t became p, and
nonwords mep and vot became fimpa and lumfin. In live runs the old items were misheard most often
(the sound in the middle of cat, t heard as d). The old items keep their seed keys and history
and are retired.

| ID | Nonword | Say it like | Correct recording | Error recording |
|---|---|---|---|---|
| 2E_01 | zib | "zib" (rhymes with rib) | "zib" | "zip" |
| 2E_07 | fimpa | "fim + pa" | "fimpa" | "fimpo" |
| 2E_08 | lumfin | "lum + fin" | "lumfin" | "lumpin" |
| 2E_04 | shup | "shup" (rhymes with cup) | "shup" | "sup" |
| 2E_05 (spare) | stib | "stib" | "stib" | "stip" |
| 2E_06 (spare) | frun | "frun" (rhymes with run) | "frun" | "fun" |

Check that the evidence for each nonword has no word-level transcript, and that a recording that turns the nonword into a real word (zib to "zip") is reported as an error.

---

## 3. Stage 3: connected text (read aloud)

Two passages per level. S3 picks the passage level from the child's `decoding_level`.

### Level 1

**P1A "Sam's Dog"** (29 words)
> Sam has a dog. The dog is big and red. Sam and the dog run to the van. The dog sits on the mat. Sam can pat the dog.

**P1B "The Hen"** (29 words)
> Meg has a hen. The hen sits in a pen. The sun is hot, so the hen has a sip. Then the hen lays an egg. Meg is glad.

### Level 2

**P2A "The Fish Trip"** (47 words)
> Ben and his dad went to the pond to fish. Ben put a worm on the hook. He felt a tug. Ben pulled hard and up came a big fish! It was shiny and wet. Ben gave the fish a quick look, then let it swim back.

**P2B "Rain Day"** (48 words)
> It was a wet day, so Tess could not play on the swings. She got a box of crayons and a big sheet of paper. First she drew a black cloud. Next she drew a yellow sun. Then the rain stopped, and Tess ran out to the swings.

### Level 3

**P3A "The Lost Kitten"** (58 words)
> On Saturday morning, Mia heard a soft cry from under the porch. She knelt down and saw a tiny gray kitten, shaking in the cold rain. Mia wrapped it in her warm scarf and carried it inside. Her mother gave the kitten some milk. By evening the kitten was purring on the sofa, and Mia named it Pebble.

**P3B "The Garden"** (55 words)
> Every spring, Grandpa and Omar plant a vegetable garden behind the house. First they dig the soil and make straight rows. Then they drop tiny seeds into the ground and cover them gently. Each day Omar waters the plants. After a few weeks, green leaves push up through the dirt, and Omar jumps with excitement.

### Level 4

**P4A2 "The Yellow Umbrella"** (58 words; replaces P4A "The Lighthouse", config 1.14.0)
> Sara walks to school every morning. Today, the sky is dark and gray. Rain begins to fall. Sara opens her bright yellow umbrella and smiles. At the bus stop, she sees her friend Tariq. Tariq has no umbrella, and his shirt is wet. "Share my umbrella," Sara says. They walk to the bus together under the yellow umbrella.

**P4B "Honey Bees"** (74 words)
> Honey bees work together in a busy home called a hive. Each bee has a special job. Some bees collect sweet nectar from flowers, while others guard the entrance to protect the hive from enemies. Inside, young bees clean the cells and feed the babies. When a worker finds a good patch of flowers, she performs a little dance to tell the others where to go. Without this teamwork, the hive could not survive.

### Recordings per passage

| Variant | How to read | Expect |
|---|---|---|
| clean | read every word, steady pace | accuracy near 100%, no errors |
| light errors | plant 2 errors (one substitution, one omission) | accuracy 96-97% on P3A |
| heavy errors | plant 9 or more errors | accuracy below 85% |

### Planted-error script (P2A "The Fish Trip")

Read the passage with exactly these changes. One change per sentence, so each is easy to find.

| Sentence | Say this instead | Planted error | Pipeline label to look for | Project type (classifier, later) |
|---|---|---|---|---|
| 1 | "Ben and his **bad** went..." | dad to bad | `word_substitution` | visual_reversal |
| 2 | pause 1.5 s, then "worm" | long pause before "worm" | `long_pause` | hesitation |
| 3 | "He felt a **tag**." | tug to tag | `word_substitution` + `phonological_substitution` | phonological_substitution |
| 4 | "Ben pulled **pulled** hard and up came a fish!" | repeats "pulled", leaves out "big" | `repetition` and `omission` | repetition, omission |
| 5 | "It **saw** shiny and wet." | was to saw | `word_substitution` | visual_reversal |
| 6 | "Ben gave the fish a **quiet** look, then let it swim **right** back." | quick to quiet, adds "right" | `word_substitution`, `insertion` | whole_word_guessing |

Expected counts: 5 wrong reference words (dad, tug, big, was, quick), so `words_correct` is about 42 of 47
(89.4%). That lands just under the 90% threshold and inside the 85-95% borderline band, which is useful for
checking the borderline rule. ASR may change the exact counts.

---

## 4. Stage 4: fluency (from the same S3 clip, no new task)

Test benchmark: `grade_wpm_benchmark=60` (a test value only; real grade benchmarks must come from the
configurable table). The "good" cut-off is 80% of the benchmark, so 48 WPM.

Time to read each passage for a target WPM (seconds = 60 x words / WPM):

| Passage | Words | 40 WPM | 60 WPM | 90 WPM |
|---|---|---|---|---|
| P2A | 47 | 70 s | 47 s | 31 s |
| P3A | 58 | 87 s | 58 s | 39 s |

| ID | Recording | How | Expect |
|---|---|---|---|
| F1 | steady, on pace | P3A in about 58 s | wpm near 60, `wpm_vs_benchmark` near 0, good |
| F2 | slow | P3A in about 87 s, no long pauses | wpm near 40, below 48, not good |
| F3 | fast and smooth | P2A in about 31 s | wpm near 90, good |
| F4 | pauses | P3A at 60 WPM with two pauses of 1.5 s and one of 0.6 s | `long_pause_count` = 2 (0.6 s does not count at the 1.0 s default) |
| F5 | self-correction | P2A at 60 WPM, say "Ben pulled... pulled hard" and "the pond... the pond" | repetitions counted, not counted as accuracy errors |

---

## 5. Stage 5: comprehension (4 questions per passage)

Types: literal, sequencing, inference, vocabulary or main_idea. Options are shown in a random order in the app.
Pass is 3 of 4 or more; "needs support" is 2 of 4 or fewer.

**P1A "Sam's Dog"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | What does Sam have? | a dog / a cat / a van | a dog |
| 2 | sequencing | After the dog ran to the van, what did it do? | sat on the mat / ran home / ate | sat on the mat |
| 3 | inference | How does Sam feel about the dog? | he likes it / he is cross / he is scared | he likes it |
| 4 | main_idea | What is this story mostly about? | Sam and his dog / a red van / a big mat | Sam and his dog |

**P1B "The Hen"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | Where does the hen sit? | in a pen / on a bed / in a van | in a pen |
| 2 | sequencing | What did the hen do just before she laid an egg? | had a sip / sat on Meg / ran away | had a sip |
| 3 | inference | Why did the hen have a sip? | the sun was hot / she was sad / Meg told her to | the sun was hot |
| 4 | vocabulary | "Meg is glad." What does glad mean? | happy / cross / tired | happy |

**P2A "The Fish Trip"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | What did Ben put on the hook? | a worm / bread / a stone | a worm |
| 2 | sequencing | What happened right after Ben felt a tug? | he pulled hard / he went home / he let the fish go | he pulled hard |
| 3 | inference | Why do you think Ben let the fish swim back? | he wanted it to be safe in the pond / the fish bit him / his dad said to eat it | he wanted it to be safe |
| 4 | vocabulary | What does shiny mean? | bright and glossy / dull / heavy | bright and glossy |

**P2B "Rain Day"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | Why could Tess not play on the swings? | it was a wet day / she was sick / the swings were broken | it was a wet day |
| 2 | sequencing | What did Tess draw first? | a black cloud / a yellow sun / the swings | a black cloud |
| 3 | inference | What do you think Tess wanted when she drew the sun? | the rain to stop / more crayons / a bigger paper | the rain to stop |
| 4 | vocabulary | What are crayons? | sticks of colour for drawing / things to eat / toys to ride | sticks of colour for drawing |

**P3A "The Lost Kitten"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | Where did Mia hear the cry? | under the porch / in the kitchen / at school | under the porch |
| 2 | sequencing | What did Mia do right after she saw the kitten? | wrapped it in her scarf / gave it milk / named it Pebble | wrapped it in her scarf |
| 3 | inference | Why did Mia wrap the kitten in her scarf? | to keep it warm / to hide it / to play with it | to keep it warm |
| 4 | vocabulary | What does purring mean? | a soft happy sound a cat makes / a loud bark / a cry of pain | a soft happy sound a cat makes |

**P3B "The Garden"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | Where is the garden? | behind the house / at school / on the roof | behind the house |
| 2 | sequencing | What do Grandpa and Omar do before they drop the seeds? | dig the soil and make rows / water the plants / pick the leaves | dig the soil and make rows |
| 3 | inference | Why does Omar water the plants each day? | so the plants can grow / because it is hot / because the soil is wet | so the plants can grow |
| 4 | vocabulary | What does gently mean? | in a soft, careful way / very fast / loudly | in a soft, careful way |

**P4A2 "The Yellow Umbrella"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | What colour is Sara's umbrella? | red / yellow / blue | yellow |
| 2 | sequencing | What happened first in the story? | Sara saw Tariq at the bus stop / rain began to fall / Sara and Tariq walked to the bus | rain began to fall |
| 3 | inference | Why is Tariq's shirt wet? | he has no umbrella in the rain / he fell into a pond / he spilled his water | he has no umbrella in the rain |
| 4 | vocabulary | What does share mean? | to keep something for yourself / to let someone use something with you / to throw something away | to let someone use something with you |

**P4B "Honey Bees"**
| # | Type | Question | Options | Answer |
|---|---|---|---|---|
| 1 | literal | What is a bee's home called? | a hive / a nest / a den | a hive |
| 2 | sequencing | What does a worker bee do after she finds good flowers? | dances to tell the others / cleans the cells / guards the entrance | dances to tell the others |
| 3 | inference | Why is teamwork important for the hive? | each bee does a job the hive needs / bees are lonely / bees are fast | each bee does a job the hive needs |
| 4 | main_idea | What is this passage mostly about? | how bees work together / how to make honey / why flowers are sweet | how bees work together |

Test sets for S5 (pass in the engine with `record_comprehension(type, correct, item_id)`):
4 of 4 correct, 3 of 4 correct (pass), 2 of 4 correct (needs support), 0 of 4 correct.

---

## 6. End-to-end scenarios (one per final profile)

Settings: `grade_wpm_benchmark=60`. Core Stage 1 had 12 items when these scenarios were written; it
has 10 since config 1.12.0 (1E removed), and the borderline round of extra items was removed in
ASM-3. The Stage 1 counts below are kept as written; the current rules and scenarios are in
`scripts/simulate_session.py`.

| Scenario | S1 (12 core) | S2 | S3 (decoding-level passage) | S4 | S5 | Expected profile |
|---|---|---|---|---|---|---|
| A | 6 of 12 right | not reached | not reached | not reached | not reached | Emerging Decoder |
| B | 11 of 12 | L1 3/3, L2 2/3, L3 1/3 (stop) | not reached | not reached | not reached | Developing Decoder, decoding_level 2 |
| B2 | 11 of 12 | L1-L3 passed, nonwords 1 of 4 | not reached | not reached | not reached | Developing Decoder |
| C | 12 of 12 | L1-L3 passed, nonwords 3 of 4 | P3B with 9+ errors (below 85%) | not reached | not reached | Developing Reader |
| D | 12 of 12 | L1-L3 passed, nonwords 3 of 4 | P3A with 2 or fewer errors (96%+) | F2 slow (about 40 WPM) | not reached | Growing Fluency |
| E | 12 of 12 | L1-L4 passed, nonwords 4 of 4 | P3A with 2 or fewer errors | F1 on pace, 0-1 long pauses | 4 of 4 | Independent Reader, good comprehension |
| F | 12 of 12 | L1-L4 passed, nonwords 4 of 4 | P3A with 2 or fewer errors | F1 on pace | 2 of 4 | Independent Reader, needs support |
| G (borderline) | 9 of 12, then both extra items right | as E | as E | as E | 3 of 4 | Independent Reader (pass after extras) |

Keep S3 accuracy clear of the 85-95% band in scenarios C-F, because that band triggers extra items.

## 7. Things these tests will surface (open decisions)

1. **Sight-word summary threshold.** `eris_assessment/types.py` marks a level passed at 80%, but the plan says 2 of 3
   (67%). With 3 words per level, only 3 of 3 passes the current code. Scenarios B and B2 will show it.
2. **Task id.** `score_sight_word` always labels results `1D`, even for levels 2A-2D.
3. **Nonwords after an early ladder stop.** The plan does not say whether 2E still runs when the ladder fails early.
4. **S3 borderline.** Does accuracy in the 85-95% band trigger a second passage? The plan says extra items; what counts as an item here is undecided.
5. **Long-pause limit.** "At most N long pauses" has no value for N yet, and no grade WPM table exists yet.
6. **Label gap.** The pipeline emits `word_substitution` and `long_pause`; the project's six types (visual reversal, whole-word
   guessing, hesitation) need the classifier that is not built yet. Column "Project type" shows the intended mapping.
