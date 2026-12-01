import axios from 'axios';

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const API_KEY = import.meta.env.VITE_AROS_API_KEY;

const client = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
    // Only sent when the backend requires it (AROS_API_KEY set server-side).
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  },
});

const get = async (url, config) => (await client.get(url, config)).data;

// Thin wrappers over the AROS HTTP API (src/backend/app/api/research_runs.py, research.py, main.py).
// Every call throws the axios error on failure; show it with errorMessage() from lib/format.
export const api = {
  /** POST /research/start. mode: "server" (AROS's model writes) | "client" (an assistant writes via MCP). */
  startResearch: async (topic, mode) => {
    const response = await client.post('/research/start', { topic, ...(mode ? { mode } : {}) });
    rememberRun(response.data?.run_id);
    return response.data;
  },

  /** GET /research-runs/ newest first. q filters topic (substring), status filters exact status. */
  listRuns: ({ q, status, limit = 100 } = {}) =>
    get('/research-runs/', { params: { limit, ...(q ? { q } : {}), ...(status ? { status } : {}) } }),

  /** GET /research-runs/{id}: status, progress, per-stage status, attempts, durations, summaries. */
  getRun: (runId) => get(`/research-runs/${runId}`),

  /** GET /research-runs/{id}/quality: grade, score, per-stage scores and issues, evidence gate. */
  getRunQuality: (runId) => get(`/research-runs/${runId}/quality`),

  /** GET /research-runs/{id}/evidence: collected items and stage_reports. */
  getRunEvidence: (runId) => get(`/research-runs/${runId}/evidence`),

  /** GET /research-runs/{id}/readings: deep readings, findings, directions, questions_for_user. */
  getRunReadings: (runId) => get(`/research-runs/${runId}/readings`),

  /** GET /research-runs/{id}/result: final dossier. 404 until the report stage has written it. */
  getRunResult: (runId) => get(`/research-runs/${runId}/result`),

  /** GET /research-runs/{id}/synthesis: client-mode stage list and the next stage to write. */
  getSynthesisState: (runId) => get(`/research-runs/${runId}/synthesis`),

  /** POST /research-runs/{id}/resume: re-run a failed/interrupted run, reusing finished stages. */
  resumeRun: async (runId) => (await client.post(`/research-runs/${runId}/resume`)).data,

  /** DELETE /research-runs/{id}: deletes the run (and its project data when no other run uses it). */
  deleteRun: async (runId) => {
    const data = (await client.delete(`/research-runs/${runId}`)).data;
    forgetRun(runId);
    return data;
  },

  /** GET /health. probe=true sends one tiny request to every configured model (costs a few tokens). */
  getHealth: (probe = false) =>
    get('/health', { params: probe ? { probe: true } : {}, timeout: probe ? 180000 : 15000 }),
};

// The server is the source of truth for runs. This browser only remembers the ids it started, so
// the runs list can mark them; nothing here is ever shown as run data.
const LOCAL_STORAGE_KEY = 'aros_started_runs';

function readIds() {
  try {
    const ids = JSON.parse(localStorage.getItem(LOCAL_STORAGE_KEY) || '[]');
    return Array.isArray(ids) ? ids.filter((x) => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

function writeIds(ids) {
  try {
    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(ids.slice(0, 200)));
  } catch {
    // storage unavailable (private window): nothing to remember
  }
}

function rememberRun(runId) {
  if (runId) writeIds([runId, ...readIds().filter((x) => x !== runId)]);
}

function forgetRun(runId) {
  writeIds(readIds().filter((x) => x !== runId));
}

export function startedHere(runId) {
  return readIds().includes(runId);
}
