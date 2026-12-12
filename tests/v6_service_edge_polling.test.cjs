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

function servicePage(pathname = '/_service/workflow', search = '?source=' + source) {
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
    progressStatus: 200,
    progressAge: 0,
    maintenance: null,
    open() {
      runInNewContext(script, {
        AbortSignal, URLSearchParams,
        document: { getElementById: node, querySelector: node },
        performance: { now: () => now - start },
        location: {
          pathname, search,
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
          const status = url === '/_service/app-health' ? page.health :
            url === '/_service/progress.json' ? page.progressStatus :
            url === '/_service/maintenance.json' && !page.maintenance ? 404 : 200;
          const data = url === '/_service/progress.json'
            ? { ...page.progress, updated_at: now / 1000 - page.progressAge }
            : url === '/_service/maintenance.json' ? page.maintenance : { waiting: false };
          return {
            status,
            ok: status >= 200 && status < 300,
            headers: { get: () => new Date(now).toUTCString() },
            json: async () => {
              if (url === '/_service/progress.json' && page.progress === 'malformed') throw new SyntaxError();
              return data;
            }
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

const unavailable = 'Aplikace AnimeDB je momentálně nedostupná.';
const planned = 'Probíhá plánovaná údržba AnimeDB.';
const executing = 'Probíhá reorganizace knihovny.';
const unverified = 'Stav aplikace se nepodařilo ověřit.';

for (const [condition, status] of [['connection failure', 502], ['proxy timeout', 504]]) {
  test('generic fallback with ' + condition + ' recovers to the catalog once', async () => {
    const page = servicePage('/old-form', '?source=' + source);
    page.health = status;
    page.progressAge = 3600;
    await page.open();
    assert.equal(page.node('message').textContent, unavailable);
    assert.equal(page.node('workflow-details').hidden, true);
    assert.deepEqual(page.navigations, []);
    page.health = 200;
    await page.advancePolls(3);
    assert.deepEqual(page.navigations, ['/']);
    assert.equal(page.pollCount(), 2);
  });
}

for (const outcome of ['NORMAL', 'STOP']) {
  test('generic outage does not use a historical ' + outcome, async () => {
    const page = servicePage('/', '');
    page.health = 502;
    page.progressAge = 3600;
    page.progress.outcome = outcome;
    await page.open();
    assert.equal(page.node('message').textContent, unavailable);
    assert.equal(page.node('workflow-details').hidden, true);
    assert.equal(page.node('workflow-result').hidden, true);
    assert.deepEqual(page.navigations, []);
  });
}

test('a fresh terminal result cannot redirect a generic fallback', async () => {
  const page = servicePage('/reorganization', '');
  await page.open();
  assert.deepEqual(page.navigations, ['/']);
});

for (const [condition, status, progress] of [['404', 404, {}], ['corrupt JSON', 200, 'malformed'],
    ['invalid schema', 200, { phases: [null] }]]) {
  test('generic outage stays neutral with progress ' + condition, async () => {
    const page = servicePage('/', '');
    page.health = 502;
    page.progressStatus = status;
    page.progress = progress;
    await page.open();
    assert.equal(page.node('message').textContent, unavailable);
  });
}

for (const health of [null, 204, 500]) {
  test('generic fallback treats health ' + health + ' as inconclusive', async () => {
    const page = servicePage('/', '');
    page.health = health;
    await page.open();
    assert.equal(page.node('message').textContent, unverified);
    assert.deepEqual(page.navigations, []);
  });
}

test('a live E7 heartbeat identifies the operation until evidence is stale or lost', async () => {
  const page = servicePage('/', '');
  page.health = 502;
  Object.assign(page.progress, { active: true, stage: 'execution', outcome: 'UNVERIFIED', app_ready: false });
  await page.open();
  assert.equal(page.node('message').textContent, executing);
  assert.equal(page.link.href, '/_service/workflow?source=' + source);
  page.progressAge = 17;
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, unavailable);
  page.progressAge = 0;
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, executing);
  page.progressStatus = 404;
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, unavailable);
});

for (const stage of ['preparing', 'manual_snapshot', 'app_initializing', 'hash_catalog', 'execution']) {
  test(stage + ' without current E7 evidence cannot explain a generic outage', async () => {
    const page = servicePage('/', '');
    page.health = 502;
    Object.assign(page.progress, { active: true, stage, outcome: 'UNVERIFIED', app_ready: false });
    if (stage === 'execution') page.progress.phases[0].state = 'WORK';
    await page.open();
    assert.equal(page.node('message').textContent, unavailable);
  });
}

test('planned downtime is shown only during a current host-declared window', async () => {
  const page = servicePage('/', '');
  page.health = 502;
  page.progressStatus = 404;
  page.maintenance = { version: 1, kind: 'planned_maintenance', started_at: start / 1000 + 1,
    expires_at: start / 1000 + 10 };
  await page.open();
  assert.equal(page.node('message').textContent, unavailable);
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, planned);
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, unavailable);
});

test('malformed or overlong windows cannot explain an outage', async () => {
  const page = servicePage('/', '');
  page.health = 502;
  page.maintenance = { version: 1, kind: 'planned_maintenance', started_at: start / 1000,
    expires_at: start / 1000 + 86401 };
  await page.open();
  assert.equal(page.node('message').textContent, unavailable);
  page.maintenance.expires_at = 'later';
  await page.advancePolls(1);
  assert.equal(page.node('message').textContent, unavailable);
});

test('a healthy catalog takes precedence over maintenance and SHA worker activity', async () => {
  const page = servicePage('/', '');
  page.progress = {};
  page.maintenance = { version: 1, kind: 'planned_maintenance', started_at: start / 1000,
    expires_at: start / 1000 + 300 };
  await page.open();
  assert.deepEqual(page.navigations, ['/']);
  assert.match(page.node('message').textContent, /je dostupná/);
});

for (const outcome of ['NORMAL', 'STOP']) {
  test('only an explicit matching workflow shows its historical ' + outcome, async () => {
    const page = servicePage();
    page.progressAge = 3600;
    page.progress.outcome = outcome;
    await page.open();
    assert.equal(page.node('workflow-details').hidden, false);
    assert.match(page.node('message').textContent, outcome === 'NORMAL'
      ? /Poslední reorganizace byla dokončena/ : /Poslední reorganizace byla zastavena/);
    assert.deepEqual(page.navigations, []);
  });
}

test('preparation returns through the original exact job when host and health agree', async () => {
  const path = '/reorganization/jobs/' + 'c'.repeat(64);
  const page = servicePage(path, '');
  Object.assign(page.progress, { stage: 'ready', outcome: 'UNVERIFIED' });
  await page.open();
  assert.deepEqual(page.navigations, [path]);
});

test('source-less workflow removes outdated details when the live run ends', async () => {
  const page = servicePage('/_service/workflow', '');
  page.health = 502;
  Object.assign(page.progress, { active: true, stage: 'execution', outcome: 'UNVERIFIED', app_ready: false });
  await page.open();
  assert.equal(page.node('workflow-snapshot').hidden, false);
  Object.assign(page.progress, { active: false, outcome: 'NORMAL' });
  await page.advancePolls(1);
  assert.equal(page.node('workflow-snapshot').hidden, true);
  assert.equal(page.node('workflow-technical').hidden, true);
  assert.deepEqual(page.navigations, []);
});

test('a terminal record dated in the future cannot establish a historical result', async () => {
  const page = servicePage();
  page.progressAge = -60;
  await page.open();
  assert.equal(page.node('result').textContent, 'Stav neověřen');
  assert.deepEqual(page.navigations, []);
});
