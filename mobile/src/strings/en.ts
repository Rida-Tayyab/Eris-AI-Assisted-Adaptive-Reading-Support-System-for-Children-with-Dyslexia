// Every piece of text the app shows lives here. Screens and components never hard-code it.
// Keep the wording neutral and encouraging. A test (__tests__/strings.test.ts) checks this
// folder for banned words.
import type {
  ErrorType,
  InstructionalFocus,
  ReadingEnvironment,
  ReadingLevel,
  SkillName,
} from '../api/client';

export const en = {
  // The button shown with the fake API (a developer aid).
  fake: { start: 'Start sample assessment' },
  assessment: {
    practice: 'Practice',
    loading: 'Getting ready…',
    waiting: 'Please wait, getting ready',
    problem: "Let's try that again",
    stuck: "Let's ask a grown-up",
    back: 'Go back',
    start: 'Start',
    readyToRead: 'Ready? Start reading when you see the microphone.',
    nonword: 'This is a silly made-up word.',
    micHeard: 'We can hear you!',
    done: 'You did it!',
  },
  home: {
    title: 'Eris',
    checking: 'Checking the connection…',
    connected: 'connected',
    unreachable: (url: string) =>
      `Cannot reach the server at ${url}. Check that the backend is running, then reload.`,
  },
  actions: {
    next: 'Next',
    ok: 'OK',
    back: 'Back',
    retry: 'Try again',
    done: 'Done',
  },
  children: {
    choose: 'Choose a reader',
    title: 'Who is reading?',
    loading: 'Getting the list…',
    empty: 'No readers yet. Add a child to start.',
    add: 'Add a child',
    grade: (grade: number) => `Grade ${grade}`,
    card: (name: string, grade: number) => `${name} · Grade ${grade}`,
    problem: {
      load: 'We could not get the list. Check the connection, then try again.',
      open: 'We could not open that. Please try again.',
    },
  },
  // The form a grown-up fills in.
  childForm: {
    title: 'Add a child',
    name: 'Name',
    birthDate: 'Birth date',
    birthDatePlaceholder: 'Pick a date',
    grade: 'Grade',
    gradePlaceholder: 'Choose a grade',
    consent: 'Allow voice recordings to be saved',
    consentHint: 'When this is off, recordings are never saved.',
    save: 'Save and start',
    saving: 'Saving…',
    saveProblem: 'We could not save. Please try again.',
    errors: {
      name: { required: 'Please enter a name.' },
      birthDate: {
        invalid: 'Please pick a birth date.',
        future: 'The birth date cannot be in the future.',
        tooOld: 'That birth date is too long ago. Please check the year.',
      },
      grade: { required: 'Please pick a grade.' },
    },
  },
  // A reading session: the child reads a story aloud, sentence by sentence.
  reading: {
    start: 'Start reading',
    starting: 'Getting the story ready…',
    startProblem: 'We could not open the story. Please try again.',
    loading: 'Getting the story ready…',
    instruction: 'Read this sentence out loud.',
    prompt: 'Take your time. Read the sentence when you are ready.',
    picture: 'A picture from the story',
    hearWord: (word: string) => `Hear "${word}"`,
    noMic: "Let's ask a grown-up to turn on the microphone.",
    closing: 'Putting the story away…',
    finished: 'You read the whole story!',
    home: 'Back to the start',
  },
  // For grown-ups: the child's past reading. None of the child's own screens show these.
  history: {
    open: 'Reading history',
    title: 'Reading history',
    adults: 'For grown-ups',
    loading: 'Getting the list…',
    empty: 'No reading yet.',
    problem: 'We could not get the list. Check the connection, then try again.',
    story: 'Story',
    unfinished: 'Not finished',
    // Rounded down, so 100% means every word.
    words: (asWritten: number, read: number) =>
      `Words read as written: ${asWritten} of ${read} (${Math.floor((100 * asWritten) / read)}%)`,
    noWords: 'Words read as written: not available',
    sentences: (read: number, total: number) =>
      total ? `Sentences read: ${read} of ${total}` : `Sentences read: ${read}`,
    // Chosen for the reading; not all of it reaches the screen.
    help: (times: number) => `Reading help selected: ${times}`,
  },
  // For grown-ups: what the assessment found. The child's own end screen shows none of it.
  // The tables below turn the backend's fixed values into plain words. Each is typed by the API's
  // values, so a new value in the API stops the type check until it is given words here.
  grownUps: {
    open: 'Check results',
    title: 'Reading results',
    intro: 'A guide for choosing reading practice. It does not replace advice from a teacher.',
    loading: 'Getting the results…',
    problem: 'We could not get the results. Check the connection, then try again.',
    // The assessment ended before it heard enough to choose a level. Nothing was changed.
    notEnough:
      'We did not hear enough to choose a reading level, so nothing was saved. Please check that the microphone works, then try the assessment again.',
    levelHeading: 'Reading level',
    focusHeading: 'What to practise next',
    skillsHeading: 'Skills',
    skillsNote: 'Each bar shows how much was read as expected.',
    notChecked: 'not checked',
    percent: (value: number) => `${value}%`,
    errorsHeading: 'What the reading showed most',
    noErrors: 'No clear pattern yet.',
    fewWords: 'This is based on only a little reading, so it may change.',
    setupHeading: 'Reading set-up',
    // The bar's spoken label for a skill that was checked.
    skillAt: (skill: string, percent: number) => `${skill}: ${percent}%`,
    skillNotChecked: (skill: string) => `${skill}: not checked`,
    // The five reading levels.
    levels: {
      emerging_decoder: 'Starting with letters and sounds',
      developing_decoder: 'Putting sounds together into words',
      developing_reader: 'Reading short sentences',
      growing_fluency: 'Building reading speed',
      independent_reader: 'Reading on their own',
    } satisfies Record<ReadingLevel, string>,
    // Only for the top level, where the story questions are asked.
    comprehension: {
      good: 'Understanding the story: going well',
      needs_support: 'Understanding the story: needs some support',
    },
    focus: {
      phonological_awareness: 'Hearing and playing with the sounds inside words.',
      letter_sound_knowledge: 'Learning the sound each letter makes.',
      simple_decoding: 'Reading short, simple words by sounding them out.',
      digraphs_blends_multisyllabic:
        'Reading letter pairs like "sh" and "ch", blends, and longer words.',
      nonword_decoding: 'Sounding out new and made-up words.',
      accuracy_fewer_substitutions_omissions:
        'Reading each word as it is written, without swapping or skipping words.',
      build_speed: 'Reading a little faster.',
      smoothness_automaticity: 'Reading smoothly, with fewer stops.',
      comprehension_strategies: 'Understanding and remembering what is read.',
      enrichment_higher_level_thinking: 'Thinking more deeply about what is read.',
    } satisfies Record<InstructionalFocus, string>,
    // In the order they are shown.
    skills: {
      blending: 'Blending sounds into words',
      segmenting: 'Splitting words into sounds',
      letter_sound: 'Letter sounds',
      simple_decoding: 'Reading simple words',
      letter_id: 'Naming letters',
      sight_word: 'Common words',
      nonword: 'Made-up words',
      connected_text: 'Reading a story',
      fluency: 'Reading speed and smoothness',
      comprehension: 'Understanding the story',
    } satisfies Record<SkillName, string>,
    // Each finishes "What the reading showed most:" in a list.
    errors: {
      phonological_substitution: 'swapping one sound for another',
      visual_reversal: 'mixing up letters like b and d',
      whole_word_guessing: 'guessing a word from its first letters or the picture',
      hesitation: 'stopping for a long time before words',
      repetition: 'saying words or parts of words again',
      omission: 'skipping words or letters',
    } satisfies Record<ErrorType, string>,
    setup: {
      fontSize: (points: number) => `Text size: ${points}`,
      spacing: {
        normal: 'Letter spacing: normal',
        wide: 'Letter spacing: wide',
        extra_wide: 'Letter spacing: extra wide',
      } satisfies Record<ReadingEnvironment['letter_spacing'], string>,
      unit: {
        word: 'Reading: one word at a time',
        phrase: 'Reading: a few words at a time',
        sentence: 'Reading: one sentence at a time',
        passage_chunk: 'Reading: a short paragraph at a time',
      } satisfies Record<ReadingEnvironment['reading_unit_size'], string>,
    },
  },
  // For a screen that is not built yet.
  comingSoon: { message: 'This screen is coming soon.' },
  feedback: {
    neutral: "Nice, let's keep going!",
    // After every spoken answer, whatever it was.
    great: 'Great!',
    // After the story has been read.
    wellDone: 'Well done!',
  },
  listening: "I'm listening…",
  thinking: 'Let me think…',
  moveCloser: {
    title: "Let's get a bit closer",
    message: 'Move a little closer and try again.',
  },
  tryAgain: {
    title: 'One more time?',
    message: "I didn't catch that. Let's try again.",
  },
  speak: {
    replay: 'Hear it again',
  },
  progress: {
    part: (stage: number) => `Part ${stage}`,
    itemOf: (item: number, total: number) => `Question ${item} of ${total}`,
    story: 'Story',
    sentenceOf: (sentence: number, total: number) => `Sentence ${sentence} of ${total}`,
  },
};
