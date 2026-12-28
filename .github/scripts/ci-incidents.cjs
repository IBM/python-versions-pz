// Only use job metadata. Do not copy logs, credentials or user-supplied run titles into issues.
const { createHash } = require('node:crypto')
const key = fields => createHash('sha256').update(JSON.stringify(fields)).digest('hex')
const display = text => String(text).replace(/[@`<>\r\n]/g, ' ').slice(0, 200)

module.exports = async function track({ github, context }) {
  const run = context.payload.workflow_run
  if (!['failure', 'success'].includes(run.conclusion)) return
  const repo = context.repo
  const jobs = await github.paginate(github.rest.actions.listJobsForWorkflowRun, {
    ...repo, run_id: run.id, filter: 'latest', per_page: 100
  })
  const issues = await github.paginate(github.rest.issues.listForRepo, {
    ...repo, state: 'open', creator: 'github-actions[bot]', per_page: 100
  })
  const scope = [run.workflow_id, run.head_repository?.id, run.head_branch, run.event === 'pull_request']
  // Invalid workflow definitions and startup failures may have no failed job.
  if (run.conclusion === 'success' || !jobs.some(job => job.conclusion === 'failure')) {
    jobs.push({name: 'Workflow startup', conclusion: run.conclusion, html_url: run.html_url})
  }

  for (const job of jobs) {
    if (!['success', 'failure'].includes(job.conclusion)) continue
    const jobKey = '<!-- job:' + key([...scope, job.name]) + ' -->'
    const matches = issues.filter(issue => !issue.pull_request && issue.body?.startsWith(jobKey))
    const newer = issue => {
      const previous = issue.body.match(/<!-- run:(\d+) attempt:(\d+) -->/)
      return previous && (+previous[1] > run.run_number ||
        (+previous[1] === run.run_number && +previous[2] > run.run_attempt))
    }
    if (job.conclusion === 'success') {
      for (const issue of matches.filter(issue => !newer(issue))) {
        await github.rest.issues.update({...repo, issue_number: issue.number,
          state: 'closed', body: issue.body + '\n\nRecovered in ' + job.html_url})
      }
      continue
    }

    const step = job.steps?.find(s => s.conclusion === 'failure')?.name || 'Runner or workflow startup'
    const failureKey = '<!-- failure:' + key([step]) + ' -->'
    const issue = matches.find(i => i.body.includes(failureKey))
    if (issue && newer(issue)) continue
    const target = job.name.match(/Build ([\d.]+(?:-(?:alpha|beta|rc)\.\d+)?) on ([\d.]+) (ppc64le|s390x)/)
    const details = [
      jobKey, failureKey, `<!-- run:${run.run_number} attempt:${run.run_attempt} -->`,
      `**${display(run.name)}** failed during **${display(step)}**.`,
      'Job — ' + display(job.name),
      'Source — ' + display(run.head_repository?.full_name) + ' / ' + display(run.head_branch),
      ...(target ? [`Python ${target[1]} on Ubuntu ${target[2]} (${target[3]})`] : []),
      `[Run #${run.run_number}, attempt ${run.run_attempt}](${run.html_url}) · [Job details](${job.html_url})`
    ].join('\n\n')
    if (issue) {
      await github.rest.issues.update({...repo, issue_number: issue.number, body: details})
    } else {
      await github.rest.issues.create({...repo, title: display(`CI failure in ${run.name} / ${job.name} / ${step}`),
        body: details})
    }
  }
}
