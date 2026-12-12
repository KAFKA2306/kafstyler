import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

function requireThat(condition, message) {
  if (!condition) throw new Error(message);
}

function readRuns(repo, ids) {
  requireThat(/^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9_.-]+$/.test(repo) &&
    !repo.endsWith("/.") && !repo.endsWith("/.."), "expected OWNER/REPO");
  return ids.split(",").map(id => {
    requireThat(/^[1-9]\d*$/.test(id), "expected positive GitHub Actions run IDs");
    const api = (...args) => JSON.parse(execFileSync("gh", ["api", ...args], {
      encoding: "utf8", timeout: 30_000, maxBuffer: 16 * 1024 * 1024,
    }));
    const endpoint = `repos/${repo}/actions/runs/${id}`;
    const run = api(endpoint);
    const pages = api("--paginate", "--slurp", `${endpoint}/attempts/${run.run_attempt}/jobs?per_page=100`);
    const jobs = pages.flatMap(page => page.jobs);
    requireThat(jobs.length === pages[0]?.total_count, "incomplete job list");
    return { run, jobs, total_count: pages[0].total_count };
  });
}

function time(value) {
  const timestamp = typeof value === "string" ? Date.parse(value) : NaN;
  requireThat(Number.isFinite(timestamp), "missing or invalid CI timestamp");
  return timestamp;
}

function sample({ run, jobs, total_count }) {
  requireThat(run.status === "completed" && run.conclusion === "success" &&
    run.event && run.workflow_id && run.repository?.full_name && run.head_sha &&
    Array.isArray(jobs) && jobs.length && jobs.length === total_count,
  "need a successful, completed Actions run with its full job list");
  requireThat(Number.isInteger(run.id) && run.id > 0 && Number.isInteger(run.run_attempt) &&
    run.run_attempt > 0, "missing run identity");
  const created = time(run.created_at), start = time(run.run_started_at);
  requireThat(start >= created, "run started before creation");
  let last = start, sum = 0, executed = 0;
  const signature = [], labels = [];
  for (const job of jobs) {
    requireThat(job.run_id === run.id && job.run_attempt === run.run_attempt && job.name &&
      job.status === "completed" && ["success", "skipped"].includes(job.conclusion) &&
      Array.isArray(job.steps), "jobs must belong to this successful run attempt and be terminal");
    signature.push([job.name, job.conclusion, job.steps.map(step => [step.name, step.conclusion])]);
    if (job.conclusion === "skipped") continue;
    const from = time(job.started_at), until = time(job.completed_at);
    requireThat(from >= start && until >= from && job.steps.length &&
      Array.isArray(job.labels) && job.labels.length &&
      job.steps.every(step => step.name && ["success", "skipped"].includes(step.conclusion)),
    "successful jobs must have a runner, steps and valid interval");
    labels.push([job.name, [...job.labels].sort()]);
    executed++;
    sum += until - from;
    last = Math.max(last, until);
  }
  requireThat(executed > 0 && new Set(jobs.map(job => job.id)).size === jobs.length,
    "need executed jobs with unique IDs");
  // Reusable workflows can reuse a job display name; compare the full multiset.
  const sorted = rows => rows.sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
  return {
    id: run.id, sha: run.head_sha, event: run.event,
    workflow: `${run.repository.full_name}:${run.workflow_id}`,
    elapsed_seconds: (last - created) / 1000, queue_seconds: (start - created) / 1000, runner_seconds: sum / 1000,
    gates: JSON.stringify(sorted(signature)), runners: sorted(labels),
  };
}

function stats(values) {
  const v = [...values].sort((a, b) => a - b);
  return { min: v[0], median: (v[Math.floor((v.length - 1) / 2)] + v[Math.floor(v.length / 2)]) / 2, max: v.at(-1) };
}

function compare(input) {
  const baseline = input.baseline.map(sample), candidate = input.candidate.map(sample);
  const all = [...baseline, ...candidate];
  requireThat(baseline.length >= 3 && candidate.length >= 3 && baseline.length === candidate.length,
    "need at least three completed runs per side and equal sample counts");
  requireThat(new Set(all.map(x => x.id)).size === all.length, "do not count a run twice");
  requireThat(new Set(baseline.map(x => x.sha)).size === 1 &&
    new Set(candidate.map(x => x.sha)).size === 1, "pin one commit per side");
  requireThat(all.every(x => x.workflow === all[0].workflow && x.event === all[0].event &&
    x.gates === all[0].gates), "different workflow, trigger or executed check set");
  const each = rows => {
    requireThat(rows.every(x => JSON.stringify(x.runners) === JSON.stringify(rows[0].runners)),
      "runner labels changed within one side");
    return { sha: rows[0].sha, run_ids: rows.map(x => x.id), runners: rows[0].runners,
      elapsed_seconds: stats(rows.map(x => x.elapsed_seconds)),
      queue_seconds: stats(rows.map(x => x.queue_seconds)),
      runner_seconds: stats(rows.map(x => x.runner_seconds)) };
  };
  const old = each(baseline), next = each(candidate);
  return {
    workflow: all[0].workflow, event: all[0].event, baseline: old, candidate: next,
    clearly_faster: next.elapsed_seconds.max < old.elapsed_seconds.min &&
      next.runner_seconds.median <= old.runner_seconds.median,
    note: "Timings and named checks only. Verify input equality, check contents, output parity and runner tier before adoption.",
  };
}

try {
  const args = process.argv.slice(2);
  const [repo, before, after] = args;
  if (repo === "--help" && args.length === 1) {
    console.log("compare-ci OWNER/REPO BASELINE_IDS CANDIDATE_IDS\n"
      + "Use comma-separated successful Actions run IDs (at least three each).\n"
      + "Or: compare-ci --input FILE  ({baseline:[{run,jobs,total_count}],candidate:[{run,jobs,total_count}]})");
  } else {
    requireThat((repo === "--input" && args.length === 2) || args.length === 3,
      "use --help for usage");
    const data = repo === "--input" ? JSON.parse(readFileSync(before, "utf8")) :
      { baseline: readRuns(repo, before), candidate: readRuns(repo, after) };
    console.log(JSON.stringify(compare(data), null, 2));
  }
} catch (error) {
  console.error(`compare-ci: ${error.message}`);
  process.exitCode = 1;
}
