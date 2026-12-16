// Every piece of text the app shows lives here. Screens and components never hard-code it.
// Keep the wording neutral and encouraging. A test (__tests__/strings.test.ts) checks this
// folder for banned words.
export const en = {
  assessment: {
    // The heading on the first screen, above the mic check.
    welcome: 'Welcome to your reading assessment!',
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
    tagline: 'A friendly way to find the right reading help.',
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
    open: 'For grown-ups: reading history',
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
  // Screens that are not built yet.
  comingSoon: {
    message: 'This screen is coming soon.',
  },
  // What the child sees when the assessment is over. Nothing about the answers.
  result: {
    title: 'All done!',
    message: 'Thank you for reading with me today.',
  },
  // For grown-ups: what the assessment found, in plain words. A guide to where practice can
  // help, not a test result or a medical opinion.
  summary: {
    open: 'For grown-ups: summary',
    title: 'Reading summary',
    intro: 'A guide to where reading practice can help. It is not a medical opinion.',
    loading: 'Getting the summary…',
    problem: 'We could not get the summary. Check the connection, then try again.',
    history: 'Reading history',
    notEnough: 'We did not hear enough to place a reading level. Try again in a quiet room.',
    level: {
      title: 'Reading level',
      none: 'Not enough information yet',
      of: (step: number, total: number) => `Step ${step} of ${total}`,
      names: {
        emerging_decoder: 'Emerging decoder',
        developing_decoder: 'Developing decoder',
        developing_reader: 'Developing reader',
        growing_fluency: 'Growing fluency',
        independent_reader: 'Independent reader',
      },
    },
    focus: {
      title: 'Where practice can help',
      none: 'No focus area yet.',
      areas: {
        phonological_awareness: 'Hearing the sounds inside words',
        letter_sound_knowledge: 'Matching letters to their sounds',
        simple_decoding: 'Reading short, simple words',
        digraphs_blends_multisyllabic: 'Letter pairs, blends and longer words',
        nonword_decoding: 'Sounding out new words',
        accuracy_fewer_substitutions_omissions: 'Reading each word as written',
        build_speed: 'Building reading speed',
        smoothness_automaticity: 'Reading smoothly and with ease',
        comprehension_strategies: 'Understanding what is read',
        enrichment_higher_level_thinking: 'Stretching with richer stories',
      },
    },
    skills: {
      title: 'Skills',
      note: 'How much of each activity went as expected.',
      none: 'Skill details are not available yet.',
      percent: (fraction: number) => `${Math.round(fraction * 100)}%`,
      names: {
        blending: 'Blending sounds',
        segmenting: 'Splitting words into sounds',
        letter_sound: 'Letter sounds',
        simple_decoding: 'Reading simple words',
        letter_id: 'Naming letters',
        sight_word: 'Common words',
        nonword: 'Made-up words',
        connected_text: 'Reading sentences',
        fluency: 'Reading smoothly',
        comprehension: 'Understanding the story',
      },
    },
    patterns: {
      title: 'Reading patterns',
      none: 'No clear pattern yet.',
      evidence: {
        low: 'Based on a small amount of reading, so treat this as a first look.',
        medium: 'Based on a fair amount of reading.',
        high: 'Based on plenty of reading.',
      },
      types: {
        phonological_substitution: 'Swapping one sound for another',
        visual_reversal: 'Flipping letters that look alike, such as b and d',
        whole_word_guessing: 'Guessing a word from its first letters',
        hesitation: 'Pausing a lot before a word',
        repetition: 'Repeating words or parts of words',
        omission: 'Skipping words or letters',
      },
    },
  },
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
