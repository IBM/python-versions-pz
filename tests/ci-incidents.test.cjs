const test = require('node:test')
const assert = require('node:assert/strict')
const track = require('../.github/scripts/ci-incidents.cjs')

function fixture() {
  const issues = []
  const run = {workflow_id: 17, id: 1, run_number: 1, run_attempt: 1, name: 'Release',
    head_repository: {id: 22, full_name: 'org/repo'}, head_branch: 'main', event: 'schedule',
    conclusion: 'failure', html_url: 'https://example.org/run'}
  const jobs = [{name: 'Build 3.15.0 on 26.04 s390x / build', conclusion: 'failure',
    steps: [{name: 'Compile', conclusion: 'failure'}], html_url: 'https://example.org/job'}]
  const github = {
    paginate: async fn => fn(),
    rest: {
      actions: {listJobsForWorkflowRun: () => [...jobs]},
      issues: {
        listForRepo: () => issues.filter(i => i.state === 'open'),
        create: async item => issues.push({...item, number: issues.length + 1, state: 'open'}),
        update: async item => Object.assign(issues[item.issue_number - 1], item)
      }
    }
  }
  const invoke = () => track({github, context: {repo: {}, payload: {workflow_run: run}}})
  return {issues, run, jobs, invoke}
}

test('first failure opens, repeat updates, distinct step separates, matching recovery closes', async () => {
  const {issues, run, jobs, invoke} = fixture()
  await invoke()
  assert.equal(issues.length, 1)
  assert.match(issues[0].body, /Python 3.15.0 on Ubuntu 26.04 \(s390x\)/)
  run.run_attempt++
  await invoke()
  assert.equal(issues.length, 1)
  assert.match(issues[0].body, /attempt 2/)
  jobs[0].steps[0].name = 'Upload'
  await invoke()
  assert.equal(issues.length, 2)
  run.conclusion = jobs[0].conclusion = 'success'
  run.event = 'workflow_dispatch'
  run.run_number++
  await invoke()
  assert.ok(issues.every(i => i.state === 'closed'))
})

test('cancelled, skipped, unrelated and stale jobs do not close an incident', async () => {
  const {issues, run, jobs, invoke} = fixture()
  run.run_number = 3
  await invoke()
  run.conclusion = 'cancelled'
  jobs[0].conclusion = 'success'
  await invoke()
  run.conclusion = 'success'
  run.run_number = 2
  await invoke()
  run.run_number = 4
  jobs[0].conclusion = 'skipped'
  await invoke()
  jobs[0].conclusion = 'success'
  run.head_branch = 'other'
  await invoke()
  assert.equal(issues[0].state, 'open')
})

test('partial success closes only the recovered target', async () => {
  const {issues, jobs, invoke} = fixture()
  jobs.push({...jobs[0], name: 'Build 3.15.0 on 26.04 ppc64le / build'})
  await invoke()
  jobs[0].conclusion = 'success'
  await invoke()
  assert.deepEqual(issues.map(i => i.state), ['closed', 'open'])
})

test('startup failures with no jobs are reported and resolved', async () => {
  const {issues, jobs, run, invoke} = fixture()
  jobs.length = 0
  await invoke()
  assert.match(issues[0].title, /startup/)
  run.conclusion = 'success'
  await invoke()
  assert.equal(issues[0].state, 'closed')
})
