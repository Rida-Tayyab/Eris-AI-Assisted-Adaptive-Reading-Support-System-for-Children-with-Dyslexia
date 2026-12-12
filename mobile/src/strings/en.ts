// Every piece of text the app shows lives here. Screens and components never hard-code it.
// Keep the wording neutral and encouraging. A test (__tests__/strings.test.ts) checks this
// folder for banned words.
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
    open: 'For grown-ups: hold for reading history',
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
    result: 'Reading results',
    message: 'This screen is coming soon.',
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
