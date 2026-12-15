// Walks the design package end to end on a running server: a set-up template applied, the mesh made, "Try several
// values" solved, the point shown, a run study made through the dialogs, runs queued, a project duplicated.
// Usage (from web/): node walk_design_gui.mjs <url with token> <project .stokes> <shots folder>
// Needs an engine on the server's host. STOKES_WALK_CHANNEL=chrome drives an installed Chrome.
import { dirname } from 'node:path';
import { openWalk } from './walk_lib.mjs';

const [url, project, shots] = process.argv.slice(2);
const walk = await openWalk(url, dirname(project), shots);
const { page, rpc, shot, fail } = walk;
const ws = (name) => page.locator(`[data-ws="${name}"]`).locator('visible=true').first();
const until = async (what, test, ms = 60000) => {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (await test().catch(() => false)) return true; await page.waitForTimeout(250); }
  fail(`timed out: ${what}`);
  return false;
};
const step = async (what, run) => { try { await run(); console.log(`ok   ${what}`); } catch (e) { fail(`${what}: ${e.message.split('\n')[0]}`); await shot('failed'); } };
const guided = (name) => page.locator('[data-ws="guided-strip"] button, nav button, [role="tab"]').filter({ hasText: name }).locator('visible=true').first();

await walk.openProject(project, 'design');
await page.getByRole('radio', { name: 'Guided' }).click().catch(() => {});
await step('a template is previewed, completed and applied', async () => {
  await guided('Geometry').click();
  await ws('guided-template').click();
  await page.getByLabel('Kind of case').selectOption('pipe');
  await until('the plan', async () => (await ws('template-missing').textContent()).includes('velocity'));
  await shot('template');
  await ws('template-value-velocity').fill('0.1 [m/s]');
  await page.locator('#template-material-fluid').selectOption('gas');
  await ws('template-apply').click();
  await until('the dialog closes', async () => (await page.locator('[data-ws="template-dialog"]').count()) === 0);
  if ((await rpc('setup.check')).state !== 'ready') fail('the set-up is not ready');
});
await step('the mesh is made', async () => {
  await rpc('mesh.generate');
  await until('a mesh', async () => (await rpc('mesh.status')).state === 'done', 120000);
});
await step('several values are tried', async () => {
  await guided('Optimise').click();
  await ws('try-input').selectOption({ label: await page.locator('[data-ws="try-input"] option', { hasText: 'inlet: Velocity' }).first().textContent() });
  await ws('try-levels').fill('0.05, 0.1, 0.15');
  await ws('try-run').click();
  await until('a value is being solved', async () => /solving|meshing/.test(await ws('try-table').textContent()), 60000);
  await shot('trying');
  await until('three answers', async () => (await page.locator('[data-ws="try-table"] tr[data-state="done"]').count()) === 3, 240000);
  await until('the plot', async () => (await page.locator('[data-ws="try-plot"] circle').count()) === 3);
  await shot('tried');
});
await step('a value is shown in the view', async () => {
  await page.locator('[data-ws="try-table"] tr[data-state="done"] button').nth(1).click();
  await until('the run is among the runs', async () => (await rpc('run.list')).runs.some((r) => r.name === 'try_values 1'));
  await page.waitForTimeout(2500);
  await shot('shown');
});
await step('a study is made through its dialogs', async () => {
  await ws('guided-study-new').click();
  await page.locator('#xf-study-name').fill('speeds');
  await shot('new-study');
  await page.getByRole('dialog').getByRole('button', { name: 'Create', exact: true }).click();
  await page.getByRole('radio', { name: 'Full' }).click();
  await until('the card', async () => page.getByRole('button', { name: 'Add variable…' }).isVisible());
  await page.getByRole('button', { name: 'Add variable…' }).click();
  await until('the inputs', async () => (await page.locator('#xf-var-parameter option').count()) > 3);
  await page.locator('#xf-var-parameter').selectOption('/regions/fluid/boundaries/inlet.velocity');
  await page.locator('#xf-var-values').fill('0.05, 0.1');
  await shot('variable');
  await page.getByRole('dialog').getByRole('button', { name: 'Add variable', exact: true }).click();
  await page.getByRole('button', { name: 'Add response…' }).click();
  await until('the measures', async () => (await page.locator('#xf-resp-measure option').count()) > 3);
  await page.locator('#xf-resp-measure').selectOption('run.pressure_drop');
  await shot('response');
  await page.getByRole('dialog').getByRole('button', { name: 'Add response', exact: true }).click();
  await page.waitForTimeout(800);
});
await step('the design table runs, with live status', async () => {
  await page.getByText('Design table', { exact: true }).last().click();
  await page.waitForTimeout(800);
  const bar = page.getByRole('toolbar', { name: 'Design table' });
  await bar.getByRole('button', { name: 'Generate' }).click();
  await until('two points', async () => (await page.locator('.dt-body .dt-row').count()) === 2);
  await bar.getByRole('button', { name: 'Paste' }).click();
  await page.locator('#xf-paste').fill('0.2');
  await page.getByRole('button', { name: 'Add points' }).click();
  await until('three points', async () => (await page.locator('.dt-body .dt-row').count()) === 3);
  await bar.getByRole('button', { name: 'Run all' }).click();
  await until('a live step', async () => /Point \d: /.test(await bar.textContent()));
  await shot('running');
  await until('all done', async () => /3 done/.test(await bar.textContent()), 240000);
  await shot('done');
});
await step('runs wait their turn', async () => {
  await page.getByRole('radio', { name: 'Guided' }).click();
  await rpc('solve.configure', { values: { residual_target: 1e-9, iterations: 900 } });
  await guided('Run').click();
  await ws('guided-run').click();
  await until('the queue button', async () => ws('run-queue-add').isVisible());
  await rpc('solve.configure', { values: { iterations: 20 } });
  await ws('run-queue-add').click();
  await until('a waiting row', async () => (await page.locator('[data-ws="run-queue-row"][data-state="waiting"]').count()) === 1);
  await shot('queue');
  await rpc('run.stop');
  await until('the queued run ends', async () => { const q = await rpc('run.queue'); return q.waiting.length === 0 && q.running.length === 0 && q.done.length >= 1; }, 120000);
  await shot('queue-done');
});
await step('a project is duplicated from the menu', async () => {
  await page.getByRole('button', { name: /^Project menu/ }).click();
  await page.getByRole('menuitem', { name: 'Duplicate…' }).click();
  await page.locator('#duplicate-name').fill('duct_setup');
  await page.getByRole('radio', { name: 'Set-up only' }).click();
  await shot('duplicate');
  await page.getByRole('button', { name: 'Duplicate', exact: true }).click();
  await until('the duplicate is listed', async () => (await rpc('project.recent')).projects.some((p) => p.name === 'duct_setup'));
});
await step('the start screen duplicates too', async () => {
  await rpc('project.save');
  await rpc('project.close');
  await page.goto(url);
  await page.waitForTimeout(1200);
  await page.locator('.start-item').first().hover();
  await shot('start');
  await page.getByRole('button', { name: /^Duplicate / }).first().click();
  await page.getByRole('dialog', { name: /^Duplicate/ }).waitFor();
  await page.keyboard.press('Escape');
});
console.log(walk.problems.length === 0 ? 'no problems' : `${walk.problems.length} problem(s):\n${walk.problems.join('\n')}`);
await page.context().browser()?.close();
process.exit(walk.problems.length === 0 ? 0 : 1);
