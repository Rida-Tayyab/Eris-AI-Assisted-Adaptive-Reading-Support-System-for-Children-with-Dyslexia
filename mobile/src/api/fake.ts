// A stand-in backend (EXPO_PUBLIC_FAKE_API=1): it answers client.ts with scripted steps, one for
// every screen type, so screens can be built without the server or the speech worker. It scores
// nothing and decides nothing.
import type { components } from './schema';

type Schemas = components['schemas'];
type Child = Schemas['Child'];
type ChildDetail = Schemas['ChildDetail'];
type Item = Schemas['ItemOut'];
type Step = Schemas['StepOut'];

const SESSION_ID = 1;
const NOW = '2026-01-01T00:00:00Z';

function step(
  kind: Step['kind'],
  stage: number,
  target: Item['target'],
  responseType: Item['response_type'],
  prompt: Item['prompt'],
  options: Item['options'] = null,
  taskCode = 'FAKE',
) {
  const item: Item = {
    item_id: 0, // numbered below
    target,
    task_code: taskCode,
    stage_no: stage,
    response_type: responseType,
    attempt_no: 1,
    prompt,
    options,
  };
  const progress = { stage, item_number: 1, items_in_stage: 1 };
  return { session_id: SESSION_ID, kind, item, progress };
}

// Stage 5: four questions about the story the child read. None says which answer is right, and
// the story is not sent again with them.
const QUESTIONS = [
  { question: 'Where did the hen sit?', options: ['On a log', 'On a bed'] },
  { question: 'What did the hen see?', options: ['A bug', 'A fox'] },
  { question: 'What colour is the hen?', options: ['Red', 'Blue', 'Green'] },
  { question: 'Who is this story about?', options: ['A hen', 'A dog'] },
].map(({ question, options }) => ({
  question,
  options: options.map((text, i) => ({ id: 'abc'[i], text })),
}));

export const FAKE_STEPS = [
  step('mic_check', 1, 'item', 'speech', { instruction: 'Say hello!' }),
  step('practice', 1, 'item', 'speech', { instruction: 'Read this word out loud.', word: 'pan' }),
  // 1B and 1C are said aloud, as the backend serves them (config 1.12.0).
  step(
    'item',
    1,
    'item',
    'speech',
    { instruction: 'Say the sounds in the word.', word: 'cat', picture: 'cat' },
    null,
    '1B',
  ),
  step(
    'item',
    1,
    'item',
    'speech',
    { instruction: 'What sound does this letter make?', grapheme: 'sh' },
    null,
    '1C',
  ),
  step(
    'item',
    1,
    'item',
    'tap',
    { instruction: 'Listen. Tap the letter you hear.', audio: { tts_text: 'Tap the letter bee.' } },
    ['b', 'd', 'p', 'q'],
    '1E',
  ),
  step('stage_transition', 2, 'item', 'speech', {
    instruction: 'Read this made-up word out loud.',
    nonword: 'zib',
  }),
  step('stage_transition', 3, 'passage', 'passage', {
    title: 'The Red Hen',
    text: 'The red hen sat on a log. She saw a bug.',
    word_count: 11,
  }),
  ...QUESTIONS.map((q, i) => ({
    ...step(
      i === 0 ? 'stage_transition' : 'item',
      5,
      'question',
      'choice',
      { question: q.question, type: 'literal' },
      q.options,
    ),
    progress: { stage: 5, item_number: i + 1, items_in_stage: QUESTIONS.length },
  })),
].map((s, i) => ({ ...s, item: { ...s.item, item_id: i + 1 } }));

const FINISHED: Step = { session_id: SESSION_ID, kind: 'finished', item: null, progress: null };

// Mock children (until ASM-13): one who has not had an assessment yet and one who has.
export const FAKE_CHILDREN: readonly ChildDetail[] = [
  {
    id: 1,
    display_name: 'Sam',
    birth_date: '2018-05-01',
    grade: 2,
    consent_audio: false,
    has_assessment: false,
  },
  {
    id: 2,
    display_name: 'Mia',
    birth_date: '2017-02-14',
    grade: 3,
    consent_audio: true,
    has_assessment: true,
  },
];

const PROFILE: Schemas['LearnerProfile'] = {
  child_id: '1',
  last_session_id: '1',
  last_assessed_at: NOW,
  assessments_completed: 1,
  config_version: 'fake',
  grade_at_assessment: 2,
  age_months_at_assessment: 92,
  reading_profile: 'developing_reader',
  comprehension_status: 'not_assessed',
  decoding_level: 3,
  passage_level: 3,
  stage_reached: 3,
  failed_stage: 3,
  assessment_outcome: 'stopped_at_gate',
  borderline_decision: false,
  instructional_focus: ['accuracy_fewer_substitutions_omissions'],
  reading_environment: {
    text_complexity: 3,
    reading_unit_size: 'sentence',
    max_sentence_words: 8,
    illustration_density: 'medium',
    font_size_pt: 24,
    letter_spacing: 'wide',
    activity_type: 'short_text_reading',
  },
  skill_profile_snapshot_id: '1',
  error_profile_snapshot_id: '1',
  error_evidence_level: 'low',
  top_error_types: [],
  previous_reading_profile: null,
  reading_profile_since: NOW,
  updated_at: NOW,
};

const RESULT: Schemas['SessionResultOut'] = {
  session_id: SESSION_ID,
  child_id: 1,
  status: 'finished',
  ended_at: NOW,
  decision: null,
  skill_profile: null,
  error_profile: null,
  learner_profile: PROFILE,
  learner_profile_updated: true,
};

// A short story for the reading screen. Each word's phones are made up (one per letter): the
// fake only needs them to exist.
function sentence(number: number, text: string): Schemas['PassageSentence'] {
  let word = 0;
  const tokens = text.split(/(\s+|[.,!?])/).filter(Boolean).map((part) => {
    const isWord = /^[A-Za-z']+$/.test(part);
    return {
      text: part,
      word_index: isWord ? word++ : null,
      phones: isWord ? [...part.toLowerCase()] : null,
    };
  });
  const segment_id = `FAKE-s${String(number).padStart(2, '0')}`;
  // No pictures: the fake has no server to serve them.
  return { number, segment_id, text, tokens, image_url: null };
}

export const FAKE_PASSAGE: Schemas['ReadingPassage'] = {
  reading_session_id: 1,
  passage_id: 'FAKE',
  title: 'The Red Hen',
  level: 'developing_reader',
  sentences: [
    sentence(1, 'The red hen sat on a log.'),
    sentence(2, 'She saw a little bug.'),
    sentence(3, 'The bug ran under a big leaf.'),
  ],
};

// What reading each sentence chooses: a word cue after the first, a layout after the second.
const FAKE_SUPPORTS: Record<string, Schemas['TriggeredIntervention'][]> = {
  'FAKE-s01': [
    {
      error_type: 'phonological_substitution',
      intervention_id: 'syllable_highlight',
      word: 'little',
      label: 'Highlight syllables',
      modality: 'visual_cue',
      delivery: 'transient',
    },
  ],
  'FAKE-s02': [
    {
      error_type: 'hesitation',
      intervention_id: 'spacing',
      word: null,
      label: 'Increase letter and word spacing',
      modality: 'text_layout',
      delivery: 'persistent',
    },
  ],
};

let readingOpen = false;
let readings = 0;
let readingChildId = 1;
// Finished readings, newest first. Kept in memory: the real server keeps them in its database.
let pastReadings: (Schemas['PastReadingSession'] & { child_id: number })[] = [];

let position = 0;
let sessionChildId = 1;
let sessionOpen = false;
let micTries = 0;
let children = [...FAKE_CHILDREN];
// Listens still to hear nothing, and the item already asked to move closer.
let quietListens = 0;
let movedCloser: number | null = null;

/** For tests: nothing is heard at the next `times` listens. */
export function fakeQuietListens(times: number) {
  quietListens = times;
}

/** The shape GET /children and POST /children reply with: no has_assessment. */
function listed({ has_assessment, ...child }: ChildDetail): Child {
  return child;
}

function reply(body: unknown, status = 200) {
  return { ok: status < 300, status, json: async () => body } as Response;
}

function refuse(code: string, message: string) {
  return reply({ detail: { code, message } }, 409);
}

type Route = 'mic-check' | 'listen' | 'responses';

/** Moves to the next step when the answer is for the step being shown. Like the server, the
 * mic check and listen replies carry the next step; a tap reply does not. */
function answer(route: Route, itemId?: number) {
  const current = FAKE_STEPS[position];
  if (!current) return refuse('assessment_done', 'This assessment has no more items.');
  const served = route === 'mic-check' ? current.kind === 'mic_check' : current.item.item_id === itemId;
  if (!served) return refuse('item_not_served', 'This is not the item that was served.');
  if (route === 'mic-check') {
    // The first try of a session is too quiet, so that reply can be seen too. As in the backend,
    // the mic check stays the served step until it passes.
    micTries += 1;
    if (micTries === 1) {
      const quiet: Schemas['MicCheckOut'] = { status: 'too_quiet', next: null };
      return reply(quiet);
    }
  }
  if (route === 'listen' && quietListens > 0) {
    quietListens -= 1;
    // Like the server: the first silence for an item stores nothing, the next one is stored.
    if (movedCloser !== current.item.item_id) {
      movedCloser = current.item.item_id;
      const closer: Schemas['ListenOut'] = {
        status: 'move_closer',
        response_id: null,
        duplicate: false,
        next: null,
      };
      return reply(closer);
    }
  }
  position += 1;
  const next = FAKE_STEPS[position] ?? FINISHED;
  if (route === 'mic-check') {
    const passed: Schemas['MicCheckOut'] = { status: 'passed', next };
    return reply(passed);
  }
  if (route === 'listen') {
    const stored: Schemas['ListenOut'] = {
      status: 'stored',
      response_id: position,
      duplicate: false,
      next,
    };
    return reply(stored);
  }
  const stored: Schemas['ResponseStored'] = {
    response_id: position,
    status: 'scored',
    duplicate: false,
  };
  return reply(stored);
}

export async function fakeFetch(url: string, init: RequestInit = {}): Promise<Response> {
  // "http://host/sessions/12/finish" -> "/sessions/:id/finish", with id 12
  const [route, query = ''] = url.replace(/^[a-z]+:\/\/[^/]+/i, '').split('?');
  const id = Number(route.match(/\/(\d+)(?=\/|$)/)?.[1]);
  const path = route.replace(/\/\d+(?=\/|$)/g, '/:id');
  const body = init.body ? JSON.parse(String(init.body)) : {};

  switch (`${init.method ?? 'GET'} ${path}`) {
    case 'GET /health':
      return reply({ status: 'ok' });
    case 'POST /sessions': {
      // Like the backend: one open session per child, so a second start resumes it. The fake
      // keeps one at a time: starting for another child begins afresh.
      if (sessionOpen && sessionChildId === body.child_id) {
        const detail = { code: 'session_in_progress', message: 'Finish it first.' };
        return reply({ detail: { ...detail, session_id: SESSION_ID } }, 409);
      }
      sessionOpen = true;
      position = 0;
      movedCloser = null;
      micTries = 0;
      sessionChildId = body.child_id;
      const started: Schemas['SessionStarted'] = {
        session_id: SESSION_ID,
        child_id: body.child_id,
        status: 'in_progress',
        config_version: 'fake',
        started_at: NOW,
        step: FAKE_STEPS[0],
      };
      return reply(started, 201);
    }
    case 'GET /sessions/:id/next-item':
      return reply(FAKE_STEPS[position] ?? FINISHED);
    case 'POST /sessions/:id/mic-check':
      return answer('mic-check');
    case 'POST /sessions/:id/listen':
      return answer('listen', body.item_id);
    case 'POST /sessions/:id/responses':
      return answer('responses', body.item_id);
    case 'POST /sessions/:id/finish':
      sessionOpen = false;
      children = children.map((c) => (c.id === sessionChildId ? { ...c, has_assessment: true } : c));
      return reply(RESULT);
    case 'GET /sessions/:id/result':
      return reply(RESULT);
    case 'GET /children':
      return reply(children.map(listed));
    case 'POST /children': {
      const child: ChildDetail = { ...body, id: children.length + 1, has_assessment: false };
      children = [...children, child];
      return reply(listed(child), 201);
    }
    case 'GET /children/:id': {
      const child = children.find((c) => c.id === id);
      return child ? reply(child) : reply({ detail: 'Child not found.' }, 404);
    }
    case 'GET /children/:id/learner-profile':
      return reply(PROFILE);
    case 'POST /reading-sessions': {
      // Like the backend: an open reading session is carried on with, not started twice.
      if (readingOpen) {
        const detail = { code: 'session_in_progress', message: 'Finish it first.' };
        return reply({ detail: { ...detail, reading_session_id: 1 } }, 409);
      }
      readingOpen = true;
      readings = 0;
      readingChildId = body.child_id;
      const reading: Schemas['ReadingSessionStarted'] = {
        reading_session_id: 1,
        child_id: body.child_id,
        status: 'in_progress',
        started_at: NOW,
        config_version: 'fake',
        learner_state_source: 'assessment',
        passage_id: FAKE_PASSAGE.passage_id,
        reading_environment: PROFILE.reading_environment,
      };
      return reply(reading, 201);
    }
    case 'GET /reading-sessions': {
      const childId = Number(query.match(/child_id=(\d+)/)?.[1]);
      const sessions = pastReadings.filter((r) => r.child_id === childId);
      const history: Schemas['ReadingHistory'] = { child_id: childId, sessions };
      return reply(history);
    }
    case 'GET /reading-sessions/:id/passage':
      return reply({ ...FAKE_PASSAGE, reading_session_id: id });
    case 'POST /reading-sessions/:id/segments/listen': {
      readings += 1;
      const listened: Schemas['SegmentListened'] = {
        reading_session_id: id,
        segment_id: body.segment_id,
        position: readings,
        replayed: false,
        interventions: FAKE_SUPPORTS[body.segment_id] ?? [],
        analysis: { status: 'final', transcript: body.reference_text, candidate_errors: [] },
      };
      return reply(listened);
    }
    case 'POST /reading-sessions/:id/close': {
      const closed: Schemas['ReadingSessionClosed'] = {
        reading_session_id: id,
        status: 'completed',
        started_at: NOW,
        ended_at: NOW,
        already_closed: !readingOpen,
        segments: readings,
        interventions_shown: 2,
        unresolved_counts: {},
      };
      if (readingOpen) {
        const words = FAKE_PASSAGE.sentences
          .flatMap((s) => s.tokens)
          .filter((token) => token.word_index !== null).length;
        pastReadings.unshift({
          child_id: readingChildId,
          reading_session_id: pastReadings.length + 1,
          status: 'closed',
          started_at: NOW,
          ended_at: NOW,
          passage_title: FAKE_PASSAGE.title,
          sentences_read: readings,
          sentences_total: FAKE_PASSAGE.sentences.length,
          words_read: words,
          words_as_written: words - 1,
          interventions_shown: closed.interventions_shown,
        });
      }
      readingOpen = false;
      return reply(closed);
    }
    default:
      return reply({ detail: 'Not Found' }, 404);
  }
}
