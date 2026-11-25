// SCRUM-147: the page's calls to the real reading-session API (start -> segments -> close).
// No DOM here and fetch is passed in, so session.test.mjs can run it under node --test.

export class ApiError extends Error {
  constructor(path, status, body) {
    super(`POST ${path} -> ${status}: ${JSON.stringify(body)}`);
    this.status = status;
    this.body = body;
  }
}

export function createClient(fetchImpl, baseUrl = "") {
  async function post(path, body) {
    const response = await fetchImpl(baseUrl + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
    });
    let data = null;
    try {
      data = await response.json();
    } catch {
      // not JSON; keep null
    }
    return { status: response.status, body: data };
  }

  async function expect(path, status, body) {
    const result = await post(path, body);
    if (result.status !== status) throw new ApiError(path, result.status, result.body);
    return result.body;
  }

  return {
    // Same safeguard as the terminal demo: a session left open (the page was reloaded
    // mid-story) is closed through the API, then the start is retried once.
    async startSession(childId) {
      const staleClosed = [];
      let result = await post("/reading-sessions", { child_id: childId });
      if (result.status === 409 && result.body?.detail?.code === "session_in_progress") {
        const stale = result.body.detail.reading_session_id;
        await expect(`/reading-sessions/${stale}/close`, 200);
        staleClosed.push(stale);
        result = await post("/reading-sessions", { child_id: childId });
      }
      if (result.status !== 201) throw new ApiError("/reading-sessions", result.status, result.body);
      return { session: result.body, staleClosed };
    },

    submitSegment(sessionId, segment) {
      return expect(`/reading-sessions/${sessionId}/segments`, 200, {
        segment_id: segment.segment_id,
        candidate_errors: segment.candidate_errors,
      });
    },

    close(sessionId) {
      return expect(`/reading-sessions/${sessionId}/close`, 200);
    },
  };
}

// A run that is not on a freshly seeded learner can choose differently from the clean demo
// sequence: a stale session had to be closed, or the learner state was loaded, not seeded.
export function differsFromFreshRun(started) {
  return started.staleClosed.length > 0 || started.session.learner_state_source !== "assessment";
}
