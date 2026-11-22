const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { setImmediate: flushPoll } = require('node:timers/promises');
const { runInNewContext } = require('node:vm');

const script = readFileSync(join(__dirname, '../deploy/nexus/service-edge/service.js'), 'utf8');
const source = 'b'.repeat(64);
const resultUrl = '/reorganization/approval/' + source;
const phaseIds = ['manifest', 'folders', 'rename', 'sqlite', 'cleanup', 'verification'];
const start = Date.parse('2026-11-22T10:33:10Z');

function servicePage() {
  const interval = new Map();
  const nodes = new Map();
  const link = {};
  const requests = [];
  const navigations = [];
  let now = start;
  let nextTimer = 0;
  function node(id) {
    if (!nodes.has(id)) nodes.set(id, {
      hidden: true, dataset: {}, cells: [{}, {}, {}],
      addEventListener() {},
      querySelector: () => link
    });
    return nodes.get(id);
  }
  const page = {
    node, link, requests, navigations,
    progress: {
      version: 1, run_id: 'a'.repeat(32), source_sha256: source,
      active: false, stage: 'normal', outcome: 'NORMAL', app_ready: true,
      result_url: resultUrl, total: 3, completed: 3, rename_completed: 3,
      phases: phaseIds.map(id => ({ id, state: 'PASS' }))
    },
    health: 200,
    open() {
      runInNewContext(script, {
        AbortSignal, URLSearchParams,
        document: { getElementById: node, querySelector: node },
        performance: { now: () => now - start },
        location: {
          pathname: '/_service/workflow', search: '?source=' + source,
          // The old document stays active while the result request is pending.
          replace: url => navigations.push(url)
        },
        setInterval(callback, duration) {
          const id = ++nextTimer;
          interval.set(id, { callback, duration, next: now + duration });
          return id;
        },
        clearInterval: id => interval.delete(id),
        async fetch(url) {
          requests.push(url);
          if (url === '/_service/app-health' && page.health === null) {
            throw new TypeError('Backend is unavailable');
          }
          const status = url === '/_service/app-health' ? page.health : 200;
          const data = url === '/_service/progress.json'
            ? { ...page.progress, updated_at: now / 1000 }
            : { waiting: false };
          return {
            ok: status >= 200 && status < 300,
            headers: { get: () => new Date(now).toUTCString() },
            json: async () => data
          };
        }
      });
      return flushPoll();
    },
    async advancePolls(count) {
      for (let i = 0; i < 5 * count; i++) {
        now += 1000;
        for (const timer of interval.values()) {
          if (timer.next > now) continue;
          timer.next += timer.duration;
          timer.callback();
        }
        await flushPoll();
      }
    },
    pollCount() {
      return requests.filter(url => url === '/_service/progress.json').length;
    }
  };
  return page;
}

test('NORMAL opens the canonical result once and exposes the result link', async () => {
  const page = servicePage();
  await page.open();
  assert.deepEqual(page.navigations, [resultUrl]);
  assert.equal(page.node('workflow-result').hidden, false);
  assert.equal(page.link.href, resultUrl);
  assert.equal(page.node('result').dataset.outcome, 'NORMAL');
});

test('a pending result navigation does not issue another request on later ticks', async () => {
  const page = servicePage();
  await page.open();
  await page.advancePolls(3);
  assert.deepEqual(page.navigations, [resultUrl]);
  assert.equal(page.pollCount(), 1);
});

test('active progress updates across polls before the NORMAL handoff', async () => {
  const page = servicePage();
  Object.assign(page.progress, { active: true, outcome: 'UNVERIFIED', app_ready: false, completed: 1 });
  await page.open();
  page.progress.completed = 2;
  await page.advancePolls(2);
  assert.equal(page.pollCount(), 3);
  assert.equal(page.node('[data-phase="sqlite"]').cells[2].textContent, '2 / 3');
  assert.deepEqual(page.navigations, []);
  Object.assign(page.progress, { active: false, outcome: 'NORMAL', app_ready: true, completed: 3 });
  await page.advancePolls(2);
  assert.deepEqual(page.navigations, [resultUrl]);
});

test('execution STOP remains visible and does not open the result', async () => {
  const page = servicePage();
  Object.assign(page.progress, { outcome: 'STOP', stage: 'stopped', error: { message: 'E7H fixture failure' } });
  await page.open();
  await page.advancePolls(2);
  assert.equal(page.node('result').textContent, 'Zastaveno, vyžaduje zásah');
  assert.match(page.node('message').textContent, /požadavek se nesmí opakovat/);
  assert.equal(page.pollCount(), 3);
  assert.deepEqual(page.navigations, []);
});

for (const [condition, status] of [['unreachable backend', null], ['failed HTTP health check', 503]]) {
  test(condition + ' keeps polling until health succeeds', async () => {
    const page = servicePage();
    page.health = status;
    await page.open();
    await page.advancePolls(2);
    assert.equal(page.pollCount(), 3);
    assert.deepEqual(page.navigations, []);
    assert.equal(page.node('workflow-result').hidden, true);
    assert.equal(page.node('result').dataset.outcome, 'NORMAL');
    page.health = 200;
    await page.advancePolls(2);
    assert.deepEqual(page.navigations, [resultUrl]);
  });
}
